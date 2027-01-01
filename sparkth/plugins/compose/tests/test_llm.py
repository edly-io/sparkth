"""How a chat turn runs the tools the model asks for: their order, a stop, the call limit and the answer."""

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import aclosing
from dataclasses import asdict, replace
from itertools import repeat
from typing import Any, cast

import anthropic
import httpx
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from pydantic import BaseModel, Field
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import locale_context
from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.llm import BaseChatProvider, get_provider
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.rag import DocumentChunk, DocumentChunkLink, DocumentSections, SectionRef, SectionSelection
from sparkth.lib.testing import AddTranslation, ScriptedChatModel
from sparkth.plugins.compose.constants import (
    MAX_REJECTED_PLANNER_CALLS,
    MAX_STEPS_PER_TURN,
    PLAN_WAITING_NOTICE,
    REFUSAL_MESSAGE,
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    SECTIONS_FOUND_HEADING,
    STEP_FAILED_NOTE,
    STEP_NOT_FINISHED_NOTICE,
    STEP_RESULT_HEADING,
)
from sparkth.plugins.compose.enums import StepOutcome
from sparkth.plugins.compose.lib.constants import DROP_PLAN_TOOL_NAME, REFUSAL_TOOL_NAME, SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.lib.hooks import AgentStructuredReply
from sparkth.plugins.compose.llm import complete_turn, stream_turn
from sparkth.plugins.compose.planner import ExistingPlan, PlannedStep, PlannerSetup, TurnRouting
from sparkth.plugins.compose.planner.types import AgentProposedCall
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT
from sparkth.plugins.compose.tests.helpers import (
    Picked,
    RecordingChatModel,
    create_native_picked_message,
    create_picked_message,
    finished_step,
    hand_off,
    handing_off_to,
    planner_answering,
    returned_to_planner_step,
)

TURN = [{"role": "user", "content": "Record the steps."}]
LIMIT_NOTICE = "I've done as much as I can in one go. Send another message and I'll carry on from here."
TOOL_START = {"type": "tool_start", "name": "record"}
TOOL_END = {"type": "tool_end", "name": "record", "failure": None}


class _StepArgs(BaseModel):
    step: int


async def _record(runs: list[str], step: int) -> dict[str, int]:
    """Record when a step starts and ends; later steps finish faster, so overlapping runs would show."""
    runs.append(f"start {step}")
    await asyncio.sleep(0.03 / step)
    runs.append(f"end {step}")
    return {"step": step}


def _recording(runs: list[str]) -> PlannerSetup:
    """A turn whose planner hands every message to an agent with one tool of its own, ``record``, which notes its
    steps in ``runs``."""

    async def record(step: int) -> dict[str, int]:
        """Record a step."""
        return await _record(runs, step)

    return handing_off_to(replace(STUB_AGENT, tools=(Tool(record),)))


def _calls(*steps: int, text: str = "", usage: dict[str, int] | None = None) -> AIMessage:
    """A model reply asking for one ``record`` call per step."""
    return AIMessage(
        content=text,
        tool_calls=[{"name": "record", "args": {"step": step}, "id": f"call_{step}"} for step in steps],
        usage_metadata=usage,
    )


# A provider that gives a structured reply natively, and one that gives it by a tool call, each with a model.
NATIVE_PROVIDER = ("anthropic", "claude-sonnet-5")
TOOL_CALL_PROVIDER = ("openai", "gpt-4o")


def _provider(
    model: ScriptedChatModel,
    monkeypatch: pytest.MonkeyPatch,
    *,
    streaming: bool = False,
    provider_and_model: tuple[str, str] = NATIVE_PROVIDER,
) -> BaseChatProvider:
    """A provider whose model is ``model``, answering whole messages unless ``streaming``.

    The fake model drops tool calls when it streams, so a model that calls tools answers whole.
    """
    model.disable_streaming = not streaming
    provider = get_provider(provider_and_model[0], "test-key", provider_and_model[1])
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)
    return provider


class _StalledModel(ScriptedChatModel):
    """A model that streams one chunk, then waits for a next one that never arrives, recording each chunk
    read and when its stream is closed."""

    reads: list[str] = Field(default_factory=list)

    async def _astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[ChatGenerationChunk]:
        try:
            self.reads.append("one ")
            yield ChatGenerationChunk(message=AIMessageChunk(content="one ", id="reply"))
            await asyncio.Event().wait()
        finally:
            self.reads.append("closed")


def _connection_lost() -> Iterator[AIMessage]:
    """Replies whose first one fails the way a dropped Anthropic connection does."""
    raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    yield AIMessage(content="never")


