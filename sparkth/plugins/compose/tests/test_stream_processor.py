import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator
from dataclasses import asdict, replace
from functools import partial
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.core.i18n import locale_context
from sparkth.lib.audit import ToolFailureKind
from sparkth.lib.llm import get_provider
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.rag import (
    DocumentSections,
    RetrievedChunk,
    SectionRef,
    SectionSelection,
)
from sparkth.lib.testing import AddTranslation, ScriptedChatModel
from sparkth.plugins.compose.analytics import StopPoint
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution
from sparkth.plugins.compose.constants import SSE_HEARTBEAT
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.documents import ContextSection, DocumentContext
from sparkth.plugins.compose.context.files import FileContext, FileUsage
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.planner import ExistingPlan, PlannedStep
from sparkth.plugins.compose.planner.types import AgentProposedCall, PlanSnapshot
from sparkth.plugins.compose.routes.utils.live_turns import claim_conversation, release_conversation, request_stop
from sparkth.plugins.compose.routes.utils.stream_processor import ComposeStreamProcessor
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT
from sparkth.plugins.compose.tests.helpers import (
    STREAM_TURN,
    handing_off_to,
    plan_step,
    replay_turn,
    routed,
    shown_plan,
)


async def _stopping_tool(executed: list[str]) -> str:
    """Runs, then asks for the turn to stop, as an instructor pressing Stop mid-tool would."""
    executed.append("first")
    request_stop("turn-7", 1)
    return "ok"


async def _next_tool(executed: list[str]) -> str:
    executed.append("second")
    return "ok"


class _SilentChatModel(ScriptedChatModel):
    """A chat model whose reply never arrives. ``waiting`` fills when a call starts and
    ``cancelled`` when that call is cancelled."""

    waiting: list[bool] = Field(default_factory=list)
    cancelled: list[bool] = Field(default_factory=list)

    async def _agenerate(self, *args: Any, **kwargs: Any) -> Any:
        self.waiting.append(True)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.append(True)
            raise


async def _stop_once_waiting(model: _SilentChatModel, turn_id: str) -> None:
    """Ask ``turn_id`` to stop once ``model`` is waiting on its reply."""
    while not model.waiting:
        await asyncio.sleep(0.01)
    request_stop(turn_id, 1)


def _no_argument_tool(name: str, handler: partial[Any]) -> Tool:
    """A tool named ``name`` that takes no arguments and runs ``handler``."""

    async def run() -> str:
        return str(await handler())

    run.__name__ = name
    run.__doc__ = f"The {name} tool."
    return Tool(run)


PROPOSING = {
    "type": "step_status_updated",
    "outcome": "in_progress",
    "agent_proposed_call": AgentProposedCall("delete_page", {"page_url": "intro"}),
}


def _make_processor(
    messages: list[dict[str, Any]] | None = None,
    provider: Any = None,
    turn_id: str | None = None,
    user_id: int | None = None,
    agent_tools: tuple[Tool, ...] = (),
    existing_plan: ExistingPlan | None = None,
    context: Context | None = None,
    agent_in_progress: str | None = None,
) -> ComposeStreamProcessor:
    conversation = MagicMock()
    conversation.id = 1
    conversation.uuid = uuid.UUID("550e8400-e29b-41d4-a716-446655440000")
    service = MagicMock()
    service.add_message = AsyncMock(return_value=MagicMock(id=1))
    return ComposeStreamProcessor(
        provider=provider if provider is not None else MagicMock(),
        messages=messages if messages is not None else [],
        conversation=conversation,
        service=service,
        user_id=user_id,
        turn_id=turn_id,
        planner_setup=replace(
            handing_off_to(replace(STUB_AGENT, tools=agent_tools)),
            existing_plan=existing_plan,
            context=context if context is not None else Context(),
            agent_in_progress=agent_in_progress,
        ),
    )


# A turn that streams two tokens and never asks to stop.
HELLO_WORLD_TURN = partial(replay_turn, [{"type": "token", "content": "Hello"}, {"type": "token", "content": " world"}])


