import asyncio
import json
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
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import locale_context
from sparkth.lib.audit import ToolFailureKind
from sparkth.lib.auth import bind_current_user_id, bind_token_claims, get_token_claim_or_none
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.llm import get_provider
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.rag import (
    DocumentSections,
    SectionRef,
    SectionSelection,
    bind_readable_document_ids,
)
from sparkth.lib.testing import AddTranslation, ScriptedChatModel
from sparkth.plugins.compose.analytics import AnalyticsAttribution, StopPoint
from sparkth.plugins.compose.constants import SSE_HEARTBEAT
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.files import FileContext, FileUsage
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.studio import BlockChange, StudioTurn, StudioTurnContext, get_studio_turn_or_none
from sparkth.plugins.compose.planner import ExistingPlan, PlannedStep
from sparkth.plugins.compose.planner.types import PlanSnapshot
from sparkth.plugins.compose.routes.utils.live_turns import claim_conversation, release_conversation, request_stop
from sparkth.plugins.compose.routes.utils.stream_processor import ComposeStreamProcessor, _build_rag_section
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


def _make_processor(
    messages: list[dict[str, Any]] | None = None,
    provider: Any = None,
    turn_id: str | None = None,
    user_id: int | None = None,
    agent_tools: tuple[Tool, ...] = (),
    existing_plan: ExistingPlan | None = None,
    context: Context | None = None,
    agent_in_progress: str | None = None,
    studio_turn: StudioTurn | None = None,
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
        studio_turn=studio_turn,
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


async def _failing_after_a_selection(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """A single step that selects document sections, then fails partway through its reply."""
    yield routed(STUB_AGENT.name)
    yield {"type": "structured_reply", "agent": STUB_AGENT.name, "reply": SectionSelection()}
    yield {"type": "token", "content": "Here is the le"}
    raise httpx.RemoteProtocolError("connection reset by peer")


async def _failing_mid_reply(
    messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> AsyncGenerator[dict[str, Any], None]:
    """A single step whose model provider fails partway through its reply."""
    yield routed(STUB_AGENT.name)
    yield {"type": "token", "content": "Here is the le"}
    raise httpx.RemoteProtocolError("connection reset by peer")


class TestBuildRagSection:
    def test_its_kind_is_its_deepest_heading(self) -> None:
        assert _build_rag_section("C", "S", "Sub", "doc.pdf")["type"] == "subsection"
        assert _build_rag_section("C", "S", None, "doc.pdf")["type"] == "section"
        assert _build_rag_section("C", None, None, "doc.pdf")["type"] == "chapter"

    def test_its_name_joins_its_headings(self) -> None:
        assert _build_rag_section("Ch1", "S1", "Sub1", "doc.pdf")["name"] == "Ch1 / S1 / Sub1"

    def test_its_name_is_general_without_headings(self) -> None:
        assert _build_rag_section(None, None, None, "doc.pdf")["name"] == "General"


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
    async def test_a_reply_cut_off_by_a_failure_keeps_the_sources_it_drew_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A reload shows the kept text with its source pills, as it does for a finished reply."""
        sections: list[dict[str, str | None]] = [{"type": "chapter", "name": "Cells", "source": "biology.pdf"}]
        monkeypatch.setattr(STREAM_TURN, _failing_after_a_selection)
        processor = _make_processor()

        with patch.object(processor, "_get_selected_rag_sections", AsyncMock(return_value=sections)):
            await processor._run_llm_phase(MagicMock())

        written = _stored_replies(processor)[0]
        assert written["metadata"]["rag_sections"] == sections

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
    async def test_the_reply_lists_the_sections_selected_from_the_authors_ready_documents(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session.add(Document(id=10, user_id=1, name="Biology.pdf", status=DocumentStatus.READY))
        session.add(Document(id=11, user_id=2, name="Secret.pdf", status=DocumentStatus.READY))
        session.add(Document(id=12, user_id=1, name="Draft.pdf", status=DocumentStatus.PROCESSING))
        await session.commit()
        bind_current_user_id(1)
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert _stored_replies(processor)[-1]["metadata"]["rag_sections"] == [
            {"type": "section", "name": "Cells / Membranes", "source": "Biology.pdf"},
            {"type": "chapter", "name": "Cells", "source": "Biology.pdf"},
        ]

    @pytest.mark.asyncio
    async def test_the_reply_leaves_out_a_document_the_turn_may_not_read(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session.add(Document(id=10, user_id=1, name="Biology.pdf", status=DocumentStatus.READY))
        await session.commit()
        bind_current_user_id(1)
        bind_readable_document_ids([])
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()

        async for _ in processor.stream():
            pass

        assert "rag_sections" not in _stored_replies(processor)[-1]["metadata"]

    @pytest.mark.asyncio
    async def test_a_selection_is_reported_as_a_search_of_the_sections_selected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, SELECTING_TURN)
        processor = _make_processor()
        processor.analytics = AnalyticsAttribution(provider="openai", actor_id="1")
        module = "sparkth.plugins.compose.routes.utils.stream_processor"

        with patch(f"{module}.emit_turn_served"), patch(f"{module}.emit_rag_search_completed") as emit_search:
            async for _ in processor.stream():
                pass
            await join_live_tasks()

        event = emit_search.call_args.args[0]
        assert (event.chunks_found, event.document_count, event.streamed) == (4, 3, True)


class TestPersistAndEmitDone:
    @pytest.mark.asyncio
    async def test_calls_add_message_with_rag_sections_in_metadata(self) -> None:
        processor = _make_processor()
        sections: list[dict[str, str | None]] = [{"type": "section", "name": "Intro", "source": "doc.pdf"}]
        await processor._persist_and_emit_done("response", sections, [], MagicMock(), plan=None)
        call_kwargs = processor.service.add_message.call_args.kwargs  # type: ignore[attr-defined]
        assert call_kwargs["metadata"]["rag_sections"] == sections

    @pytest.mark.asyncio
    async def test_calls_add_message_with_tool_calls_in_metadata(self) -> None:
        processor = _make_processor()
        tool_calls = [{"name": "search_web"}]
        await processor._persist_and_emit_done("response", [], tool_calls, MagicMock(), plan=None)
        call_kwargs = processor.service.add_message.call_args.kwargs  # type: ignore[attr-defined]
        assert call_kwargs["metadata"]["tool_calls"] == [{"name": "search_web", "status": "done"}]

    @pytest.mark.asyncio
    async def test_calls_add_message_without_metadata_when_none(self) -> None:
        processor = _make_processor()
        await processor._persist_and_emit_done("response", [], [], MagicMock(), plan=None)
        call_kwargs = processor.service.add_message.call_args.kwargs  # type: ignore[attr-defined]
        assert call_kwargs.get("metadata") is None

    @pytest.mark.asyncio
    async def test_enqueues_done_event(self) -> None:
        import json

        processor = _make_processor()
        await processor._persist_and_emit_done("Hello", [], [], MagicMock(), plan=None)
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
    """``StreamedCompletion.stopped_at`` names the phase a stop landed in."""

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


STUDIO_COURSE = "course-v1:Acme+BIO101+2027"
STUDIO_UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
CREATED_BLOCK = {
    "action": "created",
    "locator": "block-v1:Acme+BIO101+2027+type@html+block@new",
    "block_type": "html",
    "display_name": "Net ATP yield",
    "parent_locator": STUDIO_UNIT,
    "course_key": STUDIO_COURSE,
    "undone": False,
    "changed_fields": None,
}


# What a tool keeps about a change for itself: stored with the reply, never sent.
SNAPSHOT = {"before": {"display_name": "kept server-side"}}


def _studio_turn() -> StudioTurn:
    """A turn sent from a unit page of Studio that has changed nothing yet."""
    context = {"site_id": "edly-acme", "course_key": STUDIO_COURSE, "surface": "unit", "block_key": STUDIO_UNIT}
    return StudioTurn(StudioTurnContext.model_validate(context))


async def _writing_tool(seen_sites: list[str | None], turn_id: str | None) -> str:
    """Lists a block as created on the Studio turn in progress, as an Open edX tool does, then asks for
    ``turn_id`` to stop when given. ``seen_sites`` fills with the site the request's token names."""
    seen_sites.append(get_token_claim_or_none("oe_site"))
    studio_turn = get_studio_turn_or_none()
    assert studio_turn is not None
    studio_turn.changes.append(BlockChange.model_validate({**CREATED_BLOCK, "action": ChangeAction.CREATED}))
    studio_turn.snapshots[str(CREATED_BLOCK["locator"])] = SNAPSHOT
    if turn_id is not None:
        request_stop(turn_id, 1)
    return "ok"


def _writing_provider(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The real provider, whose agent's model calls the ``write`` tool, then ``second``, then answers."""
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    calls = AIMessage(
        content="",
        tool_calls=[{"name": "write", "args": {}, "id": "call_1"}, {"name": "second", "args": {}, "id": "call_2"}],
    )
    model = ScriptedChatModel(messages=iter([calls, AIMessage("Added.")]), disable_streaming=True)
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)
    return provider


class TestAStudioTurn:
    """A turn sent from Open edX Studio lists what its tools changed, through the real planner and agent."""

    @pytest.mark.asyncio
    async def test_a_change_a_tool_lists_is_sent_last_before_the_final_event_and_stored(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        executed: list[str] = []
        seen_sites: list[str | None] = []
        bind_token_claims({"oe_site": "edly-acme"})
        tools = (
            _no_argument_tool("write", partial(_writing_tool, seen_sites, None)),
            _no_argument_tool("second", partial(_next_tool, executed)),
        )
        processor = _make_processor(
            provider=_writing_provider(monkeypatch), agent_tools=tools, studio_turn=_studio_turn()
        )

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert seen_sites == ["edly-acme"]
        assert payloads[-2] == {"done": False, "status": "change_set", "changes": [CREATED_BLOCK]}
        assert payloads[-1]["done"] is True
        assert payloads[-1]["message"]["change_set"] == [CREATED_BLOCK]
        assert _stored_replies(processor)[-1]["change_set"] == [CREATED_BLOCK]
        assert _stored_replies(processor)[-1]["change_snapshots"] == {CREATED_BLOCK["locator"]: SNAPSHOT}
        assert "kept server-side" not in json.dumps(payloads)

    @pytest.mark.asyncio
    async def test_a_turn_stopped_after_a_write_still_sends_and_stores_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        executed: list[str] = []
        tools = (
            _no_argument_tool("write", partial(_writing_tool, [], "turn-21")),
            _no_argument_tool("second", partial(_next_tool, executed)),
        )
        processor = _make_processor(
            provider=_writing_provider(monkeypatch),
            turn_id="turn-21",
            user_id=1,
            agent_tools=tools,
            studio_turn=_studio_turn(),
        )

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert executed == []
        assert payloads[-2] == {"done": False, "status": "change_set", "changes": [CREATED_BLOCK]}
        assert payloads[-1]["stopped"] is True
        assert _stored_replies(processor)[-1]["change_set"] == [CREATED_BLOCK]

    @pytest.mark.asyncio
    async def test_a_turn_that_fails_after_a_write_sends_it_before_the_error_and_stores_it_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        studio_turn = _studio_turn()
        studio_turn.changes.append(BlockChange.model_validate(CREATED_BLOCK))
        monkeypatch.setattr(STREAM_TURN, _failing_mid_reply)
        processor = _make_processor(studio_turn=studio_turn)

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert payloads[-2] == {"done": False, "status": "change_set", "changes": [CREATED_BLOCK]}
        assert payloads[-1] == {
            "error": CONNECTION_LOST,
            "done": True,
            "conversation_id": processor.conversation_uuid,
            "message_id": 1,
        }
        partial_reply, error = _stored_replies(processor)
        assert partial_reply.get("change_set") is None
        assert (error["is_error"], error["change_set"]) == (True, [CREATED_BLOCK])

    @pytest.mark.asyncio
    async def test_a_turn_sent_from_anywhere_else_sends_and_stores_no_change_set(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, HELLO_WORLD_TURN)
        processor = _make_processor()

        payloads = [json.loads(chunk.removeprefix("data: ")) async for chunk in processor.stream()]

        assert all(payload.get("status") != "change_set" for payload in payloads)
        assert payloads[-1]["message"]["change_set"] is None
        assert _stored_replies(processor)[-1]["change_set"] is None