async def _events(runs: list[str], provider: BaseChatProvider, max_tool_executions: int = 50) -> list[dict[str, Any]]:
    """The tokens and tool events of one streamed turn of the recording agent."""
    turn = stream_turn(TURN, provider, max_tool_executions, planner_setup=_recording(runs))
    return [event async for event in turn if event["type"] not in ("routed", "step_status_updated")]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_tool_calls_run_one_at_a_time_in_the_order_the_model_listed_them(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[str] = []
    model = ScriptedChatModel(messages=iter([_calls(1, 2, 3, text="Let me record these."), AIMessage("recorded")]))
    provider = _provider(model, monkeypatch)

    if stream:
        assert await _events(runs, provider) == [
            {"type": "token", "content": "Let me record these."},
            *[TOOL_START, TOOL_END] * 3,
            {"type": "token", "content": "\n\n"},
            {"type": "token", "content": "recorded"},
        ]
    else:
        response = await complete_turn(TURN, provider, 50, planner_setup=_recording(runs))
        assert response.content == "Let me record these.\n\nrecorded"
        executions = response.metadata["tool_executions"]
        assert [execution["tool_input"] for execution in executions] == [{"step": 1}, {"step": 2}, {"step": 3}]
    assert runs == ["start 1", "end 1", "start 2", "end 2", "start 3", "end 3"]


async def test_a_consumer_that_stops_at_tool_start_keeps_that_tool_from_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs: list[str] = []
    model = ScriptedChatModel(messages=iter([_calls(1, 2), AIMessage("never")]))
    provider = _provider(model, monkeypatch)

    starts = 0
    async with aclosing(stream_turn(TURN, provider, 50, planner_setup=_recording(runs))) as events:
        async for event in events:
            if event["type"] == "tool_start":
                starts += 1
                if starts == 2:
                    break

    assert runs == ["start 1", "end 1"]


async def test_calls_past_the_limit_are_blocked_and_the_model_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[str] = []
    model = ScriptedChatModel(messages=iter([_calls(1, 2, 3), AIMessage("answer")]))
    provider = _provider(model, monkeypatch)

    response = await complete_turn(TURN, provider, 2, planner_setup=_recording(runs))

    metadata = response.metadata
    assert response.content == "answer"
    assert [execution["tool_input"]["step"] for execution in metadata["tool_executions"]] == [1, 2]
    assert metadata["num_executions"] == 2
    assert metadata["limit_reached"] is True
    assert runs == ["start 1", "end 1", "start 2", "end 2"]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_turn_where_the_model_calls_no_tool_returns_its_answer(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    model = ScriptedChatModel(messages=iter([AIMessage(content="hi", usage_metadata=usage)]))
    provider = _provider(model, monkeypatch)
    runs: list[str] = []

    if stream:
        assert await _events(runs, provider) == [{"type": "token", "content": "hi"}]
        return
    response = await complete_turn(TURN, provider, 50, planner_setup=_recording(runs))
    metadata = response.metadata
    assert response.content == "hi"
    assert metadata["num_executions"] == 0
    assert metadata["limit_reached"] is False
    assert metadata["usage_metadata"]["total_tokens"] == 2


def _usage(total: int) -> dict[str, int]:
    return {"input_tokens": total - 1, "output_tokens": 1, "total_tokens": total}


async def test_a_turn_counts_the_tokens_of_every_model_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    """The planner's hand-off and both of the agent's replies are each a model call the turn paid for."""
    agent_model = ScriptedChatModel(
        messages=iter([_calls(1, text="", usage=_usage(3)), AIMessage("recorded", usage_metadata=_usage(4))])
    )
    hand_off = AIMessage(
        "",
        tool_calls=[{"name": STUB_AGENT.name, "args": {"request": "Go"}, "id": "go"}],
        usage_metadata=_usage(5),
    )

    response = await complete_turn(
        TURN,
        _provider(agent_model, monkeypatch),
        50,
        planner_setup=planner_answering(hand_off, STUB_AGENT),
    )

    assert response.metadata["usage_metadata"]["total_tokens"] == 12


async def test_a_turn_the_planner_answers_counts_its_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    greeting = AIMessage("Hello!", usage_metadata=_usage(6))

    response = await complete_turn(TURN, provider, 50, planner_setup=planner_answering(greeting, STUB_AGENT))

    assert response.metadata["usage_metadata"]["total_tokens"] == 6


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_content_block_answer_streams_block_by_block(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    blocks: list[str | dict[str, Any]] = [
        {"type": "text", "text": "Hello "},
        {"type": "text", "text": ""},
        {"type": "text", "text": "there"},
    ]
    model = ScriptedChatModel(messages=iter([_calls(1), AIMessage(content=blocks)]))
    provider = _provider(model, monkeypatch)
    runs: list[str] = []

    if stream:
        events = await _events(runs, provider)
        assert [event["content"] for event in events if event["type"] == "token"] == ["Hello ", "there"]
        return
    response = await complete_turn(TURN, provider, 50, planner_setup=_recording(runs))
    assert response.content == "Hello there"


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_provider_error_leaves_with_its_own_type(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=_connection_lost()), monkeypatch)
    runs: list[str] = []

    with pytest.raises(anthropic.APIConnectionError):
        if stream:
            await _events(runs, provider)
        else:
            await complete_turn(TURN, provider, 50, planner_setup=_recording(runs))


async def test_a_streamed_turn_at_the_limit_ends_with_the_models_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[str] = []
    model = ScriptedChatModel(messages=iter([_calls(1, 2, 3), AIMessage("answer")]))
    provider = _provider(model, monkeypatch)

    events = await _events(runs, provider, 2)

    assert events == [TOOL_START, TOOL_END, TOOL_START, TOOL_END, {"type": "token", "content": "answer"}]
    assert runs == ["start 1", "end 1", "start 2", "end 2"]


async def test_a_model_that_ignores_the_block_ends_the_turn_with_a_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedChatModel(messages=iter([_calls(1), _calls(2), _calls(3), AIMessage("never")]))
    provider = _provider(model, monkeypatch)

    response = await complete_turn(TURN, provider, 1, planner_setup=_recording([]))

    assert response.content == LIMIT_NOTICE
    assert response.metadata["limit_reached"] is True
    # The limit is used up by the first reply, the second is blocked, and the third asks for tools
    # again: the fourth reply is never asked for.
    assert next(model.messages) == AIMessage("never")


async def test_a_streamed_turn_the_limit_ended_shows_the_notice_as_its_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedChatModel(messages=iter([_calls(1), _calls(2), _calls(3), AIMessage("never")]))
    provider = _provider(model, monkeypatch)

    events = await _events([], provider, 1)

    assert events[-1] == {"type": "token", "content": LIMIT_NOTICE}


async def test_the_limit_notice_is_translated_into_the_active_locale(
    translation_catalog: AddTranslation, monkeypatch: pytest.MonkeyPatch
) -> None:
    translation_catalog(LIMIT_NOTICE, "Alcancé el límite de herramientas de este turno.")
    model = ScriptedChatModel(messages=iter([_calls(1), _calls(2), _calls(3)]))
    provider = _provider(model, monkeypatch)

    with locale_context("es"):
        response = await complete_turn(TURN, provider, 1, planner_setup=_recording([]))

    assert response.content == "Alcancé el límite de herramientas de este turno."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_model_that_batches_calls_gets_one_more_reply_after_the_block(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = [_calls(1, 2, text=f"reply {number}") for number in range(1, 6)]
    model = ScriptedChatModel(messages=iter(replies))
    provider = _provider(model, monkeypatch)

    if stream:
        await _events([], provider, 2)
    else:
        await complete_turn(TURN, provider, 2, planner_setup=_recording([]))

    # Reply 1 uses the limit, reply 2 is blocked, and reply 3 asks for tools again: replies 4 and 5
    # are never asked for, however many calls each reply batches.
    assert next(model.messages) is replies[3]


def _turn_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "sparkth.plugins.compose.llm" and record.levelno == logging.WARNING
    ]


async def test_blocked_calls_log_that_the_tool_call_limit_was_reached(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChatModel(messages=iter([_calls(1, 2, 3), AIMessage("answer")]))
    provider = _provider(model, monkeypatch)

    with caplog.at_level(logging.WARNING):
        await complete_turn(TURN, provider, 2, planner_setup=_recording([]))

    assert _turn_warnings(caplog) == ["Tool call limit (2) reached; blocked 1 call(s)"]


async def test_a_turn_ended_for_calling_tools_after_the_block_logs_a_warning(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChatModel(messages=iter([_calls(1), _calls(2), _calls(3), AIMessage("never")]))
    provider = _provider(model, monkeypatch)

    with caplog.at_level(logging.WARNING):
        await complete_turn(TURN, provider, 1, planner_setup=_recording([]))

    assert _turn_warnings(caplog)[-1] == "Model asked for tools after the limit (1); the turn ends with a notice"


async def test_closing_a_streamed_turn_stops_reading_the_agents_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop closes the turn, so the agent's model must stop being read, not run on in the background."""
    model = _StalledModel(messages=iter([]))
    provider = _provider(model, monkeypatch, streaming=True)

    async with (
        asyncio.timeout(5),
        aclosing(stream_turn(TURN, provider, 50, planner_setup=handing_off_to(STUB_AGENT))) as events,
    ):
        first_token = await anext(event async for event in events if event["type"] == "token")
        assert first_token == {"type": "token", "content": "one "}

    assert model.reads == ["one ", "closed"]


async def test_an_agents_reply_streams_token_by_token(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([AIMessage("Hello there friend")])), monkeypatch, streaming=True
    )

    events = await _events([], provider)

    assert events == [{"type": "token", "content": token} for token in ["Hello", " ", "there", " ", "friend"]]


async def test_a_streamed_turn_names_its_agent_before_the_agent_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """So a turn the author stops mid-reply is still the agent's."""
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("Hello there")])), monkeypatch, streaming=True)

    turn = stream_turn(TURN, provider, 50, planner_setup=handing_off_to(STUB_AGENT))
    first = await anext(turn)
    await turn.aclose()

    assert first == {"type": "routed", "routing": TurnRouting(agent=STUB_AGENT.name), "status": STUB_AGENT.status}


