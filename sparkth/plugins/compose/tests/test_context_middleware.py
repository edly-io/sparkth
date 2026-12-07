"""The turn's context reaches every model call on its last user message, and nowhere else."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from sparkth.lib.llm import BaseChatProvider, get_provider
from sparkth.plugins.compose.constants import CONTEXT_HEADING
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.lib.constants import SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.llm import complete_turn, stream_turn
from sparkth.plugins.compose.planner import PlannerSetup
from sparkth.plugins.compose.schemas import UploadedFile
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT
from sparkth.plugins.compose.tests.helpers import RecordingChatModel, finished_step

NOTES = UploadedFile(name="notes.txt", text="Cells divide.")
OUTLINE = UploadedFile(name="outline.md", text="Week 1: cells.")
TURN = [{"role": "user", "content": "Write a lesson and an activity."}]


def _calling(agent: str, step: int) -> AIMessage:
    """A planner reply giving step ``step`` of the plan to ``agent``."""
    args = {"request": "Go ahead.", "step": step}
    return AIMessage("", tool_calls=[{"name": agent, "args": args, "id": f"c{step}"}])


def _two_step_planner() -> RecordingChatModel:
    """A planner's model that plans a step for the stub agent and one for the other agent, gives each its
    step, then ends the turn."""
    steps = [{"agent": STUB_AGENT.name, "task": "Write the lesson"}, {"agent": OTHER_AGENT.name, "task": "Build it"}]
    plan = AIMessage("", tool_calls=[{"name": SHOW_PLAN_TOOL_NAME, "args": {"steps": steps}, "id": "plan"}])
    replies = [plan, _calling(STUB_AGENT.name, 1), _calling(OTHER_AGENT.name, 2), AIMessage("")]
    return RecordingChatModel(messages=iter(replies), disable_streaming=True)


def _two_replies() -> RecordingChatModel:
    """The agents' model, which answers each of the two steps and reports it finished."""
    replies = [finished_step("Here is the lesson."), finished_step("Here is the activity.")]
    return RecordingChatModel(messages=iter(replies))


def _provider(agent_model: RecordingChatModel, monkeypatch: pytest.MonkeyPatch) -> BaseChatProvider:
    """A provider whose agents all run on ``agent_model``, answering whole messages."""
    agent_model.disable_streaming = True
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: agent_model)
    return provider


def _get_user_messages(call: list[BaseMessage]) -> list[HumanMessage]:
    return [message for message in call if isinstance(message, HumanMessage)]


async def _run(
    context: Context,
    monkeypatch: pytest.MonkeyPatch,
    turn: list[dict[str, Any]] = TURN,
    agent_model: RecordingChatModel | None = None,
) -> tuple[list[list[BaseMessage]], list[list[BaseMessage]]]:
    """Run a two-step turn with ``context`` and return the calls the planner's model got, then the agents'."""
    planner_model = _two_step_planner()
    agent_model = agent_model or _two_replies()
    planner_setup = PlannerSetup([STUB_AGENT, OTHER_AGENT], planner_model, None, context)
    await complete_turn(turn, _provider(agent_model, monkeypatch), 50, planner_setup=planner_setup)
    return planner_model.seen, agent_model.seen


async def test_the_planner_and_each_step_read_the_context_on_their_last_user_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = Context(FileContext([NOTES]))

    planner_calls, agent_calls = await _run(context, monkeypatch)

    assert len(planner_calls) == 4
    assert len(agent_calls) == 2
    for call in [*planner_calls, *agent_calls]:
        assert str(_get_user_messages(call)[-1].content).endswith(f"\n\n{context.format()}")


async def test_only_the_last_user_message_of_a_call_carries_the_context(monkeypatch: pytest.MonkeyPatch) -> None:
    turn = [
        {"role": "user", "content": "Hello."},
        {"role": "assistant", "content": "Hi! What shall we make?"},
        *TURN,
    ]

    planner_calls, _agent_calls = await _run(Context(FileContext([NOTES])), monkeypatch, turn)

    for call in planner_calls:
        first, last = _get_user_messages(call)
        assert first.content == "Hello."
        assert str(last.content).count(CONTEXT_HEADING) == 1


class _UploadingModel(RecordingChatModel):
    """An agents' model during whose first call the outline is added to ``files``."""

    files: Any = None

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        result = super()._generate(messages, *args, **kwargs)
        if len(self.seen) == 1:
            self.files.files.append(OUTLINE)
        return result


async def test_context_added_during_the_turn_reaches_the_calls_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    context = Context(FileContext([NOTES]))
    agent_model = _UploadingModel(
        messages=iter([finished_step("Here is the lesson."), finished_step("Here is the activity.")]),
        files=context.files,
    )

    planner_calls, agent_calls = await _run(context, monkeypatch, agent_model=agent_model)

    assert "outline.md" not in str(_get_user_messages(agent_calls[0])[-1].content)
    assert "outline.md" in str(_get_user_messages(agent_calls[1])[-1].content)
    assert "outline.md" in str(_get_user_messages(planner_calls[-1])[-1].content)


async def test_the_author_never_reads_the_context(monkeypatch: pytest.MonkeyPatch) -> None:
    planner_setup = PlannerSetup([STUB_AGENT, OTHER_AGENT], _two_step_planner(), None, Context(FileContext([NOTES])))

    turn = stream_turn(TURN, _provider(_two_replies(), monkeypatch), 50, planner_setup=planner_setup)
    shown = "".join([event["content"] async for event in turn if event["type"] == "token"])

    assert shown == "Here is the lesson.\n\nHere is the activity."


async def test_a_turn_with_no_context_sends_its_messages_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    planner_calls, agent_calls = await _run(Context(), monkeypatch)

    assert _get_user_messages(planner_calls[0])[-1].content == TURN[0]["content"]
    for call in [*planner_calls, *agent_calls]:
        assert all(CONTEXT_HEADING not in str(message.content) for message in call)


async def test_a_message_made_of_blocks_gets_the_context_as_a_text_block(monkeypatch: pytest.MonkeyPatch) -> None:
    context = Context(FileContext([NOTES]))
    blocks = [{"type": "text", "text": "Describe this."}]

    planner_calls, _agent_calls = await _run(context, monkeypatch, [{"role": "user", "content": blocks}])

    assert _get_user_messages(planner_calls[0])[-1].content == [*blocks, {"type": "text", "text": context.format()}]