def _failing_turn(
    error: Exception,
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """A streamed turn that fails with ``error`` before its first event."""
    raise error


async def _stopping_between_tools(
    executed: list[str],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """Two tool calls, with Stop pressed between the first finishing and the second starting."""
    yield {"type": "tool_start", "name": "first_tool"}
    executed.append("first_tool")
    yield {"type": "tool_end", "name": "first_tool"}
    request_stop("turn-1", 1)
    yield {"type": "tool_start", "name": "second_tool"}
    executed.append("second_tool")
    yield {"type": "tool_end", "name": "second_tool"}
    yield {"type": "token", "content": "done"}


async def _stopping_as_a_token_arrives(
    closed: list[bool],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """A token that arrives together with the stop. ``closed`` fills once the turn has closed."""
    try:
        request_stop("turn-11", 1)
        yield {"type": "token", "content": "partial"}
        yield {"type": "token", "content": " more"}
    finally:
        await asyncio.sleep(0.05)
        closed.append(True)


async def _stopping_during_a_tool(
    executed: list[str],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """Two tool calls, with Stop pressed while the first one runs."""
    yield {"type": "tool_start", "name": "first_tool"}
    # The stop lands while the first tool runs, between its tool_start and tool_end.
    request_stop("turn-6", 1)
    executed.append("first_tool")
    yield {"type": "tool_end", "name": "first_tool"}
    yield {"type": "tool_start", "name": "second_tool"}
    executed.append("second_tool")
    yield {"type": "tool_end", "name": "second_tool"}
    yield {"type": "token", "content": "done"}


async def _stopping_mid_answer(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """An answer whose instructor presses Stop after its second token."""
    yield {"type": "token", "content": "Half a "}
    yield {"type": "token", "content": "sentence"}
    request_stop("turn-2", 1)
    yield {"type": "token", "content": " that still arrives"}
    yield {"type": "token", "content": " but this one never does"}


async def _silent_after_a_token(
    closed: list[bool],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """An answer whose model sends one token and then nothing, as one writing a long reply does."""
    try:
        yield {"type": "token", "content": "Half"}
        await asyncio.Event().wait()
    finally:
        closed.append(True)


async def _silent_during_a_tool(
    executed: list[str],
    release: asyncio.Event,
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """A tool that runs until ``release`` is set, then a model that never replies."""
    yield {"type": "tool_start", "name": "slow_tool"}
    await release.wait()
    executed.append("slow_tool")
    yield {"type": "tool_end", "name": "slow_tool"}
    await asyncio.Event().wait()


async def _setting_stop_mid_answer(
    stop: asyncio.Event,
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """An answer that sets ``stop`` after its first token."""
    yield {"type": "token", "content": "Half"}
    stop.set()
    yield {"type": "token", "content": " done"}
    yield {"type": "token", "content": " never"}


# What the author is told when the connection to the model provider drops.
CONNECTION_LOST = "The connection was interrupted. Please try again."


def _stored_replies(processor: ComposeStreamProcessor) -> list[dict[str, Any]]:
    """What the turn stored as assistant messages, in order, as the keyword arguments of each write."""
    return [dict(call.kwargs) for call in cast(AsyncMock, processor.service.add_message).call_args_list]


async def _stopping_between_steps(
    executed: list[str],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """Two steps, with Stop pressed after the first one's reply and before the second starts."""
    yield routed(STUB_AGENT.name)
    executed.append(STUB_AGENT.name)
    yield {"type": "token", "content": "Here is the lesson."}
    request_stop("turn-8", 1)
    yield routed(OTHER_AGENT.name)
    executed.append(OTHER_AGENT.name)
    yield {"type": "token", "content": "Here is the activity."}


async def _failing_after_a_step(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """A first step that answers, then a second step whose model provider fails."""
    yield routed(STUB_AGENT.name)
    yield {"type": "token", "content": "Here is the lesson."}
    yield routed(OTHER_AGENT.name)
    raise httpx.RemoteProtocolError("connection reset by peer")


async def _failing_in_a_planned_step(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """The first step of a plan, whose model provider fails after it has written some of its reply."""
    yield shown_plan(TWO_STEPS)
    yield plan_step(1, ran=False)
    yield routed(STUB_AGENT.name)
    yield {"type": "token", "content": "Here is the lesson."}
    raise httpx.RemoteProtocolError("connection reset by peer")


async def _failing_mid_reply(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """A single step whose model provider fails partway through its reply."""
    yield routed(STUB_AGENT.name)
    yield {"type": "token", "content": "Here is the le"}
    raise httpx.RemoteProtocolError("connection reset by peer")


class TestCollectStreamResponse:
    @pytest.mark.asyncio
    async def test_returns_full_response_and_empty_tool_calls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()
        result = await processor._collect_stream_response(MagicMock())
        assert result is not None
        assert result.text == "Hello world"
        assert result.tool_calls == []
        assert result.stopped is False

    @pytest.mark.asyncio
    async def test_collects_tool_call_names(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events = [
            {"type": "tool_start", "name": "search_web"},
            {"type": "tool_end", "name": "search_web"},
            {"type": "token", "content": "Done"},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()
        result = await processor._collect_stream_response(MagicMock())
        assert result is not None
        assert result.tool_calls == [{"name": "search_web", "failure": None}]
        assert result.stopped is False

    @pytest.mark.asyncio
    async def test_returns_none_on_provider_api_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import httpx

        monkeypatch.setattr(STREAM_TURN, partial(_failing_turn, httpx.RemoteProtocolError("connection reset by peer")))
        processor = _make_processor()
        result = await processor._collect_stream_response(MagicMock())
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_os_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, partial(_failing_turn, OSError("connection reset")))
        processor = _make_processor()
        result = await processor._collect_stream_response(MagicMock())
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_langchain_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from langchain_core.exceptions import OutputParserException

        monkeypatch.setattr(STREAM_TURN, partial(_failing_turn, OutputParserException("parse failed")))
        processor = _make_processor()
        result = await processor._collect_stream_response(MagicMock())
        assert result is None


# A plan of two steps, as a turn makes it and as an earlier message left it with its first step in progress.
TWO_STEPS = (PlannedStep(STUB_AGENT.name, "Write the lesson"), PlannedStep(OTHER_AGENT.name, "Build the activity"))
FIRST_IN_PROGRESS = ExistingPlan(TWO_STEPS, current_step=1)
TWO_TASKS = [step.task for step in TWO_STEPS]


class TestAStepsStatus:
    @pytest.mark.asyncio
    async def test_the_author_is_told_what_each_step_is_doing_in_their_language(
        self, monkeypatch: pytest.MonkeyPatch, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog(STUB_AGENT.status, "Preparando…")
        events = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "token", "content": "Here is the lesson."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        with locale_context("es"):
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert {"status": "step", "step_status": "Preparando…", "done": False} in payloads

    @pytest.mark.asyncio
    async def test_a_tool_with_a_status_tells_the_author_what_it_is_doing_with_its_attempt(
        self, monkeypatch: pytest.MonkeyPatch, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog("Checking the plan…", "Comprobando el plan…")
        translation_catalog("{status} (attempt {attempt})…", "{status} (intento {attempt})…")
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "tool_start", "name": "check", "status": "Checking the plan…", "attempt": 1},
            {"type": "tool_end", "name": "check", "failure": None},
            {"type": "tool_start", "name": "check", "status": "Checking the plan…", "attempt": 3},
            {"type": "tool_end", "name": "check", "failure": None},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        with locale_context("es"):
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown[1] == "Comprobando el plan…"
        assert shown[3] == "Comprobando el plan (intento 3)…"

    @pytest.mark.asyncio
    async def test_a_status_with_numbers_is_translated_then_filled(
        self, monkeypatch: pytest.MonkeyPatch, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog(
            "Fixing module {module_number} of {module_count}…",
            "Corrigiendo el módulo {module_number} de {module_count}…",
        )
        translation_catalog("{status} (attempt {attempt})…", "{status} (intento {attempt})…")
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {
                "type": "tool_end",
                "name": "write_module",
                "failure": "unknown",
                "status": "Fixing module {module_number} of {module_count}…",
                "status_values": {"module_number": 3, "module_count": 12},
                "attempt": 2,
            },
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        with locale_context("es"):
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown[-1] == "Corrigiendo el módulo 3 de 12 (intento 2)…"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("translation", "error_type"),
        [
            ("Corrigiendo el módulo {modulo} de {module_count}…", "KeyError"),
            ("Corrigiendo el módulo {module_number de {module_count}…", "ValueError"),
            ("Corrigiendo el módulo {} de {module_count}…", "IndexError"),
        ],
        ids=["misspelled placeholder", "stray brace", "positional placeholder"],
    )
    async def test_a_status_translation_that_cannot_be_filled_shows_the_english_status_and_the_turn_goes_on(
        self,
        translation: str,
        error_type: str,
        monkeypatch: pytest.MonkeyPatch,
        translation_catalog: AddTranslation,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        translation_catalog("Fixing module {module_number} of {module_count}…", translation)
        translation_catalog("{status} (attempt {attempt})…", "{status} (intento {attempt})…")
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {
                "type": "tool_end",
                "name": "write_module",
                "failure": "unknown",
                "status": "Fixing module {module_number} of {module_count}…",
                "status_values": {"module_number": 3, "module_count": 12},
                "attempt": 2,
            },
            {"type": "token", "content": "Here is the lesson."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        with locale_context("es"), caplog.at_level(logging.WARNING):
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown[-1] == "Fixing module 3 of 12 (intento 2)…"
        assert [payload["token"] for payload in payloads if payload.get("token")] == ["Here is the lesson."]
        assert payloads[-1]["done"] is True
        assert "error" not in payloads[-1]
        (warning,) = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert "Fixing module {module_number} of {module_count}…" in warning
        assert "es" in warning.split()
        assert error_type in warning
        assert "12" not in warning

    @pytest.mark.asyncio
    async def test_an_attempt_translation_that_cannot_be_filled_shows_the_english_attempt_form(
        self, monkeypatch: pytest.MonkeyPatch, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog("Checking the plan…", "Comprobando el plan…")
        translation_catalog("{status} (attempt {attempt})…", "{status} (intento {numero})…")
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "tool_start", "name": "check", "status": "Checking the plan…", "attempt": 3},
            {"type": "token", "content": "Here is the lesson."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        with locale_context("es"):
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown[-1] == "Comprobando el plan (attempt 3)…"
        assert [payload["token"] for payload in payloads if payload.get("token")] == ["Here is the lesson."]
        assert payloads[-1]["done"] is True
        assert "error" not in payloads[-1]

    @pytest.mark.asyncio
    async def test_a_tool_that_ends_tells_the_author_its_status_for_the_phase_after_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "tool_start", "name": "check", "status": "Checking the plan…", "attempt": 1},
            {"type": "tool_end", "name": "check", "failure": None, "status": "Preparing the preview…"},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown == [STUB_AGENT.status, "Checking the plan…", "Preparing the preview…"]

    @pytest.mark.asyncio
    async def test_a_tool_that_ends_without_a_status_gives_the_agents_status_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "tool_start", "name": "check", "status": "Checking the plan…", "attempt": 1},
            {"type": "tool_end", "name": "check", "failure": None},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown == [STUB_AGENT.status, "Checking the plan…", STUB_AGENT.status]

    @pytest.mark.asyncio
    async def test_a_tool_without_a_status_leaves_the_status_alone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            {**routed(STUB_AGENT.name), "status": STUB_AGENT.status},
            {"type": "tool_start", "name": "plain"},
            {"type": "tool_end", "name": "plain", "failure": None},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        shown = [payload["step_status"] for payload in payloads if payload.get("status") == "step"]
        assert shown == [STUB_AGENT.status]

    @pytest.mark.asyncio
    async def test_a_refusal_announces_no_step(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            routed(None),
            {"type": "token", "content": "I can only help with courses."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert not any(payload.get("status") == "step" for payload in payloads)


class TestAPlannedTurn:
    @pytest.mark.asyncio
    async def test_the_author_is_sent_the_plan_as_it_moves(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            shown_plan(TWO_STEPS),
            plan_step(1, ran=False),
            routed(STUB_AGENT.name),
            {"type": "token", "content": "Who are your learners?"},
            plan_step(1, ran=True),
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert [payload["plan"] for payload in payloads if payload.get("status") == "plan"] == [
            {"tasks": TWO_TASKS, "current_step": 0, "has_current_step_run": False},
            {"tasks": TWO_TASKS, "current_step": 1, "has_current_step_run": False},
            {"tasks": TWO_TASKS, "current_step": 1, "has_current_step_run": True},
        ]

    @pytest.mark.asyncio
    async def test_the_reply_keeps_the_plan_it_showed_once_finished(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            plan_step(2, ran=False),
            routed(OTHER_AGENT.name),
            {"type": "token", "content": "Done."},
            plan_step(2, ran=True),
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        finished = PlanSnapshot(tuple(TWO_TASKS), current_step=2, has_current_step_run=True)
        metadata = _stored_replies(processor)[-1]["metadata"]
        assert (metadata["plan_snapshot"], "plan" in metadata) == (asdict(finished), False)
        assert payloads[-1]["message"]["plan"] == {"tasks": TWO_TASKS, "current_step": 2, "has_current_step_run": True}

    @pytest.mark.asyncio
    async def test_a_reply_that_did_not_carry_on_the_plan_shows_no_plan(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events = [routed(STUB_AGENT.name), {"type": "token", "content": "Here is a quiz instead."}]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert "plan_snapshot" not in _stored_replies(processor)[-1]["metadata"]
        assert payloads[-1]["message"]["plan"] is None

    @pytest.mark.asyncio
    async def test_a_failed_turn_keeps_the_plan_its_partial_reply_showed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, _failing_in_a_planned_step)
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        written, _error = _stored_replies(processor)
        expected = PlanSnapshot(tuple(TWO_TASKS), current_step=1, has_current_step_run=False)
        assert written["metadata"]["plan_snapshot"] == asdict(expected)

    @pytest.mark.asyncio
    async def test_the_reply_keeps_a_plan_the_turn_left_unfinished(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            shown_plan(TWO_STEPS),
            plan_step(1, ran=False),
            routed(STUB_AGENT.name),
            {"type": "token", "content": "Who are your learners?"},
            plan_step(1, ran=True),
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["plan"] == asdict(FIRST_IN_PROGRESS)

    @pytest.mark.asyncio
    async def test_the_reply_keeps_the_agent_of_a_step_in_progress(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            routed(STUB_AGENT.name),
            {"type": "token", "content": "Who are your learners?"},
            {"type": "step_status_updated", "agent": STUB_AGENT.name, "outcome": "in_progress"},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["agent_in_progress"] == STUB_AGENT.name

    @pytest.mark.asyncio
    @pytest.mark.parametrize("stopped", [False, True], ids=["ended", "stopped"])
    async def test_the_reply_keeps_the_call_its_agent_proposed(
        self, stopped: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def proposing(*args: Any, **planner: Any) -> AsyncGenerator[dict[str, Any], None]:
            yield routed(STUB_AGENT.name)
            yield {"type": "token", "content": "I would delete it."}
            yield {**PROPOSING, "agent": STUB_AGENT.name}
            if stopped:
                request_stop("turn-2", 1)
            yield {"type": "token", "content": "Shall I make this change?"}

        monkeypatch.setattr(STREAM_TURN, proposing)
        processor = _make_processor(turn_id="turn-2", user_id=1)

        async for _ in processor.stream():
            pass

        metadata = _stored_replies(processor)[-1]["metadata"]
        assert metadata["agent_proposed_call"] == {"name": "delete_page", "args": {"page_url": "intro"}}

    @pytest.mark.asyncio
    async def test_the_reply_keeps_no_agent_once_its_step_finished(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            routed(STUB_AGENT.name),
            {"type": "token", "content": "Done."},
            {"type": "step_status_updated", "agent": STUB_AGENT.name, "outcome": "finished"},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert "agent_in_progress" not in _stored_replies(processor)[-1]["metadata"]

    @pytest.mark.asyncio
    async def test_a_stopped_turn_keeps_the_agent_in_progress_it_was_given(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, _stopping_mid_answer)
        processor = _make_processor(turn_id="turn-2", user_id=1, agent_in_progress=STUB_AGENT.name)

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["agent_in_progress"] == STUB_AGENT.name

    @pytest.mark.asyncio
    async def test_the_reply_keeps_no_plan_once_its_last_step_ran(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            plan_step(2, ran=False),
            routed(OTHER_AGENT.name),
            {"type": "token", "content": "Done."},
            plan_step(2, ran=True),
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        async for _ in processor.stream():
            pass

        assert "plan" not in _stored_replies(processor)[-1]["metadata"]

    @pytest.mark.asyncio
    async def test_a_reply_that_left_an_earlier_plan_aside_keeps_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events = [routed(STUB_AGENT.name), {"type": "token", "content": "Here is a quiz instead."}]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["plan"] == asdict(FIRST_IN_PROGRESS)

    @pytest.mark.asyncio
    async def test_a_reply_whose_planner_dropped_an_earlier_plan_ends_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events = [{"type": "plan_dropped"}, {"type": "token", "content": "I've stopped there."}]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        async for _ in processor.stream():
            pass

        # A reply with nothing to note stores no metadata.
        assert _stored_replies(processor)[-1]["metadata"] is None

    @pytest.mark.asyncio
    async def test_a_failed_turn_keeps_the_plan_with_what_was_written(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def failing(
            messages: list[dict[str, Any]],
            provider: Any,
            max_tool_executions: int,
            **planner: Any,
        ) -> AsyncGenerator[dict[str, Any], None]:
            yield plan_step(2, ran=False)
            yield routed(OTHER_AGENT.name)
            yield {"type": "token", "content": "Here is the act"}
            raise httpx.RemoteProtocolError("connection reset by peer")

        monkeypatch.setattr(STREAM_TURN, failing)
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[0]["metadata"]["plan"] == asdict(
            ExistingPlan(TWO_STEPS, current_step=2, has_current_step_run=False)
        )

    @pytest.mark.asyncio
    async def test_a_turn_stopped_before_the_model_keeps_the_plan_it_was_given(self) -> None:
        """The turn never looked at the plan, so it is still the author's to carry on."""
        processor = _make_processor(existing_plan=FIRST_IN_PROGRESS)
        processor.stop_requested = asyncio.Event()
        processor.stop_requested.set()

        await processor._run(MagicMock())

        assert _stored_replies(processor)[-1]["metadata"]["plan"] == asdict(FIRST_IN_PROGRESS)

    @pytest.mark.asyncio
    async def test_a_turn_stopped_before_the_model_keeps_the_agent_in_progress_it_was_given(self) -> None:
        processor = _make_processor(agent_in_progress=STUB_AGENT.name)
        processor.stop_requested = asyncio.Event()
        processor.stop_requested.set()

        await processor._run(MagicMock())

        assert _stored_replies(processor)[-1]["metadata"]["agent_in_progress"] == STUB_AGENT.name


class TestASteppedTurn:
    @pytest.mark.asyncio
    async def test_the_reply_records_every_step_in_order(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events = [
            routed(STUB_AGENT.name),
            {"type": "token", "content": "Here is the lesson."},
            routed(OTHER_AGENT.name),
            {"type": "token", "content": "Here is the activity."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["agents"] == [
            STUB_AGENT.name,
            OTHER_AGENT.name,
        ]

    @pytest.mark.asyncio
    async def test_a_refusal_is_no_step(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            routed(None),
            {"type": "token", "content": "No."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1].get("metadata") is None

    @pytest.mark.asyncio
    async def test_a_stop_before_the_next_step_keeps_it_from_starting(self, monkeypatch: pytest.MonkeyPatch) -> None:
        executed: list[str] = []
        monkeypatch.setattr(STREAM_TURN, partial(_stopping_between_steps, executed))
        processor = _make_processor(turn_id="turn-8", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert executed == [STUB_AGENT.name]
        done = payloads[-1]
        assert done["stopped"] is True
        assert done["message"]["content"] == "Here is the lesson."
        assert _stored_replies(processor)[-1]["metadata"] == {"agents": [STUB_AGENT.name], "stopped": True}

    @pytest.mark.asyncio
    async def test_a_failed_step_keeps_what_the_earlier_steps_wrote(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, _failing_after_a_step)
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        written, error = _stored_replies(processor)
        assert (written["content"], written["metadata"]) == (
            "Here is the lesson.",
            {"agents": [STUB_AGENT.name, OTHER_AGENT.name], "interrupted": True},
        )
        assert (error["content"], error["is_error"]) == (CONNECTION_LOST, True)

    @pytest.mark.asyncio
    async def test_a_reply_cut_off_by_a_failure_is_kept_and_marked_interrupted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, _failing_mid_reply)
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        written, error = _stored_replies(processor)
        assert (written["content"], written["metadata"]) == (
            "Here is the le",
            {"agents": [STUB_AGENT.name], "interrupted": True},
        )
        assert error["is_error"] is True

    @pytest.mark.asyncio
    async def test_a_turn_that_fails_before_any_text_stores_only_the_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, partial(_failing_turn, httpx.RemoteProtocolError("connection reset")))
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert [row.get("is_error", False) for row in _stored_replies(processor)] == [True]


class TestFilesNotUsedInFull:
    CONTEXT = Context(FileContext(pruned_file_usages=[FileUsage("notes.txt", 60), FileUsage("late.txt", 0)]))
    PRUNED_FILE_USAGES = [{"name": "notes.txt", "retained_percent": 60}, {"name": "late.txt", "retained_percent": 0}]

    @pytest.mark.asyncio
    async def test_a_reply_is_stored_and_sent_with_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor(context=self.CONTEXT)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1]["message"]["pruned_file_usages"] == self.PRUNED_FILE_USAGES
        assert _stored_replies(processor)[-1]["metadata"]["pruned_file_usages"] == self.PRUNED_FILE_USAGES

    @pytest.mark.asyncio
    async def test_a_reply_whose_files_are_all_used_in_full_has_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1]["message"]["pruned_file_usages"] is None
        assert _stored_replies(processor)[-1].get("metadata") is None

    @pytest.mark.asyncio
    async def test_a_reply_cut_off_by_a_failure_is_stored_with_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, _failing_mid_reply)
        processor = _make_processor(context=self.CONTEXT)

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[0]["metadata"]["pruned_file_usages"] == self.PRUNED_FILE_USAGES


class TestAFailedToolCall:
    @pytest.mark.asyncio
    async def test_it_is_reported_and_stored_as_failed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        events: list[dict[str, Any]] = [
            {"type": "tool_start", "name": "get_data"},
            {"type": "tool_end", "name": "get_data", "failure": ToolFailureKind.UNKNOWN},
            {"type": "tool_start", "name": "get_data"},
            {"type": "tool_end", "name": "get_data", "failure": None},
            {"type": "token", "content": "The first lookup could not be done."},
        ]
        monkeypatch.setattr(STREAM_TURN, partial(replay_turn, events))
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        stored = [{"name": "get_data", "status": "failed"}, {"name": "get_data", "status": "done"}]
        statuses = [payload["tool_status"] for payload in payloads if payload.get("status") == "tool_call"]
        assert statuses == ["running", "failed", "running", "done"]
        assert payloads[-1]["message"]["tool_calls"] == stored
        assert _stored_replies(processor)[-1]["metadata"]["tool_calls"] == stored


# A step's selection: two sections of the author's ready document 10, and one section each of another
# user's document 11 and the author's still-processing document 12.
SECTION_SELECTION = SectionSelection(
    documents=[
        DocumentSections(
            document_id=10,
            sections=[SectionRef(chapter="Cells", section="Membranes"), SectionRef(chapter="Cells")],
        ),
        DocumentSections(document_id=11, sections=[SectionRef(chapter="Secrets")]),
        DocumentSections(document_id=12, sections=[SectionRef(chapter="Drafts")]),
    ]
)
SELECTING_TURN = partial(
    replay_turn,
    [
        routed(STUB_AGENT.name),
        {"type": "structured_reply", "agent": STUB_AGENT.name, "reply": SECTION_SELECTION},
        {"type": "token", "content": "Here is the lesson."},
    ],
)


class TestADocumentSelection:
    @pytest.mark.asyncio
    async def test_a_selection_sends_the_documents_in_the_context(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A selection sends the documents in the context again, after the ones the turn started with."""
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor(context=_context_with_the_nucleus())

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        context_documents = [
            {
                "document_id": 10,
                "name": "Biology.pdf",
                "sections": [{"chapter": "Cells", "section": "Nucleus", "subsection": None}],
            }
        ]
        assert [p["context_documents"] for p in payloads if p.get("status") == "context_updated"] == [
            context_documents,
            context_documents,
        ]

    @pytest.mark.asyncio
    async def test_a_turn_with_sections_in_its_context_sends_them_before_any_step(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A turn that starts with document sections in its context sends them first, with no search."""
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor(context=_context_with_the_nucleus())

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[0]["status"] == "context_updated"
        assert [document["name"] for document in payloads[0]["context_documents"]] == ["Biology.pdf"]

    @pytest.mark.asyncio
    async def test_a_selection_that_adds_nothing_to_an_empty_context_sends_no_documents(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A turn whose context has no document sections sends no context event."""
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert not [p for p in payloads if p.get("status") == "context_updated"]

    @pytest.mark.asyncio
    async def test_the_reply_is_stored_and_sent_without_rag_sections(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A reply after a document selection neither saves nor sends ``rag_sections``."""
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert "rag_sections" not in _stored_replies(processor)[-1]["metadata"]
        assert "rag_sections" not in payloads[-1]["message"]

    @pytest.mark.asyncio
    async def test_a_selection_is_reported_as_a_search_of_the_sections_selected(
        self, monkeypatch: pytest.MonkeyPatch, analytics_session: SQLAlchemyAsyncSession
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()
        processor.analytics = AnalyticsAttribution("conv-1", "openai", "gpt-4o", "1")
        module = "sparkth.plugins.compose.routes.utils.stream_processor"

        with patch(f"{module}.record_turn_served"):
            async for _ in processor.stream():
                pass
            await join_live_tasks()

        rows = (await analytics_session.execute(select(raw_events))).mappings().all()
        [search] = [row["payload"] for row in rows if row["event_type"] == "compose.rag_search_completed"]
        assert (search["chunks_found"], search["document_count"], search["streamed"], search["result"]) == (
            4,
            3,
            True,
            "found",
        )


class TestPersistAndEmitDone:
    @pytest.mark.asyncio
    async def test_calls_add_message_with_tool_calls_in_metadata(self) -> None:
        processor = _make_processor()
        tool_calls = [{"name": "search_web"}]
        await processor._persist_and_emit_done("response", tool_calls, MagicMock(), plan=None)
        call_kwargs = processor.service.add_message.call_args.kwargs  # type: ignore[attr-defined]
        assert call_kwargs["metadata"]["tool_calls"] == [{"name": "search_web", "status": "done"}]

    @pytest.mark.asyncio
    async def test_calls_add_message_without_metadata_when_none(self) -> None:
        processor = _make_processor()
        await processor._persist_and_emit_done("response", [], MagicMock(), plan=None)
        call_kwargs = processor.service.add_message.call_args.kwargs  # type: ignore[attr-defined]
        assert call_kwargs.get("metadata") is None

    @pytest.mark.asyncio
    async def test_enqueues_done_event(self) -> None:
        import json

        processor = _make_processor()
        await processor._persist_and_emit_done("Hello", [], MagicMock(), plan=None)
        payload = await processor.queue.get()
        assert payload is not None
        data = json.loads(payload)
        assert data["done"] is True
        assert data["token"] == ""
        assert data["conversation_id"] == str(processor.conversation_uuid)


class TestStopHonoured:
    @pytest.mark.asyncio
    async def test_a_stop_while_a_tool_runs_keeps_the_next_tool_from_running(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The real provider, not a fake: a stop pressed while the first tool runs means the
        second tool the model asked for never starts."""
        executed: list[str] = []
        provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
        calls = AIMessage(
            content="",
            tool_calls=[{"name": "first", "args": {}, "id": "call_1"}, {"name": "second", "args": {}, "id": "call_2"}],
        )
        model = ScriptedChatModel(messages=iter([calls, AIMessage("never")]), disable_streaming=True)
        monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)
        tools = (
            _no_argument_tool("first", partial(_stopping_tool, executed)),
            _no_argument_tool("second", partial(_next_tool, executed)),
        )
        processor = _make_processor(provider=provider, turn_id="turn-7", user_id=1, agent_tools=tools)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert executed == ["first"]
        done = payloads[-1]
        assert done["stopped"] is True
        assert done["message"]["tool_calls"] == [{"name": "first", "status": "done"}]

    @pytest.mark.asyncio
    async def test_a_stop_while_the_model_writes_cancels_the_model_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The real provider, not a fake: a stop pressed while the agent's model is still
        writing ends the turn and cancels that model call."""
        provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
        model = _SilentChatModel(messages=iter([]), disable_streaming=True)
        monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)
        processor = _make_processor(provider=provider, turn_id="turn-10", user_id=1)

        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            group.create_task(_stop_once_waiting(model, "turn-10"))
            payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1]["stopped"] is True
        assert model.cancelled == [True]

    @pytest.mark.asyncio
    async def test_a_stop_that_arrives_with_an_event_closes_the_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The stop and an event land together: the event is kept and the turn is closed
        before the stream ends, so nothing of it keeps running."""
        closed: list[bool] = []
        monkeypatch.setattr(STREAM_TURN, partial(_stopping_as_a_token_arrives, closed))
        processor = _make_processor(turn_id="turn-11", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1]["stopped"] is True
        assert payloads[-1]["message"]["content"] == "partial"
        assert closed == [True]

    @pytest.mark.asyncio
    async def test_a_stopped_turn_runs_no_further_tools(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The stop lands between events, so the first tool completes and the second never starts."""
        executed: list[str] = []
        monkeypatch.setattr(STREAM_TURN, partial(_stopping_between_tools, executed))
        processor = _make_processor(turn_id="turn-1", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert executed == ["first_tool"]
        done = payloads[-1]
        assert done["done"] is True
        assert done["stopped"] is True
        assert done["message"]["tool_calls"] == [{"name": "first_tool", "status": "done"}]

    @pytest.mark.asyncio
    async def test_a_stop_during_execution_still_keeps_the_finishing_tool(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Stop requested while a tool is executing (between its tool_start and tool_end): the
        in-flight tool's result is still kept, and only the next tool is skipped."""
        executed: list[str] = []
        monkeypatch.setattr(STREAM_TURN, partial(_stopping_during_a_tool, executed))
        processor = _make_processor(turn_id="turn-6", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert executed == ["first_tool"]
        done = payloads[-1]
        assert done["stopped"] is True
        assert done["message"]["tool_calls"] == [{"name": "first_tool", "status": "done"}]

    @pytest.mark.asyncio
    async def test_a_stopped_turn_keeps_the_token_delivered_when_stop_was_noticed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A token is always text the model already produced, never work in flight, so the one
        delivered on the very iteration the stop is noticed is kept, not dropped. The fourth
        token is load-bearing: with only three, the test would pass even without the
        ``if stopping: break`` — the generator would just run out on its own. A fourth token
        that must never be requested is what a deleted break would let leak through.
        """
        monkeypatch.setattr(STREAM_TURN, _stopping_mid_answer)
        processor = _make_processor(turn_id="turn-2", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        done = payloads[-1]
        assert done["message"]["content"] == "Half a sentence that still arrives"
        assert done["stopped"] is True

    @pytest.mark.asyncio
    async def test_a_stop_while_the_model_is_silent_ends_the_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A stop pressed while the turn waits on the model ends it there, with what was shown,
        and closes the turn so the model call is cancelled."""
        closed: list[bool] = []
        monkeypatch.setattr(STREAM_TURN, partial(_silent_after_a_token, closed))
        processor = _make_processor(turn_id="turn-8", user_id=1)

        payloads = []
        async with asyncio.timeout(5):
            async for chunk in processor.stream():
                payloads.append(json.loads(chunk.removeprefix("data: ")))
                if payloads[-1].get("token") == "Half":
                    request_stop("turn-8", 1)

        done = payloads[-1]
        assert done["stopped"] is True
        assert done["message"]["content"] == "Half"
        assert closed == [True]

    @pytest.mark.asyncio
    async def test_a_stop_while_a_tool_runs_waits_for_the_tool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A stop pressed while a tool runs lets the tool finish, then ends the turn without
        waiting for the model's next reply."""
        executed: list[str] = []
        release = asyncio.Event()
        monkeypatch.setattr(STREAM_TURN, partial(_silent_during_a_tool, executed, release))
        processor = _make_processor(turn_id="turn-9", user_id=1)

        payloads = []
        async with asyncio.timeout(5):
            async for chunk in processor.stream():
                payloads.append(json.loads(chunk.removeprefix("data: ")))
                if payloads[-1].get("tool_status") == "running":
                    request_stop("turn-9", 1)
                    # Long enough for a stop that cut the tool off to have ended the turn.
                    asyncio.get_running_loop().call_later(0.05, release.set)

        assert executed == ["slow_tool"]
        done = payloads[-1]
        assert done["stopped"] is True
        assert done["message"]["tool_calls"] == [{"name": "slow_tool", "status": "done"}]

    @pytest.mark.asyncio
    async def test_an_uninterrupted_turn_is_not_marked_stopped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor(turn_id="turn-3", user_id=1)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1].get("stopped", False) is False

    @pytest.mark.asyncio
    async def test_release_turn_called_when_stream_ends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The turn is released from the live-turns registry once the stream finishes."""
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor(turn_id="turn-4", user_id=1)

        async for _ in processor.stream():
            pass

        assert request_stop("turn-4", 1) is False

    @pytest.mark.asyncio
    async def test_the_conversation_is_freed_when_the_stream_ends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()
        claim_conversation(processor.conversation_uuid)

        async for _ in processor.stream():
            pass

        try:
            assert claim_conversation(processor.conversation_uuid) is True
        finally:
            release_conversation(processor.conversation_uuid)

    @pytest.mark.asyncio
    async def test_a_turn_is_not_registered_until_its_stream_runs(self) -> None:
        """Registering inside the stream is what keeps a turn whose stream never runs out of
        the registry: there is nothing to release, so nothing can be left behind."""
        _make_processor(turn_id="turn-7", user_id=1)

        assert request_stop("turn-7", 1) is False


class TestStopPoint:
    """The served turn's ``stopped_at`` names the phase a stop landed in."""

    @pytest.mark.asyncio
    async def test_a_stop_before_the_turn_runs_is_before_the_model(self) -> None:
        processor = _make_processor()
        processor.stop_requested = asyncio.Event()
        processor.stop_requested.set()

        completion = await processor._run(MagicMock())

        assert completion is not None
        assert completion.stopped_at == StopPoint.BEFORE_MODEL

    @pytest.mark.asyncio
    async def test_a_stop_while_streaming_is_streaming(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stop = asyncio.Event()
        monkeypatch.setattr(STREAM_TURN, partial(_setting_stop_mid_answer, stop))
        processor = _make_processor()
        processor.stop_requested = stop

        completion = await processor._run(MagicMock())

        assert completion is not None
        assert completion.stopped_at == StopPoint.STREAMING

    @pytest.mark.asyncio
    async def test_an_uninterrupted_turn_has_no_stop_point(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()
        processor.stop_requested = asyncio.Event()

        completion = await processor._run(MagicMock())

        assert completion is not None
        assert completion.stopped_at is None


async def _pausing_between_tokens(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """An answer that goes quiet between its two tokens, as a model writing a long tool call does."""
    yield {"type": "token", "content": "Hello"}
    await asyncio.sleep(0.2)
    yield {"type": "token", "content": " world"}


class TestStreamHeartbeat:
    @pytest.mark.asyncio
    async def test_a_quiet_stream_sends_heartbeats_between_events(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A proxy that drops idle connections must see bytes while the turn has nothing to say."""
        monkeypatch.setattr(STREAM_TURN, _pausing_between_tokens)
        processor = _make_processor()
        processor.heartbeat_seconds = 0.02

        chunks = [chunk async for chunk in processor.stream()]

        # A slow start may put heartbeats before "Hello" too, so the events are located, not indexed.
        hello, world, done = [chunk for chunk in chunks if chunk != SSE_HEARTBEAT]
        assert json.loads(hello.removeprefix("data: "))["token"] == "Hello"
        assert json.loads(world.removeprefix("data: "))["token"] == " world"
        assert json.loads(done.removeprefix("data: "))["done"] is True
        assert SSE_HEARTBEAT in chunks[chunks.index(hello) : chunks.index(world)]

    @pytest.mark.asyncio
    async def test_a_busy_stream_sends_no_heartbeats(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()

        chunks = [chunk async for chunk in processor.stream()]

        assert all(chunk.startswith("data: ") for chunk in chunks)


def _context_with_the_nucleus() -> Context:
    """Build a context holding the Nucleus section of Biology.pdf."""
    chunk = RetrievedChunk("Biology.pdf", "Cells", "Nucleus", None, "The nucleus holds the DNA.")
    return Context(documents=DocumentContext([ContextSection(10, (chunk,))]))


class TestTheContextsDocumentSections:
    """The documents in the context reach the stored reply and the reply the author is sent."""

    SAVED_CONTEXT_DOCUMENTS = [
        {
            "document_id": 10,
            "name": "Biology.pdf",
            "sections": [{"chapter": "Cells", "section": "Nucleus", "subsection": None}],
        }
    ]

    @pytest.mark.asyncio
    async def test_a_reply_is_stored_and_sent_with_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A reply is stored and sent with the documents in the context and the headings of their sections."""
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor(context=_context_with_the_nucleus())

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert _stored_replies(processor)[-1]["metadata"]["context_documents"] == self.SAVED_CONTEXT_DOCUMENTS
        assert payloads[-1]["message"]["context_documents"] == self.SAVED_CONTEXT_DOCUMENTS

    @pytest.mark.asyncio
    async def test_a_reply_with_no_sections_in_its_context_is_sent_with_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A reply whose context has no document sections is sent with no documents."""
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-1]["message"]["context_documents"] is None

    @pytest.mark.asyncio
    async def test_a_reply_cut_off_by_a_failure_is_stored_with_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A reply that a failure cut off is still stored with them."""
        monkeypatch.setattr(STREAM_TURN, _failing_mid_reply)
        processor = _make_processor(context=_context_with_the_nucleus())

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[0]["metadata"]["context_documents"] == self.SAVED_CONTEXT_DOCUMENTS