async def _reply(planner: PlannerSetup, provider: BaseChatProvider, stream: bool) -> str:
    """The text the author sees for one turn."""
    if not stream:
        response = await complete_turn(TURN, provider, 50, planner_setup=planner)
        return str(response.content)
    turn = stream_turn(TURN, provider, 50, planner_setup=planner)
    return "".join([event["content"] async for event in turn if event["type"] == "token"])


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_planners_own_answer_is_the_reply(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)

    reply = await _reply(
        planner_answering(AIMessage("Hello! I can help you design courses."), STUB_AGENT), provider, stream
    )

    assert reply == "Hello! I can help you design courses."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_lead_in_to_a_hand_off_never_shows(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("Here is the outline.")])), monkeypatch)
    hand_off = AIMessage(
        "Sure, passing this on.", tool_calls=[{"name": STUB_AGENT.name, "args": {"request": "An outline"}, "id": "c1"}]
    )

    reply = await _reply(planner_answering(hand_off, STUB_AGENT), provider, stream)

    assert reply == "Here is the outline."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_refusal_is_the_refusal_sentence(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    refusal = AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "c1"}])

    reply = await _reply(planner_answering(refusal, STUB_AGENT), provider, stream)

    assert reply == REFUSAL_MESSAGE


async def _answered_by(planner: PlannerSetup, provider: BaseChatProvider, stream: bool) -> TurnRouting:
    """Who the turn says answered it; a streamed turn that names nobody leaves the default."""
    if not stream:
        routing = (await complete_turn(TURN, provider, 50, planner_setup=planner)).routing
        return routing
    turn = stream_turn(TURN, provider, 50, planner_setup=planner)
    routed = [event["routing"] async for event in turn if event["type"] == "routed"]
    return cast(TurnRouting, routed[-1]) if routed else TurnRouting()


def _calling(name: str, args: dict[str, Any], call_id: str = "c1") -> AIMessage:
    """A planner reply calling the tool ``name``."""
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


def _planner_replying(*replies: AIMessage) -> PlannerSetup:
    """A turn with the stub agent whose planner replies with ``replies`` in turn, then with nothing, which ends
    the turn."""
    planner = ScriptedChatModel(messages=iter([*replies, AIMessage("")]), disable_streaming=True)
    return PlannerSetup([STUB_AGENT], planner, None)


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        ([_calling(STUB_AGENT.name, {"request": "An outline"})], TurnRouting(agent=STUB_AGENT.name)),
        ([_calling(REFUSAL_TOOL_NAME, {})], TurnRouting(refused=True)),
        ([AIMessage("Hello!")], TurnRouting()),
        (
            [_calling(STUB_AGENT.name, {}), _calling(STUB_AGENT.name, {"request": "An outline"}, "c2")],
            TurnRouting(agent=STUB_AGENT.name),
        ),
        (
            [_calling("no_such_agent", {"request": "Go"}, f"c{n}") for n in range(MAX_REJECTED_PLANNER_CALLS + 2)],
            TurnRouting(),
        ),
    ],
    ids=["hand_off", "refusal", "own_answer", "bounced_then_handed_off", "unknown_tool_until_stopped"],
)
async def test_the_turn_says_who_answered_it(
    replies: list[AIMessage], expected: TurnRouting, stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a hand-off or refusal that returned counts; a call its tool rejected names nobody."""
    provider = _provider(ScriptedChatModel(messages=repeat(AIMessage("Here is the outline."))), monkeypatch)
    assert await _answered_by(_planner_replying(*replies), provider, stream) == expected


# An agent whose reply is the sections it picked, as data.
PICKING_AGENT = replace(STUB_AGENT, structured_reply=AgentStructuredReply(Picked))


# An agent whose reply is a real SectionSelection, which Compose adds to the context.
SELECTING_AGENT = replace(STUB_AGENT, structured_reply=AgentStructuredReply(SectionSelection))


def _selecting(section_selection: SectionSelection, text: str = "") -> AIMessage:
    """An agent reply giving its structured response, the sections it selected."""
    return AIMessage(
        text, tool_calls=[{"name": "SectionSelection", "args": section_selection.model_dump(), "id": "selected"}]
    )


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_selected_sections_never_show_and_the_planner_reads_them_in_the_context(
    stream: bool, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind_current_user_id(1)
    session.add(Document(id=7, user_id=1, name="Biology.pdf", status=DocumentStatus.READY))
    session.add(DocumentChunk(id=1, source_name="Biology.pdf", chapter="Cells", content="Cells divide."))
    session.add(DocumentChunkLink(document_id=7, chunk_id=1))
    await session.commit()
    section_selection = SectionSelection(
        documents=[DocumentSections(document_id=7, sections=[SectionRef(chapter="Cells")])]
    )
    provider = _provider(
        ScriptedChatModel(messages=iter([_selecting(section_selection, text="Looking.")])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner_model = RecordingChatModel(
        messages=iter([_calling(SELECTING_AGENT.name, {"request": "Find it"}), AIMessage("Found one section.")]),
        disable_streaming=True,
    )
    planner = PlannerSetup([SELECTING_AGENT], planner_model, None)

    if stream:
        turn = stream_turn(TURN, provider, 50, planner_setup=planner)
        shown = "".join([event["content"] async for event in turn if event["type"] == "token"])
    else:
        shown = (await complete_turn(TURN, provider, 50, planner_setup=planner)).content

    assert shown == "Found one section."
    assert planner_model.seen[1][-1].text == f"{STEP_RESULT_HEADING}\n{SECTIONS_FOUND_HEADING}\n- Biology.pdf: Cells"
    document_text = "[Document: Biology.pdf, section: Cells]\n\nCells divide."
    assert any(document_text in message.text for message in planner_model.seen[1])


async def test_a_selection_is_reported_once_its_sections_are_in_the_context(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A selection reaches the stream after the context has the sections it selected."""
    bind_current_user_id(1)
    session.add(Document(id=7, user_id=1, name="Biology.pdf", status=DocumentStatus.READY))
    session.add(DocumentChunk(id=1, source_name="Biology.pdf", chapter="Cells", content="Cells divide."))
    session.add(DocumentChunkLink(document_id=7, chunk_id=1))
    await session.commit()
    section_selection = SectionSelection(
        documents=[DocumentSections(document_id=7, sections=[SectionRef(chapter="Cells")])]
    )
    provider = _provider(
        ScriptedChatModel(messages=iter([_selecting(section_selection)])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner_model = RecordingChatModel(
        messages=iter([_calling(SELECTING_AGENT.name, {"request": "Find it"}), AIMessage("Found.")]),
        disable_streaming=True,
    )
    planner = PlannerSetup([SELECTING_AGENT], planner_model, None)

    turn = stream_turn(TURN, provider, 50, planner_setup=planner)
    sections_in_context = [
        len(planner.context.documents.sections) async for event in turn if event["type"] == "structured_reply"
    ]

    assert sections_in_context == [1]


async def test_a_structured_reply_is_reported_on_the_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([create_picked_message()])), monkeypatch, provider_and_model=TOOL_CALL_PROVIDER
    )
    planner_model = RecordingChatModel(
        messages=iter([_calling(PICKING_AGENT.name, {"request": "Find it"}), AIMessage("")]), disable_streaming=True
    )

    turn = stream_turn(TURN, provider, 50, planner_setup=PlannerSetup([PICKING_AGENT], planner_model, None))
    replies = [event async for event in turn if event["type"] == "structured_reply"]

    assert replies == [{"type": "structured_reply", "agent": PICKING_AGENT.name, "reply": Picked(sections=["1.2"])}]


def _create_picking_planner(
    failing: bool = False, answer: str | None = None, calls_again: bool = False
) -> PlannerSetup:
    """Create a turn whose planner hands every message to the picking agent, which has the ``record`` tool.

    Args:
        failing: Whether the ``record`` tool fails.
        answer: What the planner writes once the step has run, or None for a planner that writes nothing.
        calls_again: Whether the planner hands off to the agent again with what it writes after the step.

    Returns:
        The planner.
    """

    async def record(step: int) -> dict[str, int]:
        """Record a step."""
        if failing:
            raise ToolFailure("The step could not be recorded.")
        return {"step": step}

    agent = replace(PICKING_AGENT, tools=(Tool(record),))
    if answer is None and not calls_again:
        return handing_off_to(agent)
    after_step = AIMessage(answer or "")
    if calls_again:
        after_step = AIMessage(answer or "", tool_calls=[{**hand_off(agent).tool_calls[0], "id": "hand_off_again"}])
    planner_model = RecordingChatModel(messages=iter([hand_off(agent), after_step]), disable_streaming=True)
    return PlannerSetup([agent], planner_model, None)


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.parametrize(
    ("answer", "expected"),
    [("Here is what happened.", "Here is what happened."), ("", STEP_NOT_FINISHED_NOTICE)],
    ids=["planner_text", "no_text"],
)
async def test_a_call_the_planner_makes_after_a_failed_step_ends_the_turn_on_what_the_author_is_shown(
    stream: bool, answer: str, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner = _create_picking_planner(True, answer, True)

    assert await _reply(planner, provider, stream) == expected


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_planners_text_after_a_step_that_finished_is_shown_once(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner = _create_picking_planner(False, "Here is what happened.")

    assert await _reply(planner, provider, stream) == "Here is what happened."


async def test_a_structured_reply_is_never_shown_as_a_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )

    turn = stream_turn(TURN, provider, 50, planner_setup=_create_picking_planner())
    tool_events = [event async for event in turn if event["type"] in ("tool_start", "tool_end")]

    assert tool_events == [TOOL_START, TOOL_END]


async def test_a_structured_reply_is_not_one_of_the_turns_tool_executions(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )

    response = await complete_turn(TURN, provider, 50, planner_setup=_create_picking_planner())

    assert [execution["tool"] for execution in response.metadata["tool_executions"]] == ["record"]
    assert response.metadata["num_executions"] == 1


async def test_a_structured_reply_after_the_last_allowed_tool_call_is_not_over_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )

    response = await complete_turn(TURN, provider, 1, planner_setup=_create_picking_planner())

    assert response.metadata["limit_reached"] is False


async def test_a_structured_agent_still_has_its_other_tool_calls_blocked_past_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1, 2), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )

    response = await complete_turn(TURN, provider, 1, planner_setup=_create_picking_planner())

    assert response.metadata["limit_reached"] is True
    assert response.metadata["num_executions"] == 1
    # The turn does not end on the notice that a model gets for asking for tools again after the block.
    assert response.content == ""


async def test_a_native_structured_reply_is_reported_on_the_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([create_native_picked_message()])), monkeypatch)

    turn = stream_turn(TURN, provider, 50, planner_setup=_create_picking_planner())
    replies = [event async for event in turn if event["type"] == "structured_reply"]

    assert replies == [{"type": "structured_reply", "agent": PICKING_AGENT.name, "reply": Picked(sections=["1.2"])}]


async def test_a_native_structured_reply_after_a_blocked_call_finishes_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reply is the model's last message and calls no tool, so the limit that blocked a call before it does
    not stop it."""
    replies = iter([_calls(1, 2), create_native_picked_message()])
    provider = _provider(ScriptedChatModel(messages=replies), monkeypatch)

    turn = stream_turn(TURN, provider, 1, planner_setup=_create_picking_planner())
    events = [event async for event in turn if event["type"] in ("structured_reply", "step_status_updated")]

    assert sorted(event["type"] for event in events) == ["step_status_updated", "structured_reply"]
    assert [event["outcome"] for event in events if event["type"] == "step_status_updated"] == [StepOutcome.FINISHED]


async def test_a_native_structured_reply_after_a_blocked_call_does_not_end_the_turn_on_the_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([_calls(1, 2), create_native_picked_message()])), monkeypatch)

    response = await complete_turn(TURN, provider, 1, planner_setup=_create_picking_planner())

    assert response.metadata["limit_reached"] is True
    assert response.content == ""


async def test_a_native_structured_reply_after_a_failed_tool_call_leaves_the_step_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([_calls(1), create_native_picked_message()])), monkeypatch)

    turn = stream_turn(TURN, provider, 50, planner_setup=_create_picking_planner(failing=True))
    outcomes = [event["outcome"] async for event in turn if event["type"] == "step_status_updated"]

    assert outcomes == [StepOutcome.FAILED]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_native_structured_reply_that_cannot_be_read_ends_the_turn_with_a_notice(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("I found nothing.")])), monkeypatch)
    planner = _create_picking_planner()

    if stream:
        turn = stream_turn(TURN, provider, 50, planner_setup=planner)
        shown = "".join([event["content"] async for event in turn if event["type"] == "token"])
    else:
        shown = (await complete_turn(TURN, provider, 50, planner_setup=planner)).content

    assert shown == STEP_NOT_FINISHED_NOTICE


async def test_a_structured_reply_after_a_failed_tool_call_leaves_the_step_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )

    turn = stream_turn(TURN, provider, 50, planner_setup=_create_picking_planner(failing=True))
    outcomes = [event["outcome"] async for event in turn if event["type"] == "step_status_updated"]

    assert outcomes == [StepOutcome.FAILED]


@pytest.mark.parametrize(
    ("failing", "outcome"),
    [(True, StepOutcome.FAILED), (False, StepOutcome.FINISHED)],
    ids=["tool_failed", "tool_succeeded"],
)
async def test_the_planner_answers_after_a_step_of_a_structured_agent_whether_or_not_it_failed(
    failing: bool, outcome: StepOutcome, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The structured reply says what the step left behind, so the planner tells the author instead of a notice."""
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner = _create_picking_planner(failing=failing, answer="Here is what happened.")

    turn = stream_turn(TURN, provider, 50, planner_setup=planner)
    events = [event async for event in turn]

    shown = "".join(event["content"] for event in events if event["type"] == "token")
    assert shown == "Here is what happened."
    assert [event["outcome"] for event in events if event["type"] == "step_status_updated"] == [outcome]
    assert '{"sections":["1.2"]}' in cast(RecordingChatModel, planner.planner_llm).seen[1][-1].text


async def test_a_step_of_a_structured_agent_that_failed_tells_the_planner_it_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([_calls(1), create_picked_message()])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner = _create_picking_planner(failing=True, answer="Here is what happened.")

    await complete_turn(TURN, provider, 50, planner_setup=planner)

    assert cast(RecordingChatModel, planner.planner_llm).seen[1][-1].text.startswith(STEP_FAILED_NOTE)


@pytest.mark.usefixtures("session")
async def test_a_turn_returns_the_document_sections_its_steps_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    bind_current_user_id(1)
    section_selection = SectionSelection(
        documents=[DocumentSections(document_id=7, sections=[SectionRef(chapter="Cells")])]
    )
    provider = _provider(
        ScriptedChatModel(messages=iter([_selecting(section_selection)])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner_model = RecordingChatModel(
        messages=iter([_calling(SELECTING_AGENT.name, {"request": "Find it"}), AIMessage("")]), disable_streaming=True
    )

    response = await complete_turn(
        TURN, provider, 50, planner_setup=PlannerSetup([SELECTING_AGENT], planner_model, None)
    )

    assert response.section_selections == [section_selection]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_structured_agent_that_answers_in_text_ends_the_turn_with_a_notice(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The author is shown none of the agent's text, only that the step could not be finished."""
    provider = _provider(
        ScriptedChatModel(messages=iter([AIMessage("I found nothing.")])),
        monkeypatch,
        provider_and_model=TOOL_CALL_PROVIDER,
    )
    planner_model = RecordingChatModel(
        messages=iter([_calling(PICKING_AGENT.name, {"request": "Find it"}), AIMessage("")]), disable_streaming=True
    )
    planner = PlannerSetup([PICKING_AGENT], planner_model, None)

    if stream:
        turn = stream_turn(TURN, provider, 50, planner_setup=planner)
        shown = "".join([event["content"] async for event in turn if event["type"] == "token"])
    else:
        shown = (await complete_turn(TURN, provider, 50, planner_setup=planner)).content

    assert shown == STEP_NOT_FINISHED_NOTICE
    assert len(planner_model.seen) == 1


async def test_an_agents_own_tool_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[str] = []
    provider = _provider(ScriptedChatModel(messages=iter([_calls(1), AIMessage("Recorded.")])), monkeypatch)

    events = await _events(runs, provider)

    assert events == [TOOL_START, TOOL_END, {"type": "token", "content": "Recorded."}]
    assert runs == ["start 1", "end 1"]


async def test_the_agents_model_is_made_to_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model made with streaming off writes its whole reply before any of it reaches the author."""
    made_with_streaming: list[bool] = []
    model = ScriptedChatModel(messages=iter([AIMessage("Here is the lesson.")]))
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")

    def make_model(streaming: bool = False) -> ScriptedChatModel:
        made_with_streaming.append(streaming)
        return model

    monkeypatch.setattr(provider, "_create_llm", make_model)

    await complete_turn(TURN, provider, 50, planner_setup=handing_off_to(STUB_AGENT))

    assert made_with_streaming == [True]


def _step(agent: str, task: str) -> dict[str, str]:
    """One step of a plan: ``task``, done by ``agent``."""
    return {"agent": agent, "task": task}


def _two_step_turn(*then: AIMessage) -> PlannerSetup:
    """A turn with the stub and other agents whose planner plans a step for each, hands each its step, then
    replies ``then``."""
    plan = {"steps": [_step(STUB_AGENT.name, "Write the lesson"), _step(OTHER_AGENT.name, "Build the activity")]}
    replies = [
        _calling(SHOW_PLAN_TOOL_NAME, plan, "plan"),
        _calling(STUB_AGENT.name, {"request": "Write the lesson", "step": 1}, "c1"),
        _calling(OTHER_AGENT.name, {"request": "Build the activity", "step": 2}, "c2"),
        *then,
    ]
    return PlannerSetup(
        [STUB_AGENT, OTHER_AGENT],
        ScriptedChatModel(messages=iter(replies), disable_streaming=True),
        None,
    )


def _two_replies(monkeypatch: pytest.MonkeyPatch) -> BaseChatProvider:
    replies = iter([finished_step("Here is the lesson."), finished_step("Here is the activity.")])
    return _provider(ScriptedChatModel(messages=replies), monkeypatch)


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_each_steps_reply_shows_apart_and_the_planner_adds_nothing_after_an_agent(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent's reply, with any question or choices in it, stays the last thing the author reads."""
    reply = await _reply(_two_step_turn(AIMessage("Both are ready!")), _two_replies(monkeypatch), stream)

    assert reply == "Here is the lesson.\n\nHere is the activity."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_turn_ends_at_the_choices_an_agent_offered(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """The author answers the agent before the next step runs."""
    choices = "Which level?\n\n```options single\nBeginner\nAdvanced\n```"
    replies = iter([AIMessage(choices), AIMessage("Here is the activity.")])
    provider = _provider(ScriptedChatModel(messages=replies), monkeypatch)

    reply = await _reply(_two_step_turn(AIMessage("Both are ready!")), provider, stream)

    assert reply == choices


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_limit_notice_shows_even_after_an_agent_wrote(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=repeat(finished_step("Here is the lesson."))), monkeypatch)
    steps = range(1, MAX_STEPS_PER_TURN + 1)
    planner = _planner_replying(
        _calling(SHOW_PLAN_TOOL_NAME, {"steps": [_step(STUB_AGENT.name, f"Write {n}") for n in steps]}, "plan"),
        *(_calling(STUB_AGENT.name, {"request": "Write the lesson", "step": n}, f"c{n}") for n in steps),
        _calling(STUB_AGENT.name, {"request": "Write the lesson"}, "over"),
    )

    reply = await _reply(planner, provider, stream)

    assert reply.endswith(f"Here is the lesson.\n\n{LIMIT_NOTICE}")


async def test_a_step_never_starts_for_a_reader_that_stops_when_it_is_announced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))
    provider = _provider(agent_model, monkeypatch)

    turn = stream_turn(TURN, provider, 50, planner_setup=handing_off_to(STUB_AGENT))
    first = await anext(turn)
    await turn.aclose()

    assert first["type"] == "routed"
    assert agent_model.seen == []


async def test_a_turn_lists_its_steps_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    response = await complete_turn(TURN, _two_replies(monkeypatch), 50, planner_setup=_two_step_turn(AIMessage("")))

    assert response.metadata["agents"] == [STUB_AGENT.name, OTHER_AGENT.name]


async def test_a_turn_the_planner_answers_has_no_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)

    response = await complete_turn(TURN, provider, 50, planner_setup=planner_answering(AIMessage("Hello!"), STUB_AGENT))

    assert response.metadata["agents"] == []


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_refusal_after_an_agents_reply_shows_apart_from_it(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")])), monkeypatch)
    planner = _planned_turn(
        _plan_call(),
        _calling(STUB_AGENT.name, {"request": "Write the lesson", "step": 1}),
        _calling(REFUSAL_TOOL_NAME, {}, "c2"),
    )

    assert await _reply(planner, provider, stream) == f"Here is the lesson.\n\n{REFUSAL_MESSAGE}"


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_planner_answers_when_the_agent_wrote_nothing(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([returned_to_planner_step()])), monkeypatch)
    planner = _planner_replying(
        _calling(STUB_AGENT.name, {"request": "Write the lesson"}), AIMessage("Nothing came back.")
    )

    assert await _reply(planner, provider, stream) == "Nothing came back."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_planner_answers_when_a_later_agent_wrote_nothing(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = iter([finished_step("Here is the lesson."), finished_step("")])
    provider = _provider(ScriptedChatModel(messages=replies), monkeypatch)

    reply = await _reply(_two_step_turn(AIMessage("The activity could not be built.")), provider, stream)

    assert reply == "Here is the lesson.\n\nThe activity could not be built."


async def test_a_turns_reply_metadata_is_the_agents_not_the_planners(monkeypatch: pytest.MonkeyPatch) -> None:
    lesson = AIMessage("Here is the lesson.", response_metadata={"model_name": "the-authors-model"})
    provider = _provider(ScriptedChatModel(messages=iter([lesson])), monkeypatch)
    planner = _planner_replying(
        _calling(STUB_AGENT.name, {"request": "Write the lesson"}),
        AIMessage("", response_metadata={"model_name": "the-planners-model"}),
    )

    response = await complete_turn(TURN, provider, 50, planner_setup=planner)

    assert response.metadata["response_metadata"]["model_name"] == "the-authors-model"


async def test_an_agent_may_answer_again_after_another_step(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = iter(
        [finished_step("Here is the lesson."), finished_step("Here is the activity."), AIMessage("Lesson, revised.")]
    )
    tasks = (STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity"), (STUB_AGENT.name, "Revise")
    planner = _planned_turn(
        _calling(SHOW_PLAN_TOOL_NAME, {"steps": [_step(agent, task) for agent, task in tasks]}, "plan"),
        *(
            _calling(agent, {"request": task, "step": number}, f"c{number}")
            for number, (agent, task) in enumerate(tasks, start=1)
        ),
    )

    response = await complete_turn(
        TURN, _provider(ScriptedChatModel(messages=replies), monkeypatch), 50, planner_setup=planner
    )

    assert response.metadata["agents"] == [STUB_AGENT.name, OTHER_AGENT.name, STUB_AGENT.name]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_the_plan_is_left_out_of_the_reply(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = {"steps": [_step(STUB_AGENT.name, "Write the lesson"), _step(OTHER_AGENT.name, "Build the activity")]}
    replies = [
        _calling(SHOW_PLAN_TOOL_NAME, plan, "plan"),
        _calling(STUB_AGENT.name, {"request": "Write the lesson", "step": 1}, "c1"),
        _calling(OTHER_AGENT.name, {"request": "Build the activity", "step": 2}, "c2"),
        AIMessage(""),
    ]
    turn = PlannerSetup(
        [STUB_AGENT, OTHER_AGENT],
        ScriptedChatModel(messages=iter(replies), disable_streaming=True),
        None,
    )

    reply = await _reply(turn, _two_replies(monkeypatch), stream)

    assert reply == "Here is the lesson.\n\nHere is the activity."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_rejected_plan_never_shows(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    planner = _planner_replying(
        _calling(SHOW_PLAN_TOOL_NAME, {"steps": [_step(STUB_AGENT.name, "Write the lesson")]}), AIMessage("What for?")
    )

    assert await _reply(planner, provider, stream) == "What for?"


# The plan the planner of these turns makes: the stub agent writes, then the other agent builds.
WRITE_THEN_BUILD = (PlannedStep(STUB_AGENT.name, "Write the lesson"), PlannedStep(OTHER_AGENT.name, "Build it"))


def _planned_turn(*then: AIMessage, existing_plan: ExistingPlan | None = None) -> PlannerSetup:
    """A turn with the stub and other agents whose planner replies ``then``, carrying on ``existing_plan`` if given."""
    return PlannerSetup(
        [STUB_AGENT, OTHER_AGENT],
        ScriptedChatModel(messages=iter([*then, AIMessage("")]), disable_streaming=True),
        existing_plan,
    )


def _plan_call() -> AIMessage:
    steps = [_step(step.agent, step.task) for step in WRITE_THEN_BUILD]
    return _calling(SHOW_PLAN_TOOL_NAME, {"steps": steps}, "plan")


async def test_a_turn_that_stops_partway_through_its_plan_saves_it(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("Who are your learners?")])), monkeypatch)
    turn = _planned_turn(_plan_call(), _calling(STUB_AGENT.name, {"request": "Write the lesson", "step": 1}, "c1"))

    response = await complete_turn(TURN, provider, 50, planner_setup=turn)

    assert response.metadata["plan"] == asdict(
        ExistingPlan(WRITE_THEN_BUILD, current_step=1, has_current_step_run=False)
    )


async def test_a_turn_that_finishes_an_existing_plan_saves_none(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([finished_step("Here is the activity.")])), monkeypatch)
    turn = _planned_turn(
        _calling(OTHER_AGENT.name, {"request": "Build it", "step": 2}, "c1"),
        existing_plan=ExistingPlan(WRITE_THEN_BUILD, current_step=1),
    )

    response = await complete_turn(TURN, provider, 50, planner_setup=turn)

    assert "plan" not in response.metadata
    assert response.metadata["agents"] == [OTHER_AGENT.name]


async def test_a_turn_saves_the_agent_of_a_step_in_progress_and_none_once_it_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _provider(
        ScriptedChatModel(messages=iter([AIMessage("Who is it for?"), finished_step("Here is the activity.")])),
        monkeypatch,
    )
    existing_plan = ExistingPlan(WRITE_THEN_BUILD, current_step=1)
    step = _calling(OTHER_AGENT.name, {"request": "Build it", "step": 2}, "c1")

    waiting = await complete_turn(TURN, provider, 50, planner_setup=_planned_turn(step, existing_plan=existing_plan))
    finished = await complete_turn(TURN, provider, 50, planner_setup=_planned_turn(step, existing_plan=existing_plan))

    assert waiting.metadata["agent_in_progress"] == OTHER_AGENT.name
    assert "agent_in_progress" not in finished.metadata


async def test_a_turn_saves_the_call_its_agent_proposed_and_asks_the_author(monkeypatch: pytest.MonkeyPatch) -> None:
    deleted: list[str] = []

    async def delete_page(page_url: str) -> str:
        """Delete a page."""
        deleted.append(page_url)
        return "Deleted."

    call = {"name": "delete_page", "args": {"page_url": "intro"}, "id": "delete"}
    model = ScriptedChatModel(messages=iter([AIMessage("I'll delete the page.", tool_calls=[call])]))
    turn = handing_off_to(replace(STUB_AGENT, tools=(Tool(delete_page, approval_required=True),)))

    response = await complete_turn(TURN, _provider(model, monkeypatch), 50, planner_setup=turn)

    assert deleted == []
    assert response.metadata["agent_proposed_call"] == {"name": "delete_page", "args": {"page_url": "intro"}}
    assert response.metadata["agent_in_progress"] == STUB_AGENT.name
    assert response.content.startswith(
        "I'll delete the page.\n\nShall I make this change?\n\n```proposed-call delete_page\n"
    )


def _changing_pages(ran: list[str], failing: str | None = None) -> PlannerSetup:
    """A turn whose agent in progress has two tools that require approval, ``delete_page`` and ``publish_page``. A
    tool that runs adds its name and page to ``ran``, and the one named ``failing`` fails."""

    async def delete_page(page_url: str) -> str:
        """Delete a page."""
        ran.append(f"delete_page {page_url}")
        if failing == "delete_page":
            raise ToolFailure("The page is locked.")
        return "Deleted."

    async def publish_page(page_url: str) -> str:
        """Publish a page."""
        ran.append(f"publish_page {page_url}")
        return "Published."

    tools = (Tool(delete_page, approval_required=True), Tool(publish_page, approval_required=True))
    return replace(handing_off_to(replace(STUB_AGENT, tools=tools)), agent_in_progress=STUB_AGENT.name)


APPROVED = AgentProposedCall("delete_page", {"page_url": "intro"})


async def test_the_approved_call_runs_before_the_agent_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    model = RecordingChatModel(messages=iter([AIMessage("The page is deleted.")]))
    turn = replace(_changing_pages(ran), approved_call=APPROVED)

    response = await complete_turn(TURN, _provider(model, monkeypatch), 50, planner_setup=turn)

    assert ran == ["delete_page intro"]
    assert [message.text for message in model.seen[0] if message.type == "tool"] == ["Deleted."]
    executions = response.metadata["tool_executions"]
    assert [(execution["tool"], execution["failure"]) for execution in executions] == [("delete_page", None)]
    assert response.content == "The page is deleted."
    assert "agent_proposed_call" not in response.metadata


async def test_a_call_the_agent_makes_after_the_approved_one_is_proposed(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    publishing = {"name": "publish_page", "args": {"page_url": "outro"}, "id": "publish"}
    model = ScriptedChatModel(messages=iter([AIMessage("Deleted. Next I'll publish.", tool_calls=[publishing])]))
    turn = replace(_changing_pages(ran), approved_call=APPROVED)

    response = await complete_turn(TURN, _provider(model, monkeypatch), 50, planner_setup=turn)

    assert ran == ["delete_page intro"]
    assert response.metadata["agent_proposed_call"] == {"name": "publish_page", "args": {"page_url": "outro"}}


async def test_a_step_whose_approved_call_failed_stays_in_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    model = RecordingChatModel(messages=iter([AIMessage("The page is locked, so I could not delete it.")]))
    turn = replace(_changing_pages(ran, failing="delete_page"), approved_call=APPROVED)

    response = await complete_turn(TURN, _provider(model, monkeypatch), 50, planner_setup=turn)

    results = [message.text for message in model.seen[0] if message.type == "tool"]
    assert results == ["Error executing tool 'delete_page': The page is locked."]
    assert response.metadata["agent_in_progress"] == STUB_AGENT.name
    assert response.content == "The page is locked, so I could not delete it."


async def test_the_approved_call_runs_only_for_the_agent_in_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    model = ScriptedChatModel(messages=iter([AIMessage("Hello.")]))
    turn = replace(_changing_pages(ran), agent_in_progress=None, approved_call=APPROVED)

    await complete_turn(TURN, _provider(model, monkeypatch), 50, planner_setup=turn)

    assert ran == []


async def test_a_turn_about_something_else_leaves_the_existing_plan_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    existing_plan = ExistingPlan(WRITE_THEN_BUILD, current_step=1)
    turn = _planned_turn(AIMessage("Call it Biscuit."), existing_plan=existing_plan)

    response = await complete_turn(TURN, provider, 50, planner_setup=turn)

    assert response.metadata["plan"] == asdict(existing_plan)


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.parametrize("outcome", [StepOutcome.FINISHED, StepOutcome.FAILED])
async def test_a_turn_about_something_else_ends_by_telling_the_author_the_existing_plan_waits(
    outcome: StepOutcome, stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": outcome}, "id": "callback"}
    answer = AIMessage("Here is what I found.", tool_calls=[report])
    provider = _provider(ScriptedChatModel(messages=iter([answer])), monkeypatch)
    existing_plan = ExistingPlan(WRITE_THEN_BUILD, current_step=1)
    turn = _planned_turn(_calling(OTHER_AGENT.name, {"request": "List the courses"}), existing_plan=existing_plan)

    if stream:
        events = stream_turn(TURN, provider, 50, planner_setup=turn)
        shown = "".join([event["content"] async for event in events if event["type"] == "token"])
    else:
        shown = (await complete_turn(TURN, provider, 50, planner_setup=turn)).content

    waiting = PLAN_WAITING_NOTICE.format(number=2, total=2, task="Build it")
    assert shown == f"Here is what I found.\n\n{waiting}"


async def test_a_turn_whose_planner_drops_the_existing_plan_saves_none(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    turn = _planned_turn(
        _calling(DROP_PLAN_TOOL_NAME, {}),
        AIMessage("I've stopped there."),
        existing_plan=ExistingPlan(WRITE_THEN_BUILD, current_step=1),
    )

    response = await complete_turn(TURN, provider, 50, planner_setup=turn)

    assert "plan" not in response.metadata
    assert response.content == "I've stopped there."


async def test_a_streamed_turn_reports_the_plan_its_planner_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([])), monkeypatch)
    turn = _planned_turn(
        _calling(DROP_PLAN_TOOL_NAME, {}), existing_plan=ExistingPlan(WRITE_THEN_BUILD, current_step=1)
    )

    events = [event async for event in stream_turn(TURN, provider, 50, planner_setup=turn)]

    assert {"type": "plan_dropped"} in events


async def test_a_turn_stopped_at_its_limit_leaves_the_plan_waiting_at_the_next_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agents = [STUB_AGENT.name, OTHER_AGENT.name] * 4
    steps = tuple(PlannedStep(agent, f"Part {number}") for number, agent in enumerate(agents, start=1))
    provider = _provider(ScriptedChatModel(messages=repeat(finished_step("Here it is."))), monkeypatch)
    calls = [
        _calling(agent, {"request": f"Part {number}", "step": number}, f"c{number}")
        for number, agent in enumerate(agents[: MAX_STEPS_PER_TURN + 1], start=1)
    ]

    response = await complete_turn(
        TURN, provider, 50, planner_setup=_planned_turn(*calls, existing_plan=ExistingPlan(steps, 1, False))
    )

    assert response.metadata["plan"] == asdict(
        ExistingPlan(steps, current_step=MAX_STEPS_PER_TURN + 1, has_current_step_run=False)
    )
    assert response.content.endswith("Continue\nStop here\n```")


async def test_a_streamed_turn_reports_its_step_status(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("Who are your learners?")])), monkeypatch)

    turn = stream_turn(TURN, provider, 50, planner_setup=handing_off_to(STUB_AGENT))
    statuses = [event async for event in turn if event["type"] == "step_status_updated"]

    assert statuses == [{"type": "step_status_updated", "agent": STUB_AGENT.name, "outcome": "in_progress"}]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_message_goes_straight_to_the_agent_in_progress(stream: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(ScriptedChatModel(messages=iter([AIMessage("And how long is the course?")])), monkeypatch)
    # The planner, if asked, hands the message to the other agent.
    turn = replace(_planned_turn(_calling(OTHER_AGENT.name, {"request": "x"})), agent_in_progress=STUB_AGENT.name)

    assert await _answered_by(turn, provider, stream) == TurnRouting(agent=STUB_AGENT.name)
