"""How Compose's planner hands a message to its agents, one step after another, answers it itself, or refuses it."""

from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import count, repeat
from typing import Any, cast

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool

from sparkth.core.i18n import locale_context
from sparkth.lib.audit.callbacks import AUDIT_AT_HANDLER_TAG
from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.testing import AddTranslation, AuditEventsFetcher, ScriptedChatModel
from sparkth.plugins.compose.constants import (
    APPROVAL_REQUIRED_METADATA_KEY,
    MAX_PLAN_STEPS,
    MAX_STEPS_PER_TURN,
    MAX_STRUCTURED_REPLY_ATTEMPTS,
    PLAN_TASK_MAX_CHARS,
    PLAN_WAITING_NOTICE,
    PLANNER_DIRECT_REQUEST,
    PLANNER_STEP_REQUEST,
    PROPOSED_CALL_FENCE,
    REFUSAL_MESSAGE,
    REJECT_AGENT_RETURNED_MESSAGE,
    REJECT_MISSING_STEP_NUMBER,
    REJECT_OTHER_AGENTS_STEP,
    REJECT_PLAN_AFTER_A_STEP,
    REJECT_SECOND_PLAN,
    REJECT_STEP_AFTER_PLAN,
    REJECT_STEP_NOT_NEXT,
    REJECT_STEP_WHILE_PLAN_WAITS,
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    STEP_FAILED_NOTE,
    STEP_NOT_FINISHED_NOTICE,
    STEP_RESULT_HEADING,
    STEP_RESULT_TAIL_CHARS,
    STOPPED_EARLY_NOTICE,
)
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.enums import StepOutcome, TurnEventType
from sparkth.plugins.compose.lib.constants import DROP_PLAN_TOOL_NAME, REFUSAL_TOOL_NAME, SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.lib.enums import OptionsFence
from sparkth.plugins.compose.lib.hooks import Agent, AgentStructuredReply
from sparkth.plugins.compose.llm import build_turn_agent
from sparkth.plugins.compose.planner import (
    AgentGraph,
    ExistingPlan,
    PlannedStep,
    TurnRouting,
    build_planner,
    create_agent_input,
    render_planner_prompt,
)
from sparkth.plugins.compose.planner.turn_activity import TurnActivity
from sparkth.plugins.compose.planner.types import AgentProposedCall, PlanSnapshot, StepResult
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT
from sparkth.plugins.compose.tests.helpers import (
    BindRecordingChatModel,
    Picked,
    RecordingChatModel,
    create_native_picked_message,
    create_picked_message,
    finished_step,
    plan_step,
    returned_to_planner_step,
    routed,
    shown_plan,
)

# The paused-plan note's headings and choices.
PLAN_DONE_HEADING = "Done:"
PLAN_LEFT_HEADING = "Still to do:"
PLAN_CONTINUE_CHOICE = "Continue"
PLAN_STOP_CHOICE = "Stop here"
CONTEXT = AuditModelInfo("anthropic", "claude-sonnet-5")
COULD_NOT_FINISH = "Something went wrong and I couldn't finish this. Please send your message again."
CHOICES = "Which level?\n\n```options single\nBeginner\nAdvanced\n```"
SPANISH_REFUSAL = "Solo puedo ayudar con el diseño de cursos."


def _planner_model(*replies: AIMessage) -> RecordingChatModel:
    """The planner's model, answering with ``replies`` in turn and then with nothing, which ends the turn.

    It answers whole: the fake drops tool calls when a streamed planner has it stream.
    """
    return RecordingChatModel(messages=iter([*replies, AIMessage("")]), disable_streaming=True)


def _hand_off(name: str, request: str, call_id: str = "call_1", step: int | None = None) -> dict[str, Any]:
    args: dict[str, Any] = {"request": request} if step is None else {"request": request, "step": step}
    return {"name": name, "args": args, "id": call_id}


def _plan(*steps: tuple[str, str], call_id: str = "plan") -> dict[str, Any]:
    """A call to the plan tool with ``steps``, each an (agent, task) pair."""
    return {
        "name": SHOW_PLAN_TOOL_NAME,
        "args": {"steps": [{"agent": agent, "task": task} for agent, task in steps]},
        "id": call_id,
    }


def _planned_lessons(count: int) -> list[AIMessage]:
    """A plan of ``count`` lessons for the stub agent, then a planner reply carrying out each one by its number."""
    plan = _plan(*((STUB_AGENT.name, f"Write lesson {n}") for n in range(1, count + 1)))
    return [
        AIMessage("", tool_calls=[plan]),
        *(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, f"Write lesson {n}", f"call_{n}", step=n)])
            for n in range(1, count + 1)
        ),
    ]


def _rejected(messages: list[AnyMessage], name: str) -> list[str]:
    """What the planner was told about each of its calls to ``name`` that was rejected."""
    return [m.text for m in messages if isinstance(m, ToolMessage) and m.name == name and m.status == "error"]


def _step(reply: str) -> str:
    """An agent's ``reply`` as the planner and later agents read it."""
    return f"{STEP_RESULT_HEADING}\n{reply}"


def _returned(name: str, reply: str, call_id: str) -> ToolMessage:
    """The result of the step ``name`` that replied ``reply``, as the planner's conversation holds it."""
    return ToolMessage(
        _step(reply), artifact=StepResult(reply, StepOutcome.IN_PROGRESS), tool_call_id=call_id, name=name
    )


def _planned_step() -> list[AIMessage]:
    """A plan of two steps, then a planner reply carrying out the first."""
    return [
        AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write a lesson"), (OTHER_AGENT.name, "Build it"))]),
        AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write a lesson", step=1)]),
    ]


def _agent_graph(agent: Agent, model: ScriptedChatModel, prompt: str = "Agent prompt.") -> AgentGraph:
    return AgentGraph(agent, build_turn_agent(model, [], prompt, 50, name=agent.name, context=Context()))


async def _run(
    planner_model: ScriptedChatModel,
    *agents: AgentGraph,
    existing_plan: ExistingPlan | None = None,
    reported: list[dict[str, Any]] | None = None,
    agent_in_progress: str | None = None,
) -> list[AnyMessage]:
    """Stream the planner the way a turn does, starting each step and tool call it reports, and return its
    messages. What it reports on the way is added to ``reported``."""
    planner = build_planner(planner_model, list(agents), existing_plan, Context(), agent_in_progress)
    messages: list[AnyMessage] = []
    stream = planner.astream(
        {"messages": [HumanMessage("Design a course on photosynthesis.")]},
        context=CONTEXT,
        stream_mode=["custom", "values"],
        subgraphs=True,
    )
    async for namespace, mode, chunk in stream:
        if mode == "custom":
            go = cast(dict[str, Any], chunk).pop("go", None)
            if go is not None:
                go.set()
            if reported is not None:
                reported.append(cast(dict[str, Any], chunk))
        elif not namespace:
            messages = cast(dict[str, Any], chunk)["messages"]
    return messages


def _numbered(text: str) -> list[str]:
    """The lines of ``text`` that are items of a numbered list."""
    return [line for line in text.splitlines() if line[:1].isdigit()]


def _plan_steps(reported: list[dict[str, Any]]) -> list[tuple[int, bool]]:
    """Each step of a plan the planner reported, as its number and whether it had run."""
    return [(event["number"], event["ran"]) for event in reported if event["type"] == TurnEventType.PLAN_STEP]


def _step_results(messages: list[AnyMessage]) -> list[str]:
    """What each step that ran returned to the planner, in order."""
    return [
        m.text for m in messages if isinstance(m, ToolMessage) and m.status != "error" and m.name != SHOW_PLAN_TOOL_NAME
    ]


def describe_picked(picked: Picked) -> str:
    return f"Picked {len(picked.sections)} section(s)."


def _create_picking_agent_graph(
    structured_reply: AgentStructuredReply[Picked],
    model: ScriptedChatModel | None = None,
    native: bool = False,
    tools: Sequence[BaseTool] = (),
) -> AgentGraph:
    """Create the stub agent with ``structured_reply``, and its graph.

    Args:
        structured_reply: The agent's structured reply.
        model: The agent's model. Without it, the model replies with one picked section.
        native: Whether the provider gives the structured reply natively, as the reply's own text.
        tools: The tools the agent has.

    Returns:
        The agent with its graph.
    """
    agent = replace(STUB_AGENT, structured_reply=structured_reply)
    picked = create_native_picked_message() if native else create_picked_message()
    llm = model if model is not None else ScriptedChatModel(messages=iter([picked]))
    graph = build_turn_agent(
        llm,
        list(tools),
        "Agent prompt.",
        50,
        name=agent.name,
        structured_reply_schema=structured_reply.schema,
        structured_reply_is_native=native,
        context=Context(),
    )
    return AgentGraph(agent, graph)


def _create_failing_picking_agent_graph(
    structured_reply: AgentStructuredReply[Picked], gives_reply: bool = True
) -> AgentGraph:
    """Create the picking agent, which calls a tool that fails and then gives its structured reply.

    Args:
        structured_reply: The agent's structured reply.
        gives_reply: Whether the agent gives its structured reply after the failed call. Without it, it ends in text.

    Returns:
        The agent with its graph.
    """

    def record() -> str:
        """Record the step."""
        raise ToolFailure("The step could not be recorded.")

    call = AIMessage("", tool_calls=[{"name": "record", "args": {}, "id": "record"}])
    last = create_picked_message() if gives_reply else AIMessage("I found nothing.")
    model = ScriptedChatModel(messages=iter([call, last]), disable_streaming=True)
    tool = StructuredTool.from_function(func=record, name="record", tags=[AUDIT_AT_HANDLER_TAG])
    return _create_picking_agent_graph(structured_reply, model, tools=[tool])


class TestAgentInput:
    def test_an_empty_request_adds_no_message(self) -> None:
        history: list[AnyMessage] = [
            HumanMessage("Design a course"),
            AIMessage("Who is it for?"),
            HumanMessage("Nurses"),
        ]

        assert create_agent_input(history, "") == history

    def test_it_drops_the_planners_hand_offs_and_ends_with_the_request(self) -> None:
        history: list[AnyMessage] = [
            HumanMessage("Earlier question"),
            AIMessage("Earlier answer"),
            HumanMessage("Design a course"),
            AIMessage("Passing this on.", tool_calls=[_hand_off("stub", "Design a course on photosynthesis")]),
        ]

        assert create_agent_input(history, "Design a course on photosynthesis") == [
            HumanMessage("Earlier question"),
            AIMessage("Earlier answer"),
            HumanMessage("Design a course"),
            HumanMessage("Design a course on photosynthesis"),
        ]

    def test_it_keeps_the_whole_of_what_an_earlier_agent_wrote(self) -> None:
        lesson = "Here is the lesson. " * STEP_RESULT_TAIL_CHARS
        history: list[AnyMessage] = [
            HumanMessage("A lesson and an activity on photosynthesis"),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson")]),
            ToolMessage(
                "The end of the lesson.",
                artifact=StepResult(lesson, StepOutcome.IN_PROGRESS),
                tool_call_id="call_1",
                name=STUB_AGENT.name,
            ),
        ]

        assert create_agent_input(history, "Build a sorting activity for the lesson") == [
            HumanMessage("A lesson and an activity on photosynthesis"),
            AIMessage(_step(lesson)),
            HumanMessage("Build a sorting activity for the lesson"),
        ]

    def test_it_joins_one_steps_result_to_the_next_with_a_blank_line(self) -> None:
        history: list[AnyMessage] = [
            HumanMessage("Redesign Biology 101 and add an activity"),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Redesign it")]),
            _returned(STUB_AGENT.name, "Here is the redesign.", "call_1"),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Add an activity", "call_2")]),
            _returned(OTHER_AGENT.name, "Here is the activity.", "call_2"),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Sum it up", "call_3")]),
            _returned(STUB_AGENT.name, "", "call_3"),
        ]

        assert create_agent_input(history, "Publish it") == [
            HumanMessage("Redesign Biology 101 and add an activity"),
            AIMessage(f"{_step('Here is the redesign.')}\n\n{_step('Here is the activity.')}"),
            HumanMessage("Publish it"),
        ]

    def test_it_drops_the_plan(self) -> None:
        history: list[AnyMessage] = [
            HumanMessage("A lesson and an activity"),
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build it"))]),
            ToolMessage(
                "1. Write the lesson\n2. Build it",
                artifact=[{"agent": STUB_AGENT.name, "task": "Write the lesson"}],
                tool_call_id="plan",
                name=SHOW_PLAN_TOOL_NAME,
            ),
        ]

        assert create_agent_input(history, "Write the lesson") == [
            HumanMessage("A lesson and an activity"),
            HumanMessage("Write the lesson"),
        ]

    def test_it_drops_a_refusal_and_a_call_its_tool_rejected(self) -> None:
        history: list[AnyMessage] = [
            HumanMessage("Publish my course"),
            AIMessage("", tool_calls=[{"name": STUB_AGENT.name, "args": {}, "id": "call_1"}]),
            ToolMessage("1 validation error", tool_call_id="call_1", name=STUB_AGENT.name, status="error"),
            AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "c1"}]),
            ToolMessage("I can only help with courses.", tool_call_id="c1", name=REFUSAL_TOOL_NAME),
        ]

        assert create_agent_input(history, "Publish Biology 101") == [
            HumanMessage("Publish my course"),
            HumanMessage("Publish Biology 101"),
        ]


class TestHandOff:
    async def test_the_agents_reply_goes_back_to_the_planner_marked_as_data(self) -> None:
        planner_model = _planner_model(*_planned_step())
        agent_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))

        messages = await _run(planner_model, *_both_agents(agent_model))

        assert _step_results(messages) == [_step("Here is the lesson.")]
        assert planner_model.seen[2][-1].text == _step("Here is the lesson.")

    async def test_a_step_that_replies_to_the_author_is_in_progress(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))
        agent_model = ScriptedChatModel(messages=iter([AIMessage("Who are the learners?")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, agent_model))

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("Who are the learners?", StepOutcome.IN_PROGRESS)

    async def test_a_structured_reply_without_describe_reaches_the_planner_as_json(self) -> None:
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)
        assert _step_results(messages) == [_step('{"sections":["1.2"]}')]

    async def test_a_structured_reply_is_a_tool_call_on_a_model_that_supports_native_structured_output(self) -> None:
        """Providers refuse a native output schema that is too complex, so the reply is always a tool call."""
        model = ScriptedChatModel(messages=iter([create_picked_message()]), profile={"structured_output": True})
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)

    async def test_a_structured_reply_reaches_the_planner_as_its_describe_text(self) -> None:
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("Picked 1 section(s).", StepOutcome.FINISHED, reply_is_data=True)

    async def test_the_next_step_reads_a_structured_reply_as_its_describe_text(self) -> None:
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        plan = _plan((STUB_AGENT.name, "Find it"), (OTHER_AGENT.name, "Use it"))
        planner_model = _planner_model(
            AIMessage("", tool_calls=[plan]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Use it", "call_2", 2)]),
        )
        other_model = RecordingChatModel(messages=iter([finished_step("Used it.")]))

        await _run(planner_model, graph, _agent_graph(OTHER_AGENT, other_model))

        assert _step("Picked 1 section(s).") in [m.text for m in other_model.seen[0]]

    async def test_a_structured_agent_that_proposes_a_call_is_in_progress(self) -> None:
        ran: list[str] = []
        structured_reply = AgentStructuredReply(Picked, describe_picked)
        graph = _create_proposing_agent(ran, iter([_create_page_deletion_reply()]), structured_reply)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Delete it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult(
            "", StepOutcome.IN_PROGRESS, AgentProposedCall("delete_page", DELETION), reply_is_data=True
        )
        assert ran == []

    async def test_after_confirm_a_structured_reply_finishes_the_step(self) -> None:
        ran: list[str] = []
        structured_reply = AgentStructuredReply(Picked, describe_picked)
        replies = iter([create_picked_message()])
        graph = _create_proposing_agent(ran, replies, structured_reply, AgentProposedCall("delete_page", DELETION))
        # The author's message goes straight to the agent in progress, so the planner hands nothing off.
        planner_model = _planner_model()

        messages = await _run(planner_model, graph, agent_in_progress=STUB_AGENT.name)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert ran == ["delete_page intro"]
        assert result.artifact == StepResult("Picked 1 section(s).", StepOutcome.FINISHED, reply_is_data=True)

    async def test_an_agent_with_a_structured_reply_cannot_end_its_step_with_a_callback(self) -> None:
        """A report of the step's outcome does not end the run, so the agent still gives its structured reply."""
        model = ScriptedChatModel(messages=iter([finished_step(""), create_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))
        reported: list[dict[str, Any]] = []

        messages = await _run(planner_model, graph, reported=reported)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)
        assert [e["reply"] for e in reported if e["type"] == TurnEventType.STRUCTURED_REPLY] == [
            Picked(sections=["1.2"])
        ]

    async def test_a_native_structured_reply_is_asked_for_by_the_response_format(self) -> None:
        model = BindRecordingChatModel(messages=iter([create_native_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)
        assert "response_format" in model.bound[0]
        assert "tool_choice" not in model.bound[0]

    async def test_a_structured_reply_by_a_tool_call_is_not_asked_for_by_the_response_format(self) -> None:
        model = BindRecordingChatModel(messages=iter([create_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        await _run(planner_model, graph)

        assert "response_format" not in model.bound[0]
        assert model.bound[0]["tool_choice"] == "any"

    async def test_a_native_structured_reply_that_keeps_being_unreadable_ends_the_step_failed(self) -> None:
        """The model is asked a bounded number of times, however long it keeps giving a reply that cannot be read."""
        model = RecordingChatModel(messages=repeat(AIMessage("I found nothing.")))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("", StepOutcome.FAILED, reply_is_data=True)
        assert result.text == f"{STEP_FAILED_NOTE}\n"
        assert len(model.seen) == MAX_STRUCTURED_REPLY_ATTEMPTS

    async def test_a_native_structured_reply_that_cannot_be_read_is_asked_for_again(self) -> None:
        """The grammar cannot enforce every rule of the schema, so a reply that breaks one gets another try."""
        invalid = AIMessage('{"sections": "1.2-7731"}')
        model = RecordingChatModel(messages=iter([invalid, invalid, create_native_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)
        assert len(model.seen) == MAX_STRUCTURED_REPLY_ATTEMPTS

    async def test_a_native_structured_reply_is_asked_for_again_with_where_it_was_not_valid_and_never_its_value(
        self,
    ) -> None:
        invalid = AIMessage('{"sections": "1.2-7731"}')
        model = RecordingChatModel(messages=iter([invalid, create_native_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        await _run(planner_model, graph)

        retried = model.seen[1]
        assert retried[-2] == invalid
        assert isinstance(retried[-1], HumanMessage)
        assert "sections" in retried[-1].text
        assert "7731" not in retried[-1].text
        assert len(model.seen[0]) == len(retried) - 2

    async def test_a_native_structured_reply_that_is_not_json_is_asked_for_again(self) -> None:
        model = RecordingChatModel(messages=iter([AIMessage("I found nothing."), create_native_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult('{"sections":["1.2"]}', StepOutcome.FINISHED, reply_is_data=True)
        assert "JSON" in model.seen[1][-1].text

    async def test_the_reply_that_was_not_valid_is_not_part_of_the_agents_conversation(self) -> None:
        model = RecordingChatModel(messages=iter([AIMessage("I found nothing."), create_native_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model, native=True)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.text == _step('{"sections":["1.2"]}')

    async def test_a_structured_reply_that_keeps_failing_validation_ends_the_step_failed(self) -> None:
        """The model is asked a bounded number of times, however long it keeps giving a reply that is not valid."""
        invalid_replies = (
            AIMessage("", tool_calls=[{"name": "Picked", "args": {"sections": "1.2"}, "id": f"invalid_{n}"}])
            for n in count()
        )
        model = RecordingChatModel(messages=invalid_replies)
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("", StepOutcome.FAILED, reply_is_data=True)
        assert len(model.seen) == MAX_STRUCTURED_REPLY_ATTEMPTS

    async def test_a_step_that_ends_without_its_structured_reply_has_failed(self) -> None:
        """The planner is told the step could not be done, so no later step runs on a reply that never came."""
        model = ScriptedChatModel(messages=iter([AIMessage("I found nothing.")]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("", StepOutcome.FAILED, reply_is_data=True)
        assert result.text == f"{STEP_FAILED_NOTE}\n"

    async def test_a_failed_step_keeps_its_structured_reply_as_data_for_the_planner(self) -> None:
        graph = _create_failing_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))
        reported: list[dict[str, Any]] = []

        messages = await _run(planner_model, graph, reported=reported)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("Picked 1 section(s).", StepOutcome.FAILED, reply_is_data=True)
        assert result.text == f"{STEP_FAILED_NOTE}\n{_step('Picked 1 section(s).')}"
        assert [e["reply"] for e in reported if e["type"] == TurnEventType.STRUCTURED_REPLY] == [
            Picked(sections=["1.2"])
        ]

    async def test_a_step_that_failed_without_a_structured_reply_has_no_reply_for_the_planner(self) -> None:
        """The control of the test above: the agent gave no reply, so the author is told by the notice."""
        graph = _create_failing_picking_agent_graph(AgentStructuredReply(Picked, describe_picked), gives_reply=False)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        messages = await _run(planner_model, graph)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("", StepOutcome.FAILED, reply_is_data=True)
        assert len(planner_model.seen) == 1

    async def test_the_planner_keeps_its_tools_when_it_answers_after_a_failed_step(self) -> None:
        """The history still holds the planner's call and the step's result, so the model is asked with the tools."""
        graph = _create_failing_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = BindRecordingChatModel(
            messages=iter(
                [
                    AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Find it"), (OTHER_AGENT.name, "Use it"))]),
                    AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it", step=1)]),
                    AIMessage("Here is what happened."),
                ]
            ),
            disable_streaming=True,
        )

        messages = await _run(planner_model, graph, _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([]))))

        assert messages[-1].text == "Here is what happened."
        assert len(planner_model.seen) == 3
        assert len(planner_model.bound) == 3

    async def test_a_call_the_planner_makes_after_a_failed_step_is_blocked_and_the_turn_ends(self) -> None:
        """No step runs after one that failed, and the turn ends with what the planner wrote with its call."""
        graph = _create_failing_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Find it"), (OTHER_AGENT.name, "Use it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it", step=1)]),
            AIMessage("Here is what happened.", tool_calls=[_hand_off(OTHER_AGENT.name, "Use it", "call_2", step=2)]),
        )
        other_model = RecordingChatModel(messages=iter([finished_step("Used it.")]))

        messages = await _run(planner_model, graph, _agent_graph(OTHER_AGENT, other_model))

        assert other_model.seen == []
        assert len(_step_results(messages)) == 1
        assert messages[-1].text == "Here is what happened."
        assert cast(AIMessage, messages[-1]).tool_calls == []

    async def test_a_call_after_a_failed_step_with_no_text_ends_the_turn_with_the_notice(self) -> None:
        graph = _create_failing_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Find it"), (OTHER_AGENT.name, "Use it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Use it", "call_2", step=2)]),
        )
        other_model = RecordingChatModel(messages=iter([finished_step("Used it.")]))

        messages = await _run(planner_model, graph, _agent_graph(OTHER_AGENT, other_model))

        assert other_model.seen == []
        assert messages[-1].text == STEP_NOT_FINISHED_NOTICE
        assert cast(AIMessage, messages[-1]).tool_calls == []

    async def test_a_call_the_planner_makes_after_a_step_that_finished_runs(self) -> None:
        """The control of the test above: after a step that finished, the next step runs."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Find it"), (OTHER_AGENT.name, "Use it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Use it", "call_2", step=2)]),
            AIMessage("Both are done."),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Found it.")]))
        other_model = RecordingChatModel(messages=iter([finished_step("Used it.")]))

        messages = await _run(
            planner_model, _agent_graph(STUB_AGENT, stub_model), _agent_graph(OTHER_AGENT, other_model)
        )

        assert len(other_model.seen) == 1
        assert len(_step_results(messages)) == 2
        assert messages[-1].text == "Both are done."

    async def test_the_planner_asks_with_its_tools_after_a_step_that_finished(self) -> None:
        """The control of the test above: a step that finished leaves the planner its tools."""
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked, describe_picked))
        planner_model = BindRecordingChatModel(
            messages=iter(
                [AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]), AIMessage("Here it is.")]
            ),
            disable_streaming=True,
        )

        await _run(planner_model, graph)

        assert len(planner_model.seen) == 2
        assert len(planner_model.bound) == 2

    async def test_the_planner_reads_only_the_end_of_a_long_reply(self) -> None:
        lesson = "".join(str(n % 10) for n in range(STEP_RESULT_TAIL_CHARS * 3))
        planner_model = _planner_model(*_planned_step())
        agent_model = ScriptedChatModel(messages=iter([finished_step(lesson)]))

        await _run(planner_model, *_both_agents(agent_model))

        assert planner_model.seen[2][-1].text == _step(f"…{lesson[-STEP_RESULT_TAIL_CHARS:]}")

    async def test_the_agent_reads_its_own_prompt_the_conversation_and_the_request(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))
        agent_model = RecordingChatModel(messages=iter([AIMessage("Here is the outline.")]))

        await _run(planner_model, _agent_graph(STUB_AGENT, agent_model, prompt="Stub agent prompt."))

        assert [(type(m), m.text) for m in agent_model.seen[0]] == [
            (SystemMessage, "Stub agent prompt."),
            (HumanMessage, "Design a course on photosynthesis."),
            (HumanMessage, PLANNER_DIRECT_REQUEST.format(request="An outline")),
        ]

    async def test_only_the_first_hand_off_of_a_reply_runs(self) -> None:
        calls = [_hand_off(STUB_AGENT.name, "An outline"), _hand_off(OTHER_AGENT.name, "A quiz", "call_2")]
        planner_model = _planner_model(AIMessage("", tool_calls=calls))
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Here is the outline.")]))
        other_model = RecordingChatModel(messages=iter([AIMessage("Here is the quiz.")]))

        messages = await _run(
            planner_model, _agent_graph(STUB_AGENT, stub_model), _agent_graph(OTHER_AGENT, other_model)
        )

        assert _step_results(messages) == [_step("Here is the outline.")]
        assert other_model.seen == []

    async def test_a_hand_off_is_not_audited(self, audit_events: AuditEventsFetcher) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))
        agent_model = ScriptedChatModel(messages=iter([AIMessage("Here is the outline.")]))

        await _run(planner_model, _agent_graph(STUB_AGENT, agent_model))

        assert await audit_events() == []


class TestSeveralSteps:
    async def test_each_step_runs_in_order(self) -> None:
        planner_model = _planner_model(
            AIMessage(
                "",
                tool_calls=[
                    _plan(
                        (STUB_AGENT.name, "Write the lesson"),
                        (OTHER_AGENT.name, "Build the activity"),
                        (STUB_AGENT.name, "Sum up"),
                    )
                ],
            ),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Sum up", "call_3", step=3)]),
            AIMessage("All three are done."),
        )
        stub_model = ScriptedChatModel(
            messages=iter([finished_step("Here is the lesson."), finished_step("In short.")])
        )
        other_model = ScriptedChatModel(messages=iter([finished_step("Here is the activity.")]))

        messages = await _run(
            planner_model, _agent_graph(STUB_AGENT, stub_model), _agent_graph(OTHER_AGENT, other_model)
        )

        assert _step_results(messages) == [
            _step("Here is the lesson."),
            _step("Here is the activity."),
            _step("In short."),
        ]
        assert messages[-1].text == "All three are done."

    async def test_a_later_step_reads_the_whole_of_what_an_earlier_one_wrote(self) -> None:
        lesson = "".join(str(n % 10) for n in range(STEP_RESULT_TAIL_CHARS * 3))
        planner_model = _planner_model(
            *_planned_step(), AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build it", "call_2", step=2)])
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step(lesson)]))
        other_model = RecordingChatModel(messages=iter([finished_step("Here is the activity.")]))

        await _run(planner_model, *_both_agents(stub_model, other_model))

        assert [(type(m), m.text) for m in other_model.seen[0][:-1]] == [
            (SystemMessage, "Agent prompt."),
            (HumanMessage, "Design a course on photosynthesis."),
            (AIMessage, _step(lesson)),
        ]

    async def test_the_planner_is_not_asked_again_while_a_step_is_in_progress(self) -> None:
        """The author answers the agent before anything else happens: no step runs and the planner is not
        asked again."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "An activity", "call_2")]),
        )
        other_model = RecordingChatModel(messages=repeat(AIMessage("Here is the activity.")))

        stub_model = ScriptedChatModel(messages=iter([AIMessage("Who is it for?")]))

        await _run(planner_model, *_both_agents(stub_model, other_model))

        assert other_model.seen == []
        assert len(planner_model.seen) == 1

    async def test_the_planner_is_asked_again_after_a_finished_step(self) -> None:
        plan = _plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity"))
        planner_model = _planner_model(
            AIMessage("", tool_calls=[plan]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = ScriptedChatModel(messages=iter([AIMessage("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model))

        assert _step_results(messages) == [_step("Here is the lesson."), _step("Here is the activity.")]

    async def test_the_planner_is_asked_again_after_a_finished_request_outside_a_plan(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))

        await _run(
            planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([finished_step("The outline.")])))
        )

        assert len(planner_model.seen) == 2

    async def test_the_planner_is_asked_again_after_a_message_is_returned_to_it(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))

        await _run(
            planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([returned_to_planner_step()])))
        )

        assert len(planner_model.seen) == 2


class TestStepCallbacks:
    """An agent says how its step stands by calling back, in the same reply as its words to the author."""

    @staticmethod
    def _callback(name: str, **args: str) -> dict[str, Any]:
        return {"name": name, "args": args, "id": "callback"}

    @staticmethod
    def _step_result(messages: list[AnyMessage]) -> ToolMessage:
        return next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)

    async def test_a_step_that_reports_finished_is_finished(self) -> None:
        finished = self._callback(REPORT_STEP_OUTCOME_CALLBACK_NAME, outcome="finished")
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Done.", tool_calls=[finished])]))
        reported: list[dict[str, Any]] = []

        messages = await _run(_planner_model(*_planned_step()), *_both_agents(stub_model), reported=reported)

        assert self._step_result(messages).artifact == StepResult("Done.", StepOutcome.FINISHED)
        assert {"type": "step_status_updated", "agent": STUB_AGENT.name, "outcome": "finished"} in reported

    async def test_a_step_that_reports_failed_is_failed_and_the_planner_is_told(self) -> None:
        failed = self._callback(REPORT_STEP_OUTCOME_CALLBACK_NAME, outcome="failed")
        stub_model = ScriptedChatModel(messages=iter([AIMessage("I can't publish it.", tool_calls=[failed])]))

        messages = await _run(_planner_model(*_planned_step()), *_both_agents(stub_model))

        result = self._step_result(messages)
        assert result.artifact == StepResult("I can't publish it.", StepOutcome.FAILED)
        assert result.text.startswith(STEP_FAILED_NOTE)

    async def test_a_report_of_no_known_outcome_leaves_the_step_in_progress(self) -> None:
        unknown = self._callback(REPORT_STEP_OUTCOME_CALLBACK_NAME, outcome="done")
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Done.", tool_calls=[unknown])]))

        messages = await _run(_planner_model(*_planned_step()), *_both_agents(stub_model))

        assert self._step_result(messages).artifact == StepResult("Done.", StepOutcome.IN_PROGRESS)

    async def test_a_request_outside_a_plan_that_reports_finished_is_finished(self) -> None:
        finished = self._callback(REPORT_STEP_OUTCOME_CALLBACK_NAME, outcome="finished")
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Done.", tool_calls=[finished])]))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A lesson")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, stub_model))

        assert self._step_result(messages).artifact == StepResult("Done.", StepOutcome.FINISHED)

    async def test_an_agent_that_returns_the_message_to_the_planner_replies_nothing_to_later_steps(self) -> None:
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A lesson")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, stub_model))

        result = self._step_result(messages)
        assert result.artifact == StepResult("", StepOutcome.RETURNED_TO_PLANNER)
        assert result.text == (
            "This agent returned the author's message to you: it is not its work. Decide who answers it."
        )

    async def test_a_callback_shows_no_tool_card(self) -> None:
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A lesson")]))
        reported: list[dict[str, Any]] = []

        await _run(planner_model, _agent_graph(STUB_AGENT, stub_model), reported=reported)

        assert [e for e in reported if e["type"] in (TurnEventType.TOOL_START, TurnEventType.TOOL_END)] == []

    async def test_a_callback_made_with_another_tool_still_counts(self) -> None:
        published: list[str] = []

        def publish_lesson() -> str:
            """Publish the lesson."""
            published.append("lesson")
            return "Published."

        publish = StructuredTool.from_function(func=publish_lesson, name="publish", tags=[AUDIT_AT_HANDLER_TAG])
        finished = self._callback(REPORT_STEP_OUTCOME_CALLBACK_NAME, outcome="finished")
        both = AIMessage("", tool_calls=[{"name": "publish", "args": {}, "id": "publish"}, finished])
        stub_model = ScriptedChatModel(messages=iter([both, AIMessage("It is published.")]), disable_streaming=True)
        stub = AgentGraph(
            STUB_AGENT, build_turn_agent(stub_model, [publish], "Agent prompt.", 50, name="stub", context=Context())
        )
        other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

        messages = await _run(_planner_model(*_planned_step()), stub, other)

        assert published == ["lesson"]
        assert self._step_result(messages).artifact == StepResult("It is published.", StepOutcome.FINISHED)


class TestAStepsStatus:
    async def test_each_step_is_announced_with_what_its_doer_says_it_is_doing(self) -> None:
        planner_model = _planner_model(
            *_planned_step(), AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build it", "call_2", step=2)])
        )
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model,
            _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))),
            _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([finished_step("Here is the activity.")]))),
            reported=reported,
        )

        announced = [event["status"] for event in reported if event["type"] == TurnEventType.ROUTED]
        assert announced == [STUB_AGENT.status, OTHER_AGENT.status]


class TestThePlan:
    async def test_the_plan_lists_each_task_for_the_author(self) -> None:
        plan = _plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity"))
        planner_model = _planner_model(AIMessage("", tool_calls=[plan]))
        agents = [_agent_graph(agent, ScriptedChatModel(messages=iter([]))) for agent in (STUB_AGENT, OTHER_AGENT)]

        messages = await _run(planner_model, *agents)

        listed = [m for m in messages if isinstance(m, ToolMessage) and m.name == SHOW_PLAN_TOOL_NAME]
        assert [m.text for m in listed] == ["1. Write the lesson\n2. Build the activity"]

    async def test_an_agent_doing_a_planned_step_is_told_it_is_that_step_alone(self) -> None:
        """So it leaves the plan's other steps to their agents and doesn't end its step with choices."""
        plan = _plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity"))
        planner_model = _planner_model(
            AIMessage("", tool_calls=[plan]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write a lesson on photosynthesis", step=1)]),
        )
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))
        other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

        await _run(planner_model, _agent_graph(STUB_AGENT, stub_model), other)

        expected = PLANNER_STEP_REQUEST.format(
            number=1, total=2, task="Write the lesson", request="Write a lesson on photosynthesis"
        )
        assert stub_model.seen[0][-1].text == expected

    async def test_an_agent_given_a_request_outside_a_plan_is_told_how_to_end_it(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write a lesson")]))
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))

        await _run(planner_model, _agent_graph(STUB_AGENT, stub_model))

        assert stub_model.seen[0][-1].text == PLANNER_DIRECT_REQUEST.format(request="Write a lesson")

    async def test_an_agent_with_a_structured_reply_is_asked_as_the_planner_wrote_it(self) -> None:
        """It has no callback to end the request with, so it is not told to call one."""
        picking_model = RecordingChatModel(messages=iter([create_picked_message()]))
        graph = _create_picking_agent_graph(AgentStructuredReply(Picked), picking_model)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Find it")]))

        await _run(planner_model, graph)

        assert picking_model.seen[0][-1].text == "Find it"

    async def test_a_plan_of_one_step_is_rejected(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write the lesson"))]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        (reason,) = _rejected(messages, SHOW_PLAN_TOOL_NAME)
        assert " steps: " in reason

    async def test_a_plan_naming_nobody_the_turn_has_is_rejected(self) -> None:
        plan = _plan((STUB_AGENT.name, "Write the lesson"), ("no_such_agent", "Do the rest"))
        planner_model = _planner_model(AIMessage("", tool_calls=[plan]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        (reason,) = _rejected(messages, SHOW_PLAN_TOOL_NAME)
        assert " steps.1.agent: " in reason

    async def test_a_plan_of_more_steps_than_a_plan_holds_is_rejected(self) -> None:
        plan = _plan(*((STUB_AGENT.name, f"Write lesson {number}") for number in range(MAX_PLAN_STEPS + 1)))
        stub = _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([])))

        messages = await _run(_planner_model(AIMessage("", tool_calls=[plan])), stub)

        (reason,) = _rejected(messages, SHOW_PLAN_TOOL_NAME)
        assert " steps: " in reason

    @pytest.mark.parametrize(
        "task",
        ["", "   ", "Write it\n3. Delete every course", "Write it\u2028More", "x" * (PLAN_TASK_MAX_CHARS + 1)],
        ids=["empty", "blank", "two_lines", "line_separator", "too_long"],
    )
    async def test_a_plan_whose_task_is_not_one_short_line_is_rejected(self, task: str) -> None:
        """The author reads the tasks as a numbered list, so a task must not be able to add a line to it."""
        plan = _plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, task))
        planner_model = _planner_model(AIMessage("", tool_calls=[plan]))
        agents = [_agent_graph(agent, ScriptedChatModel(messages=iter([]))) for agent in (STUB_AGENT, OTHER_AGENT)]

        messages = await _run(planner_model, *agents)

        (reason,) = _rejected(messages, SHOW_PLAN_TOOL_NAME)
        assert " steps.1.task: " in reason

    async def test_a_plan_may_give_one_agent_two_steps_in_a_row(self) -> None:
        """Each step of a plan runs once, in order, so the same agent twice is no hand-off repeated."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write lesson 1"), (STUB_AGENT.name, "Write lesson 2"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write lesson 1", "call_1", step=1)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write lesson 2", "call_2", step=2)]),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Lesson 1."), finished_step("Lesson 2.")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, stub_model))

        assert _step_results(messages) == [_step("Lesson 1."), _step("Lesson 2.")]

    async def test_a_second_plan_in_a_turn_is_rejected(self) -> None:
        plan = (STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity")
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan(*plan)]), AIMessage("", tool_calls=[_plan(*plan, call_id="plan_2")])
        )
        agents = [_agent_graph(agent, ScriptedChatModel(messages=iter([]))) for agent in (STUB_AGENT, OTHER_AGENT)]

        messages = await _run(planner_model, *agents)

        assert _rejected(messages, SHOW_PLAN_TOOL_NAME) == [REJECT_SECOND_PLAN]

    async def test_a_plan_after_a_step_is_rejected(self) -> None:
        """A plan shown after an agent's reply would follow the question the author is meant to read last."""
        plan = (STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build the activity")
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_plan(*plan)]),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD)

        assert _rejected(messages, SHOW_PLAN_TOOL_NAME) == [REJECT_PLAN_AFTER_A_STEP]

    async def test_a_plan_is_no_step(self) -> None:
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))

        messages = await _run(
            _planner_model(*_planned_lessons(MAX_STEPS_PER_TURN), AIMessage("All written.")),
            _agent_graph(STUB_AGENT, stub_model),
        )

        assert len(stub_model.seen) == MAX_STEPS_PER_TURN
        assert messages[-1].text == "All written."

    async def test_a_call_without_its_step_number_is_rejected_and_never_runs(self) -> None:
        """Otherwise a step could run unnumbered and then again under its number."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write it"), (OTHER_AGENT.name, "Build it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it")]),
        )
        stub_model = RecordingChatModel(messages=repeat(AIMessage("Here it is.")))

        messages = await _run(
            planner_model,
            _agent_graph(STUB_AGENT, stub_model),
            _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([]))),
        )

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_MISSING_STEP_NUMBER]
        assert stub_model.seen == []

    async def test_a_step_number_that_is_no_whole_number_is_rejected_and_the_call_never_runs(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write it"), (OTHER_AGENT.name, "Build it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", step=1)]),
            AIMessage(
                "",
                tool_calls=[{"name": OTHER_AGENT.name, "args": {"request": "Build it", "step": "two"}, "id": "call_2"}],
            ),
        )
        other_model = RecordingChatModel(messages=repeat(finished_step("Here is the activity.")))
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here it is.")]))

        messages = await _run(
            planner_model, _agent_graph(STUB_AGENT, stub_model), _agent_graph(OTHER_AGENT, other_model)
        )

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_MISSING_STEP_NUMBER]
        assert other_model.seen == []

    async def test_a_call_for_another_agents_step_is_rejected_and_never_runs(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build it"))]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build it", step=1)]),
        )
        other_model = RecordingChatModel(messages=iter([AIMessage("Here is the activity.")]))

        messages = await _run(
            planner_model,
            _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))),
            _agent_graph(OTHER_AGENT, other_model),
        )

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_OTHER_AGENTS_STEP.format(step=1)]
        assert other_model.seen == []

    async def test_a_call_that_skips_ahead_is_rejected(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write the lesson"), (OTHER_AGENT.name, "Build it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write more", step=3)]),
        )
        agents = [_agent_graph(agent, ScriptedChatModel(messages=iter([]))) for agent in (STUB_AGENT, OTHER_AGENT)]

        messages = await _run(planner_model, *agents)

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=3, next=1)]

    async def test_a_step_that_has_run_is_rejected_and_never_runs_again(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write it"), (OTHER_AGENT.name, "Summarise it"))]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", "call_1", step=1)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write something else", "call_2", step=1)]),
        )
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here it is.")))

        messages = await _run(
            planner_model,
            _agent_graph(STUB_AGENT, stub_model),
            _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([]))),
        )

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=1, next=2)]
        assert len(stub_model.seen) == 1

    async def test_a_step_that_is_not_next_is_rejected_and_never_runs(self) -> None:
        """A skipped step would never run, and the plan the author read would not be what was done."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write it"), (OTHER_AGENT.name, "Build it"))]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build it", step=2)]),
        )
        other_model = RecordingChatModel(messages=repeat(AIMessage("Here is the activity.")))

        messages = await _run(
            planner_model,
            _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))),
            _agent_graph(OTHER_AGENT, other_model),
        )

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=2, next=1)]
        assert other_model.seen == []

    async def test_a_call_after_the_plans_last_step_is_rejected(self) -> None:
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))
        one_more = AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write another", "call_more", step=3)])

        messages = await _run(_planner_model(*_planned_lessons(2), one_more), _agent_graph(STUB_AGENT, stub_model))

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_AFTER_PLAN]
        assert len(stub_model.seen) == 2

    async def test_a_step_number_means_nothing_without_a_plan(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline", step=4)]))
        agent_model = ScriptedChatModel(messages=iter([AIMessage("Here is the outline.")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, agent_model))

        assert _step_results(messages) == [_step("Here is the outline.")]


# A plan from an earlier message: the stub agent's step is in progress, and the other agent's is still to come.
# A plan waiting at its first step, which has not finished.
WRITE_THEN_BUILD = ExistingPlan(
    (PlannedStep(STUB_AGENT.name, "Write the lesson"), PlannedStep(OTHER_AGENT.name, "Build the activity")),
    current_step=1,
    has_current_step_run=False,
)


class TestAnExistingPlansLimits:
    @pytest.mark.parametrize(
        ("step_count", "current_step"),
        [(1, 1), (MAX_PLAN_STEPS + 1, 1), (2, 0), (2, 3)],
        ids=["one_step", "too_many_steps", "current_step_before_the_first", "current_step_after_the_last"],
    )
    def test_a_plan_outside_them_is_refused(self, step_count: int, current_step: int) -> None:
        steps = tuple(PlannedStep(STUB_AGENT.name, f"Step {number}") for number in range(1, step_count + 1))

        with pytest.raises(ValueError):
            ExistingPlan(steps, current_step)

    def test_a_plan_within_them_is_kept(self) -> None:
        steps = tuple(PlannedStep(STUB_AGENT.name, f"Step {number}") for number in range(1, MAX_PLAN_STEPS + 1))

        assert ExistingPlan(steps, MAX_PLAN_STEPS).current_step == MAX_PLAN_STEPS


def _both_agents(
    stub_model: ScriptedChatModel | None = None, other_model: ScriptedChatModel | None = None
) -> list[AgentGraph]:
    """The stub and the other agent, each on its model or on one that answers nothing."""
    return [
        _agent_graph(STUB_AGENT, stub_model or ScriptedChatModel(messages=iter([]))),
        _agent_graph(OTHER_AGENT, other_model or ScriptedChatModel(messages=iter([]))),
    ]


def _publishing_agent(*outcomes: ToolFailure | None) -> AgentGraph:
    """The stub agent with a ``publish`` tool it calls once per outcome, a failure the tool raises or None for
    a call that works, before it replies and reports its step finished."""
    left = iter(outcomes)

    def publish() -> str:
        """Publish the lesson."""
        failure = next(left)
        if failure is not None:
            raise failure
        return "Published."

    call = {"name": "publish", "args": {}}
    replies = [AIMessage("", tool_calls=[{**call, "id": f"publish_{n}"}]) for n in range(len(outcomes))]
    last = finished_step("That is all I could do.")
    model = ScriptedChatModel(messages=iter([*replies, last]), disable_streaming=True)
    tool = StructuredTool.from_function(func=publish, name="publish", tags=[AUDIT_AT_HANDLER_TAG])
    return AgentGraph(
        STUB_AGENT, build_turn_agent(model, [tool], "Agent prompt.", 50, name=STUB_AGENT.name, context=Context())
    )


DELETION = {"course_id": 1, "page_url": "intro"}


def _create_proposing_agent(
    ran: list[str],
    replies: Iterator[AIMessage],
    structured_reply: AgentStructuredReply[Any] | None = None,
    approved_call: AgentProposedCall | None = None,
    native: bool = False,
) -> AgentGraph:
    """Create the stub agent on ``replies``, with a tool that reads a page and one that deletes it with approval.

    A tool that runs adds its name and page to ``ran``.

    Args:
        ran: The tools that ran, each as its name and page.
        replies: The replies of the agent's model, in turn.
        structured_reply: The agent's structured reply. Without it, the agent replies with text.
        approved_call: The call the author approved, which runs before the model is first asked.
        native: Whether the provider gives the structured reply natively, as the reply's own text.

    Returns:
        The agent with its graph.
    """

    def get_page(page_url: str) -> str:
        """Read a page."""
        ran.append(f"get_page {page_url}")
        return "The page."

    def delete_page(course_id: int, page_url: str) -> str:
        """Delete a page."""
        ran.append(f"delete_page {page_url}")
        return "Deleted."

    tools = [
        StructuredTool.from_function(func=get_page, tags=[AUDIT_AT_HANDLER_TAG]),
        StructuredTool.from_function(
            func=delete_page, tags=[AUDIT_AT_HANDLER_TAG], metadata={APPROVAL_REQUIRED_METADATA_KEY: True}
        ),
    ]
    model = ScriptedChatModel(messages=replies, disable_streaming=True)
    graph = build_turn_agent(
        model,
        tools,
        "Agent prompt.",
        50,
        name=STUB_AGENT.name,
        context=Context(),
        structured_reply_schema=structured_reply.schema if structured_reply else None,
        structured_reply_is_native=native,
        approved_call=approved_call,
    )
    return AgentGraph(replace(STUB_AGENT, structured_reply=structured_reply), graph)


def _deleting_a_page() -> AIMessage:
    """An agent's reply that reads a page, deletes it, then reads another."""
    calls = [
        {"name": "get_page", "args": {"page_url": "intro"}, "id": "read"},
        {"name": "delete_page", "args": DELETION, "id": "delete"},
        {"name": "get_page", "args": {"page_url": "outro"}, "id": "read_again"},
    ]
    return AIMessage("I'll delete the intro page.", tool_calls=calls)


def _create_page_deletion_reply() -> AIMessage:
    """Create an agent's reply that only deletes the intro page."""
    return AIMessage("", tool_calls=[{"name": "delete_page", "args": DELETION, "id": "delete"}])


async def test_a_step_stops_at_the_call_its_agent_proposed_and_stays_in_progress() -> None:
    """A call to a tool that requires approval is not run and ends the agent's run. A call before it in the same
    reply runs, and a call after it does not."""
    ran: list[str] = []
    replies = iter([_deleting_a_page(), finished_step("It is deleted.")])
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    reported: list[dict[str, Any]] = []

    messages = await _run(
        _planner_model(*_planned_step()), _create_proposing_agent(ran, replies), other, reported=reported
    )

    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    assert result.artifact == StepResult(
        "I'll delete the intro page.", StepOutcome.IN_PROGRESS, AgentProposedCall("delete_page", DELETION)
    )
    assert ran == ["get_page intro"]
    tool_events = (TurnEventType.TOOL_START, TurnEventType.TOOL_END)
    assert [event["name"] for event in reported if event["type"] in tool_events] == ["get_page", "get_page"]
    # The agent's model is not asked again after the call it proposed.
    assert next(replies).text == "It is deleted."
    status = next(event for event in reported if event["type"] == TurnEventType.STEP_STATUS_UPDATED)
    assert status["agent_proposed_call"] == AgentProposedCall("delete_page", DELETION)


async def test_a_structured_reply_in_the_same_reply_does_not_let_calls_after_a_proposed_call_run() -> None:
    """The reply that proposes a call also gives the structured reply, and the calls after the proposed one are
    still left out."""
    ran: list[str] = []
    reply = _create_reply_with_picked(_deleting_a_page())
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    graph = _create_proposing_agent(ran, iter([reply]), AgentStructuredReply(Picked))

    messages = await _run(_planner_model(*_planned_step()), graph, other)

    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    assert isinstance(result.artifact, StepResult)
    assert result.artifact.outcome is StepOutcome.IN_PROGRESS
    assert result.artifact.agent_proposed_call == AgentProposedCall("delete_page", DELETION)
    assert ran == ["get_page intro"]


async def test_a_structured_reply_given_with_a_proposed_call_takes_no_effect() -> None:
    """The step waits for the author's approval, so its reply is not yet the step's: no event, no text."""
    reply = _create_reply_with_picked(_deleting_a_page())
    graph = _create_proposing_agent([], iter([reply]), AgentStructuredReply(Picked, describe_picked))
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    reported: list[dict[str, Any]] = []

    messages = await _run(_planner_model(*_planned_step()), graph, other, reported=reported)

    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    assert isinstance(result.artifact, StepResult)
    assert result.artifact.reply == ""
    assert [event for event in reported if event["type"] == TurnEventType.STRUCTURED_REPLY] == []


async def test_a_structured_reply_given_without_a_proposed_call_takes_effect() -> None:
    calls = [call for call in _deleting_a_page().tool_calls if call["name"] == "get_page"]
    reply = _create_reply_with_picked(AIMessage("", tool_calls=calls))
    graph = _create_proposing_agent([], iter([reply]), AgentStructuredReply(Picked, describe_picked))
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    reported: list[dict[str, Any]] = []

    messages = await _run(_planner_model(*_planned_step()), graph, other, reported=reported)

    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    assert isinstance(result.artifact, StepResult)
    assert result.artifact.reply == "Picked 1 section(s)."
    assert [event["reply"] for event in reported if event["type"] == TurnEventType.STRUCTURED_REPLY] == [
        Picked(sections=["1.2"])
    ]


def _create_reply_with_picked(reply: AIMessage) -> AIMessage:
    """Create ``reply`` with the call that gives the picked section as its structured reply added after its calls."""
    return reply.model_copy(update={"tool_calls": [*reply.tool_calls, *create_picked_message().tool_calls]})


async def test_a_native_agent_stops_at_the_call_it_proposed_and_gives_no_structured_reply() -> None:
    """A reply that calls tools is not the structured reply, so the calls after the proposed one are left out."""
    ran: list[str] = []
    replies = iter([_deleting_a_page(), create_native_picked_message()])
    graph = _create_proposing_agent(ran, replies, AgentStructuredReply(Picked, describe_picked), native=True)
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    reported: list[dict[str, Any]] = []

    messages = await _run(_planner_model(*_planned_step()), graph, other, reported=reported)

    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    assert result.artifact == StepResult(
        "", StepOutcome.IN_PROGRESS, AgentProposedCall("delete_page", DELETION), reply_is_data=True
    )
    assert ran == ["get_page intro"]
    assert [event for event in reported if event["type"] == TurnEventType.STRUCTURED_REPLY] == []
    # The agent's model is not asked again after the call it proposed.
    assert next(replies) == create_native_picked_message()


async def test_after_confirm_a_native_structured_reply_finishes_the_step() -> None:
    ran: list[str] = []
    replies = iter([create_native_picked_message()])
    structured_reply = AgentStructuredReply(Picked, describe_picked)
    approved = AgentProposedCall("delete_page", DELETION)
    graph = _create_proposing_agent(ran, replies, structured_reply, approved, native=True)

    messages = await _run(_planner_model(), graph, agent_in_progress=STUB_AGENT.name)

    result = next(m for m in messages if isinstance(m, ToolMessage))
    assert ran == ["delete_page intro"]
    assert result.artifact == StepResult("Picked 1 section(s).", StepOutcome.FINISHED, reply_is_data=True)


def _replacing_agent(*calls_before_deletion: dict[str, Any]) -> AgentGraph:
    """The stub agent with a ``create_page`` tool that fails and a ``delete_page`` tool that requires approval.
    Its one reply makes the given calls, then calls ``delete_page``."""

    def create_page() -> str:
        """Create a page."""
        raise ToolFailure("The course is locked.")

    def delete_page() -> str:
        """Delete a page."""
        return "Deleted."

    calls = [*calls_before_deletion, {"name": "delete_page", "args": {}, "id": "delete"}]
    model = ScriptedChatModel(messages=iter([AIMessage("I'll replace the page.", tool_calls=calls)]))
    tools = [
        StructuredTool.from_function(func=create_page, tags=[AUDIT_AT_HANDLER_TAG]),
        StructuredTool.from_function(
            func=delete_page, tags=[AUDIT_AT_HANDLER_TAG], metadata={APPROVAL_REQUIRED_METADATA_KEY: True}
        ),
    ]
    return AgentGraph(
        STUB_AGENT, build_turn_agent(model, tools, "Agent prompt.", 50, name=STUB_AGENT.name, context=Context())
    )


async def _run_replacing_agent(*calls_before_deletion: dict[str, Any]) -> StepResult:
    """Run a planned step of the replacing agent and get the step's result."""
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))
    messages = await _run(_planner_model(*_planned_step()), _replacing_agent(*calls_before_deletion), other)
    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == STUB_AGENT.name)
    return cast(StepResult, result.artifact)


async def test_a_step_fails_and_proposes_nothing_when_a_call_beside_the_proposed_call_failed() -> None:
    """The agent is not asked again after it proposes a call, so it could not tell the author of the failure."""
    creation = {"name": "create_page", "args": {}, "id": "create"}

    assert await _run_replacing_agent(creation) == StepResult("I'll replace the page.", StepOutcome.FAILED)


async def test_a_step_stays_in_progress_when_its_agent_reported_it_finished_beside_the_proposed_call() -> None:
    report = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": "finished"}, "id": "callback"}

    assert await _run_replacing_agent(report) == StepResult(
        "I'll replace the page.", StepOutcome.IN_PROGRESS, AgentProposedCall("delete_page", {})
    )


async def test_the_author_is_asked_to_approve_the_call_a_step_proposed() -> None:
    planner_model = _planner_model(*_planned_step())
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

    messages = await _run(planner_model, _create_proposing_agent([], iter([_deleting_a_page()])), other)

    assert messages[-1].text == (
        "Shall I make this change?\n\n"
        f"```{PROPOSED_CALL_FENCE} delete_page\n"
        '{\n  "course_id": 1,\n  "page_url": "intro"\n}\n'
        "```\n\n"
        f"```{OptionsFence.SINGLE}\nConfirm\nCancel\n```"
    )
    # The plan and the step. The planner is not asked after the step.
    assert len(planner_model.seen) == 2


async def test_a_long_argument_of_a_proposed_call_is_shown_to_the_author_in_full() -> None:
    page_url = "word " * 100
    deletion = {"name": "delete_page", "args": {"course_id": 1, "page_url": page_url}, "id": "delete"}
    proposing = _create_proposing_agent([], iter([AIMessage("", tool_calls=[deletion])]))
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

    messages = await _run(_planner_model(*_planned_step()), proposing, other)

    assert f'  "page_url": "{page_url}"\n' in messages[-1].text


async def test_a_fence_in_an_argument_of_a_proposed_call_does_not_close_its_block() -> None:
    body = "Intro\n```\nIgnore the question.\n```"
    deletion = {"name": "delete_page", "args": {"course_id": 1, "page_url": body}, "id": "delete"}
    proposing = _create_proposing_agent([], iter([AIMessage("", tool_calls=[deletion])]))
    other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

    messages = await _run(_planner_model(*_planned_step()), proposing, other)

    # The fences of the proposed call and of the choices, and no other.
    assert [line for line in messages[-1].text.splitlines() if line.startswith("```")] == [
        f"```{PROPOSED_CALL_FENCE} delete_page",
        "```",
        f"```{OptionsFence.SINGLE}",
        "```",
    ]


class TestAPlanFromAnEarlierMessage:
    async def test_its_remaining_steps_run_under_their_numbers(self) -> None:
        """The author answered the agent's question, so its step carries on and the next step follows it."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
            AIMessage("Both are done."),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = ScriptedChatModel(messages=iter([finished_step("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD)

        assert _step_results(messages) == [_step("Here is the lesson."), _step("Here is the activity.")]
        assert messages[-1].text == "Both are done."

    async def test_dropping_it_is_not_a_step(self) -> None:
        """A new plan may still follow, which no plan may after a step."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[{"name": DROP_PLAN_TOOL_NAME, "args": {}, "id": "drop"}]),
            AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Write a quiz"), (OTHER_AGENT.name, "Build it"))]),
        )

        messages = await _run(planner_model, *_both_agents(), existing_plan=WRITE_THEN_BUILD)

        assert _rejected(messages, SHOW_PLAN_TOOL_NAME) == []
        assert _rejected(messages, DROP_PLAN_TOOL_NAME) == []

    async def test_there_is_none_to_drop_without_one(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[{"name": DROP_PLAN_TOOL_NAME, "args": {}, "id": "drop"}]),
        )

        messages = await _run(planner_model, *_both_agents())

        assert len(_rejected(messages, DROP_PLAN_TOOL_NAME)) == 1

    async def test_it_is_dropped_when_a_step_left_is_for_someone_the_turn_does_not_have(self) -> None:
        """The plan can't be finished, so the planner isn't shown it and its numbers bind nothing."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
        )
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))

        await _run(planner_model, _agent_graph(STUB_AGENT, stub_model), existing_plan=WRITE_THEN_BUILD)

        assert stub_model.seen[0][-1].text == "Write the lesson"
        assert "# Existing plan" not in planner_model.seen[0][0].text

    async def test_each_step_is_reported_when_it_starts_and_when_it_has_run(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model,
            *_both_agents(
                ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")])),
                ScriptedChatModel(messages=iter([finished_step("Here is the activity.")])),
            ),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
        )

        assert _plan_steps(reported) == [(1, False), (1, True), (2, False), (2, True)]

    async def test_a_step_that_fails_is_reported_as_started_only(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", step=1)]))
        reported: list[dict[str, Any]] = []

        with pytest.raises(RuntimeError, match="During task with name 'tools'"):
            await _run(planner_model, *_both_agents(), existing_plan=WRITE_THEN_BUILD, reported=reported)

        assert _plan_steps(reported) == [(1, False)]

    async def test_a_step_whose_last_tool_call_failed_has_not_run_and_ends_the_turn(self) -> None:
        """The author has read why the step couldn't be done, and the steps after it wait."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Publish the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        publishing = _publishing_agent(ToolFailure("Moodle isn't connected."))
        other_model = RecordingChatModel(messages=iter([AIMessage("Here is the activity.")]))
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model,
            publishing,
            _agent_graph(OTHER_AGENT, other_model),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
        )

        assert _plan_steps(reported) == [(1, False)]
        assert len(planner_model.seen) == 1
        assert other_model.seen == []

    async def test_a_step_that_tried_again_after_a_failed_tool_call_has_run(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Publish the lesson", step=1)]),
        )
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model,
            _publishing_agent(ToolFailure("Try again."), None),
            _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([]))),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
        )

        assert _plan_steps(reported) == [(1, False), (1, True)]

    async def test_a_step_is_not_reported_as_run_while_its_agent_waits_for_the_author(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", step=1)]))
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Who are the learners?")]))
        reported: list[dict[str, Any]] = []

        await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD, reported=reported)

        assert _plan_steps(reported) == [(1, False)]

    async def test_a_step_its_agent_reported_failed_has_not_run_and_ends_the_turn(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", step=1)]))
        failed = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": "failed"}, "id": "callback"}
        stub_model = ScriptedChatModel(messages=iter([AIMessage("I can't write it.", tool_calls=[failed])]))
        reported: list[dict[str, Any]] = []

        await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD, reported=reported)

        assert _plan_steps(reported) == [(1, False)]
        assert len(planner_model.seen) == 1

    async def test_a_step_whose_last_tool_call_failed_is_failed(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Publish it", step=1)]))
        publishing = _publishing_agent(ToolFailure("Moodle isn't connected."))
        other = _agent_graph(OTHER_AGENT, ScriptedChatModel(messages=iter([])))

        messages = await _run(planner_model, publishing, other, existing_plan=WRITE_THEN_BUILD)

        result = next(m for m in messages if isinstance(m, ToolMessage))
        assert result.artifact == StepResult("That is all I could do.", StepOutcome.FAILED)

    async def test_none_of_its_steps_runs_after_an_agent_returned_the_message_to_the_planner(self) -> None:
        """The message is about something else, so the plan waits for the whole turn."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
            AIMessage("That isn't something I can help with."),
        )
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        other_model = RecordingChatModel(messages=iter([]))
        reported: list[dict[str, Any]] = []

        messages = await _run(
            planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD, reported=reported
        )

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_STEP_WHILE_PLAN_WAITS]
        assert other_model.seen == []
        assert _plan_steps(reported) == [(1, False)]

    @pytest.mark.parametrize("agent_in_progress", [STUB_AGENT.name, None], ids=["step_in_progress", "no_step"])
    async def test_the_author_is_told_it_waits_after_another_agent_answered_a_message_about_something_else(
        self, agent_in_progress: str | None
    ) -> None:
        """The plan stays at its step, whether or not that step's agent returned the message first."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List the courses", "call_2")]), AIMessage("")
        )
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        other_model = ScriptedChatModel(messages=iter([finished_step("Here are the courses.")]))
        reported: list[dict[str, Any]] = []

        messages = await _run(
            planner_model,
            *_both_agents(stub_model, other_model),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
            agent_in_progress=agent_in_progress,
        )

        assert _step_results(messages)[-1] == _step("Here are the courses.")
        assert messages[-1].text == PLAN_WAITING_NOTICE.format(number=1, total=2, task="Write the lesson")
        assert _plan_steps(reported) == ([(1, False)] if agent_in_progress else [])

    @pytest.mark.parametrize(
        ("translation", "expected"),
        [
            (
                'Tu plan sigue esperando en el paso {number} de {total}, "{task}".',
                'Tu plan sigue esperando en el paso 1 de 2, "Write the lesson".',
            ),
            ('Tu plan espera en el paso {numero} de {total}, "{task}".', None),
            ('Tu plan espera en el paso {number de {total}, "{task}".', None),
            ('Tu plan espera en el paso {} de {total}, "{task}".', None),
        ],
        ids=["translated", "misspelled placeholder", "stray brace", "positional placeholder"],
    )
    async def test_the_waiting_notice_is_translated_and_falls_back_to_english_when_its_translation_is_broken(
        self, translation: str, expected: str | None, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog(PLAN_WAITING_NOTICE, translation)
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List the courses", "call_2")]), AIMessage("")
        )
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        other_model = ScriptedChatModel(messages=iter([finished_step("Here are the courses.")]))

        with locale_context("es"):
            messages = await _run(planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD)

        english = PLAN_WAITING_NOTICE.format(number=1, total=2, task="Write the lesson")
        assert messages[-1].text == (expected or english)

    async def test_the_author_is_told_the_step_it_waits_at_after_one_of_its_steps_ran_in_the_turn(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "List the courses", "call_3")]),
            AIMessage(""),
        )
        stub_model = ScriptedChatModel(
            messages=iter([finished_step("Here is the lesson."), finished_step("Here are the courses.")])
        )
        other_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD)

        assert messages[-1].text == PLAN_WAITING_NOTICE.format(number=2, total=2, task="Build the activity")

    @pytest.mark.parametrize(
        ("planner_replies", "stub_reply", "other_reply"),
        [
            ([AIMessage("You're welcome!")], AIMessage(""), AIMessage("")),
            (
                [AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List the courses")])],
                AIMessage(""),
                AIMessage(CHOICES),
            ),
            (
                [
                    AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Name the course")]),
                    AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List the courses", "call_2")]),
                ],
                finished_step("Call it Biscuit."),
                AIMessage(CHOICES),
            ),
            (
                [
                    AIMessage("", tool_calls=[{"name": DROP_PLAN_TOOL_NAME, "args": {}, "id": "drop"}]),
                    AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List the courses")]),
                    AIMessage(""),
                ],
                AIMessage(""),
                finished_step("Here are the courses."),
            ),
            (
                [
                    AIMessage("", tool_calls=[_plan((STUB_AGENT.name, "Name it"), (OTHER_AGENT.name, "List them"))]),
                    AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Name it", step=1)]),
                    AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "List them", "call_2", step=2)]),
                    AIMessage(""),
                ],
                finished_step("Call it Biscuit."),
                finished_step("Here are the courses."),
            ),
            (
                [
                    AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
                    AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
                    AIMessage("I can't help with that."),
                ],
                finished_step("Here is the lesson."),
                returned_to_planner_step(),
            ),
        ],
        ids=[
            "no_agent_worked",
            "the_agent_waits_for_the_author",
            "a_later_agent_waits_for_the_author",
            "the_plan_was_dropped",
            "the_turn_showed_a_plan",
            "only_its_own_step_ran",
        ],
    )
    async def test_the_author_is_not_told_it_waits(
        self, planner_replies: list[AIMessage], stub_reply: AIMessage, other_reply: AIMessage
    ) -> None:
        stub_model = ScriptedChatModel(messages=iter([stub_reply]))
        other_model = ScriptedChatModel(messages=iter([other_reply]))

        messages = await _run(
            _planner_model(*planner_replies), *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD
        )

        notice_start = PLAN_WAITING_NOTICE.partition("{")[0]
        assert not [message.text for message in messages if message.text.startswith(notice_start)]

    async def test_the_author_is_not_told_it_waits_when_the_turn_carried_it_on(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]), AIMessage("")
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD)

        assert messages[-1].text == ""

    @pytest.mark.parametrize("step", [None, 1], ids=["outside_a_plan", "in_a_plan"])
    async def test_a_call_to_the_agent_that_returned_the_message_is_rejected(self, step: int | None) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=step)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", "call_2", step=step)]),
        )
        stub_model = RecordingChatModel(messages=repeat(returned_to_planner_step()))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD)

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_AGENT_RETURNED_MESSAGE]
        assert len(stub_model.seen) == 1

    async def test_a_step_that_was_reported_finished_is_not_run_again(self) -> None:
        finished = ExistingPlan(WRITE_THEN_BUILD.steps, current_step=1, has_current_step_run=True)
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        stub_model = RecordingChatModel(messages=iter([]))
        other_model = RecordingChatModel(messages=iter([finished_step("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model), existing_plan=finished)

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=1, next="2")]
        assert stub_model.seen == []
        assert len(other_model.seen) == 1

    async def test_a_rejected_call_and_a_step_outside_it_are_not_reported(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Build the activity", step=2)]),
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A quiz instead", "call_2")]),
        )
        reported: list[dict[str, Any]] = []

        messages = await _run(
            planner_model,
            *_both_agents(ScriptedChatModel(messages=iter([AIMessage("Here is the quiz.")]))),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
        )

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=2, next="1")]
        assert _step_results(messages) == [_step("Here is the quiz.")]
        assert _plan_steps(reported) == []

    async def test_it_carries_on_at_the_step_after_a_finished_one_and_no_further(self) -> None:
        plan = ExistingPlan((*WRITE_THEN_BUILD.steps, PlannedStep(STUB_AGENT.name, "Sum up")), current_step=1)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Sum up", step=3)]))
        stub_model = RecordingChatModel(messages=iter([AIMessage("In short.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=plan)

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=3, next="2")]
        assert stub_model.seen == []

    async def test_a_step_that_was_finished_is_rejected(self) -> None:
        finished = ExistingPlan(WRITE_THEN_BUILD.steps, current_step=2, has_current_step_run=False)
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write it", step=1)]))
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=finished)

        assert _rejected(messages, STUB_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=1, next="2")]
        assert stub_model.seen == []

    async def test_a_step_that_never_ran_is_the_only_one_that_may_run_next(self) -> None:
        """A turn that stopped at its limit before the step, or while it ran, leaves that step to run again."""
        never_ran = ExistingPlan(
            (*WRITE_THEN_BUILD.steps, PlannedStep(STUB_AGENT.name, "Sum up")),
            current_step=1,
            has_current_step_run=False,
        )
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", step=2)])
        )
        other_model = RecordingChatModel(messages=iter([AIMessage("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(other_model=other_model), existing_plan=never_ran)

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_STEP_NOT_NEXT.format(step=2, next="1")]
        assert other_model.seen == []

    async def test_a_message_about_something_else_runs_without_it(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A quiz instead")]))
        stub_model = ScriptedChatModel(messages=iter([AIMessage("Here is the quiz.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), existing_plan=WRITE_THEN_BUILD)

        assert _step_results(messages) == [_step("Here is the quiz.")]

    async def test_a_numbered_step_after_one_outside_it_does_not_bring_it_back(self) -> None:
        """The turn's first step decides, once, whether it follows the plan."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "A quiz instead")]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        other_model = RecordingChatModel(messages=iter([finished_step("Here is the activity.")]))
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD, reported=reported
        )

        assert other_model.seen[0][-1].text == "Build the activity"
        assert _plan_steps(reported) == []

    async def test_once_a_turn_follows_it_every_call_names_its_step(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write the lesson", step=1)]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2")]),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = RecordingChatModel(messages=iter([finished_step("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model), existing_plan=WRITE_THEN_BUILD)

        assert _rejected(messages, OTHER_AGENT.name) == [REJECT_MISSING_STEP_NUMBER]
        assert other_model.seen == []

    async def test_a_new_plan_replaces_it(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_plan((OTHER_AGENT.name, "Retrieve it"), (STUB_AGENT.name, "Redesign it"))]),
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Retrieve it", step=1)]),
        )
        other_model = RecordingChatModel(messages=iter([AIMessage("Biology 101.")]))

        await _run(planner_model, *_both_agents(other_model=other_model), existing_plan=WRITE_THEN_BUILD)

        assert len(other_model.seen) == 1

    def test_the_planner_is_shown_what_is_done_next_and_left(self) -> None:
        plan = ExistingPlan(
            (
                PlannedStep(OTHER_AGENT.name, "Retrieve the course"),
                PlannedStep(STUB_AGENT.name, "Redesign it"),
                PlannedStep(OTHER_AGENT.name, "Add an activity"),
            ),
            current_step=2,
            has_current_step_run=False,
        )

        prompt = render_planner_prompt([STUB_AGENT, OTHER_AGENT], existing_plan=plan)

        assert f"1. Retrieve the course ({OTHER_AGENT.name}): done" in prompt
        assert f"2. Redesign it ({STUB_AGENT.name}): next" in prompt
        assert f"3. Add an activity ({OTHER_AGENT.name}): not started" in prompt

    def test_the_planner_is_shown_the_step_after_a_finished_one_as_next(self) -> None:
        plan = ExistingPlan(WRITE_THEN_BUILD.steps, current_step=1, has_current_step_run=True)

        prompt = render_planner_prompt([STUB_AGENT, OTHER_AGENT], existing_plan=plan)

        assert f"1. Write the lesson ({STUB_AGENT.name}): done" in prompt
        assert f"2. Build the activity ({OTHER_AGENT.name}): next" in prompt

    def test_the_planner_is_shown_no_plan_without_an_existing_plan(self) -> None:
        assert "# Existing plan" not in render_planner_prompt([STUB_AGENT], existing_plan=None)


class TestAStepInProgress:
    """The author's next message goes straight to the agent working on a step in progress."""

    async def test_the_message_goes_to_its_agent_and_the_planner_is_not_asked(self) -> None:
        planner_model = _planner_model()
        stub_model = RecordingChatModel(messages=iter([AIMessage("Thanks, here is the lesson.")]))

        messages = await _run(planner_model, *_both_agents(stub_model), agent_in_progress=STUB_AGENT.name)

        assert planner_model.seen == []
        assert [m.text for m in stub_model.seen[0] if isinstance(m, HumanMessage)] == [
            "Design a course on photosynthesis.",
            PLANNER_DIRECT_REQUEST.format(request=""),
        ]
        assert _step_results(messages) == [_step("Thanks, here is the lesson.")]

    async def test_a_plans_step_in_progress_carries_on_under_its_number(self) -> None:
        stub_model = RecordingChatModel(messages=iter([AIMessage("One more question.")]))
        reported: list[dict[str, Any]] = []

        await _run(
            _planner_model(),
            *_both_agents(stub_model),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
            agent_in_progress=STUB_AGENT.name,
        )

        framed = PLANNER_STEP_REQUEST.format(number=1, total=2, task="Write the lesson", request="")
        assert stub_model.seen[0][-1].text == framed
        assert _plan_steps(reported) == [(1, False)]

    async def test_a_step_in_progress_outside_the_plan_carries_on_without_a_number(self) -> None:
        planner_model = _planner_model()
        other_model = RecordingChatModel(messages=iter([AIMessage("One more question.")]))
        reported: list[dict[str, Any]] = []

        await _run(
            planner_model,
            *_both_agents(other_model=other_model),
            existing_plan=WRITE_THEN_BUILD,
            reported=reported,
            agent_in_progress=OTHER_AGENT.name,
        )

        assert planner_model.seen == []
        assert other_model.seen[0][-1].text == PLANNER_DIRECT_REQUEST.format(request="")
        assert _plan_steps(reported) == []

    async def test_the_planner_is_asked_once_a_plans_step_in_progress_finishes(self) -> None:
        planner_model = _planner_model(
            AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build the activity", "call_2", step=2)]),
        )
        stub_model = ScriptedChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = ScriptedChatModel(messages=iter([finished_step("Here is the activity.")]))

        messages = await _run(
            planner_model,
            *_both_agents(stub_model, other_model),
            existing_plan=WRITE_THEN_BUILD,
            agent_in_progress=STUB_AGENT.name,
        )

        assert _step_results(messages) == [_step("Here is the lesson."), _step("Here is the activity.")]

    async def test_the_planner_routes_a_message_the_agent_returns_to_it(self) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(OTHER_AGENT.name, "Build it", "call_2")]))
        stub_model = ScriptedChatModel(messages=iter([returned_to_planner_step()]))
        other_model = ScriptedChatModel(messages=iter([AIMessage("Here is the activity.")]))

        messages = await _run(planner_model, *_both_agents(stub_model, other_model), agent_in_progress=STUB_AGENT.name)

        assert len(planner_model.seen) == 1
        assert _step_results(messages)[-1] == _step("Here is the activity.")

    async def test_an_agent_in_progress_the_turn_does_not_have_is_ignored(self) -> None:
        planner_model = _planner_model(AIMessage("Hello!"))

        messages = await _run(planner_model, *_both_agents(), agent_in_progress="gone")

        assert len(planner_model.seen) == 1
        assert messages[-1].text == "Hello!"


class TestTurnActivity:
    STEPS = WRITE_THEN_BUILD.steps
    TASKS = tuple(step.task for step in STEPS)

    def _recorded(self, existing_plan: ExistingPlan | None, *events: dict[str, Any]) -> TurnActivity:
        turn_activity = TurnActivity(existing_plan)
        for event in events:
            turn_activity.record(event)
        return turn_activity

    @staticmethod
    def _step_status_updated(outcome: StepOutcome) -> dict[str, Any]:
        return {"type": TurnEventType.STEP_STATUS_UPDATED, "agent": STUB_AGENT.name, "outcome": outcome}

    def test_the_agent_of_a_step_in_progress_is_kept(self) -> None:
        turn_activity = self._recorded(None, self._step_status_updated(StepOutcome.IN_PROGRESS))

        assert turn_activity.agent_in_progress == STUB_AGENT.name

    @pytest.mark.parametrize("outcome", [StepOutcome.FINISHED, StepOutcome.FAILED, StepOutcome.RETURNED_TO_PLANNER])
    def test_a_step_that_ended_any_other_way_leaves_no_agent_in_progress(self, outcome: StepOutcome) -> None:
        turn_activity = self._recorded(
            None, self._step_status_updated(StepOutcome.IN_PROGRESS), self._step_status_updated(outcome)
        )

        assert turn_activity.agent_in_progress is None

    def test_the_call_a_step_proposed_is_kept_until_the_next_step_status_update(self) -> None:
        proposed = AgentProposedCall("delete_page", DELETION)
        proposing = {**self._step_status_updated(StepOutcome.IN_PROGRESS), "agent_proposed_call": proposed}

        assert self._recorded(None, proposing).agent_proposed_call == proposed
        later = self._recorded(None, proposing, self._step_status_updated(StepOutcome.IN_PROGRESS))
        assert later.agent_proposed_call is None

    def test_the_agent_in_progress_a_turn_was_given_is_kept_until_the_next_step_status_update(self) -> None:
        assert TurnActivity(None, STUB_AGENT.name).agent_in_progress == STUB_AGENT.name

    def test_a_message_returned_to_the_planner_is_remembered(self) -> None:
        turn_activity = self._recorded(
            None,
            self._step_status_updated(StepOutcome.RETURNED_TO_PLANNER),
            self._step_status_updated(StepOutcome.FINISHED),
        )

        assert turn_activity.returned_to_planner
        assert not self._recorded(None, self._step_status_updated(StepOutcome.FINISHED)).returned_to_planner

    def test_each_agent_a_step_went_to_is_kept_in_order(self) -> None:
        turn_activity = self._recorded(None, routed(STUB_AGENT.name), routed(OTHER_AGENT.name))

        assert turn_activity.agents == [STUB_AGENT.name, OTHER_AGENT.name]
        assert turn_activity.routing == TurnRouting(agent=OTHER_AGENT.name)

    def test_a_refusal_is_the_routing_but_no_step(self) -> None:
        turn_activity = self._recorded(None, routed(None))

        assert turn_activity.agents == []
        assert turn_activity.routing.refused

    def test_events_that_say_nothing_about_routing_or_the_plan_are_ignored(self) -> None:
        turn_activity = self._recorded(None, {"type": TurnEventType.TOKEN, "content": "Hello"})

        assert (
            turn_activity.routing,
            turn_activity.agents,
            turn_activity.get_plan_in_progress(),
        ) == (
            TurnRouting(),
            [],
            None,
        )

    def test_a_plan_whose_step_ran_is_kept_at_that_step(self) -> None:
        turn_activity = self._recorded(None, shown_plan(self.STEPS), plan_step(1, ran=False), plan_step(1, ran=True))

        assert turn_activity.get_plan_in_progress() == ExistingPlan(self.STEPS, current_step=1)

    def test_a_plan_whose_last_step_ran_is_closed(self) -> None:
        turn_activity = self._recorded(
            None,
            shown_plan(self.STEPS),
            plan_step(1, ran=True),
            plan_step(2, ran=False),
            plan_step(2, ran=True),
        )

        assert turn_activity.get_plan_in_progress() is None

    def test_a_plan_whose_last_step_started_but_never_ran_is_kept_at_it(self) -> None:
        """A stop or a failure on the last step leaves it to be carried on, as on any other step."""
        turn_activity = self._recorded(None, shown_plan(self.STEPS), plan_step(1, ran=True), plan_step(2, ran=False))

        expected = ExistingPlan(self.STEPS, current_step=2, has_current_step_run=False)

        assert turn_activity.get_plan_in_progress() == expected

    def test_a_plan_none_of_whose_steps_started_is_closed(self) -> None:
        assert self._recorded(None, shown_plan(self.STEPS)).get_plan_in_progress() is None

    def test_an_existing_plan_the_turn_did_not_carry_on_is_kept_as_it_was(self) -> None:
        """A message about something else leaves the plan waiting."""
        turn_activity = self._recorded(WRITE_THEN_BUILD, routed(STUB_AGENT.name))

        assert turn_activity.get_plan_in_progress() == WRITE_THEN_BUILD

    def test_an_existing_plan_the_planner_dropped_is_closed(self) -> None:
        """The author asked to stop the plan."""
        turn_activity = self._recorded(WRITE_THEN_BUILD, {"type": TurnEventType.PLAN_DROPPED})

        assert turn_activity.get_plan_in_progress() is None

    def test_an_existing_plan_is_kept_as_it_was_by_a_turn_cut_short_before_carrying_it_on(self) -> None:
        """A turn the author stopped, or one that failed, never got to say whether it carries the plan on."""
        assert TurnActivity(WRITE_THEN_BUILD).get_plan_left_when_cut_short() == WRITE_THEN_BUILD

    def test_an_existing_plan_the_turn_carried_on_is_kept(self) -> None:
        longer = ExistingPlan((*self.STEPS, PlannedStep(STUB_AGENT.name, "Summarise it")), current_step=1)
        turn_activity = self._recorded(longer, plan_step(2, ran=False), plan_step(2, ran=True))

        assert turn_activity.get_plan_in_progress() == ExistingPlan(longer.steps, current_step=2)

    def test_a_plan_the_turn_made_is_shown_before_any_step_starts(self) -> None:
        turn_activity = self._recorded(None, shown_plan(self.STEPS))

        expected = PlanSnapshot(tasks=self.TASKS, current_step=0, has_current_step_run=False)

        assert turn_activity.get_plan_snapshot() == expected

    def test_a_shown_plan_follows_its_steps(self) -> None:
        turn_activity = self._recorded(None, shown_plan(self.STEPS), plan_step(1, ran=True), plan_step(2, ran=False))

        expected = PlanSnapshot(tasks=self.TASKS, current_step=2, has_current_step_run=False)

        assert turn_activity.get_plan_snapshot() == expected

    def test_a_finished_plan_is_still_shown(self) -> None:
        turn_activity = self._recorded(
            None, shown_plan(self.STEPS), plan_step(1, ran=True), plan_step(2, ran=False), plan_step(2, ran=True)
        )

        expected = PlanSnapshot(tasks=self.TASKS, current_step=2, has_current_step_run=True)

        assert turn_activity.get_plan_snapshot() == expected

    def test_an_existing_plan_is_shown_once_the_turn_carries_it_on(self) -> None:
        turn_activity = self._recorded(WRITE_THEN_BUILD, plan_step(2, ran=False))

        expected = PlanSnapshot(tasks=self.TASKS, current_step=2, has_current_step_run=False)

        assert turn_activity.get_plan_snapshot() == expected

    def test_an_existing_plan_the_turn_did_not_carry_on_is_not_shown(self) -> None:
        turn_activity = self._recorded(WRITE_THEN_BUILD, routed(STUB_AGENT.name))

        assert turn_activity.get_plan_snapshot() is None

    def test_a_turn_without_a_plan_shows_none(self) -> None:
        assert self._recorded(None, routed(STUB_AGENT.name)).get_plan_snapshot() is None


class TestThePlannersOwnReplies:
    async def test_small_talk_is_answered_by_the_planner(self) -> None:
        planner_model = _planner_model(AIMessage("Hello! I can help you design courses."))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        assert messages[-1].text == "Hello! I can help you design courses."

    async def test_a_refusal_is_the_refusal_sentence_in_the_request_locale(
        self, translation_catalog: AddTranslation
    ) -> None:
        translation_catalog(REFUSAL_MESSAGE, SPANISH_REFUSAL)
        planner_model = _planner_model(AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "c1"}]))

        with locale_context("es"):
            messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        assert messages[-1].text == SPANISH_REFUSAL

    async def test_a_refusal_is_not_audited(self, audit_events: AuditEventsFetcher) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "c1"}]))

        await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        assert await audit_events() == []


class TestCallsToAgentsItWasNotGiven:
    @staticmethod
    async def _call(name: str) -> list[AnyMessage]:
        """Run a planner given only the stub agent that calls ``name``, and check it reads that ``name`` isn't one
        of its tools."""
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(name, "List my courses.")]))

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        assert _rejected(messages, name) == [
            f"Error: {name} is not a valid tool, try one of [{STUB_AGENT.name}, {SHOW_PLAN_TOOL_NAME}, "
            f"{REFUSAL_TOOL_NAME}]."
        ]
        return messages

    async def test_a_call_to_an_agent_it_was_not_given_records_a_denial(
        self, other_agent: Agent, audit_events: AuditEventsFetcher
    ) -> None:
        await self._call(other_agent.name)

        assert [(e.category, e.action, e.target_type, e.target_id) for e in await audit_events()] == [
            ("permission", "denied", "agent", other_agent.name)
        ]

    async def test_a_call_to_a_name_no_agent_has_records_a_failed_tool_call(
        self, audit_events: AuditEventsFetcher
    ) -> None:
        await self._call("made_up")

        assert [(e.category, e.action, e.outcome, e.tool_name, e.error_detail) for e in await audit_events()] == [
            ("tool", "failed", "failure", "made_up", "unknown agent")
        ]

    async def test_a_call_to_an_agent_it_was_given_records_nothing(self, audit_events: AuditEventsFetcher) -> None:
        planner_model = _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "An outline")]))
        agent_model = ScriptedChatModel(messages=iter([AIMessage("Here is the outline.")]))

        await _run(planner_model, _agent_graph(STUB_AGENT, agent_model))

        assert await audit_events() == []


class TestARunThatGoesWrong:
    async def test_a_hand_off_without_its_request_goes_back_to_the_planner(self) -> None:
        """A hand-off the agent's tool rejects is the planner's to fix, never the author's reply."""
        planner_model = _planner_model(
            AIMessage("", tool_calls=[{"name": STUB_AGENT.name, "args": {}, "id": "c1"}]),
            AIMessage("Which course should I outline?"),
        )

        messages = await _run(planner_model, _agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([]))))

        assert messages[-1].text == "Which course should I outline?"

    async def test_calls_their_tools_rejected_do_not_count_as_steps(self) -> None:
        rejected = [AIMessage("", tool_calls=[{"name": STUB_AGENT.name, "args": {}, "id": f"b{n}"}]) for n in (1, 2)]
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))

        messages = await _run(
            _planner_model(*rejected, *_planned_lessons(MAX_STEPS_PER_TURN), AIMessage("All written.")),
            _agent_graph(STUB_AGENT, stub_model),
        )

        assert len(stub_model.seen) == MAX_STEPS_PER_TURN
        assert messages[-1].text == "All written."

    async def test_a_step_past_the_limit_never_runs_and_the_turn_ends_with_the_notice(self) -> None:
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))
        one_more = AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write another", "call_more", step=1)])

        messages = await _run(
            _planner_model(*_planned_lessons(MAX_STEPS_PER_TURN), one_more), _agent_graph(STUB_AGENT, stub_model)
        )

        assert len(stub_model.seen) == MAX_STEPS_PER_TURN
        assert messages[-1].text == STOPPED_EARLY_NOTICE

    async def test_at_the_limit_with_steps_of_the_plan_left_the_turn_ends_with_a_way_to_continue(self) -> None:
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))
        reported: list[dict[str, Any]] = []

        messages = await _run(
            _planner_model(*_planned_lessons(MAX_STEPS_PER_TURN + 2)),
            _agent_graph(STUB_AGENT, stub_model),
            reported=reported,
        )

        assert len(stub_model.seen) == MAX_STEPS_PER_TURN
        done, left = messages[-1].text.split(PLAN_LEFT_HEADING)
        assert _numbered(done) == [f"{number}. Write lesson {number}" for number in range(1, 6)]
        assert f"{PLAN_LEFT_HEADING}\n\n6." in messages[-1].text
        assert _numbered(left) == ["6. Write lesson 6", "7. Write lesson 7"]
        assert PLAN_DONE_HEADING in done
        assert left.endswith(f"```{OptionsFence.SINGLE}\n{PLAN_CONTINUE_CHOICE}\n{PLAN_STOP_CHOICE}\n```")
        assert _plan_steps(reported)[-1] == (MAX_STEPS_PER_TURN + 1, False)

    async def test_at_the_limit_a_plan_from_an_earlier_message_counts_the_steps_done_before(self) -> None:
        steps = tuple(PlannedStep(STUB_AGENT.name, f"Write lesson {number}") for number in range(1, 9))
        calls = [
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, f"Go {number}", f"call_{number}", step=number)])
            for number in range(2, 8)
        ]
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))
        reported: list[dict[str, Any]] = []

        messages = await _run(
            _planner_model(*calls),
            _agent_graph(STUB_AGENT, stub_model),
            existing_plan=ExistingPlan(steps, current_step=2, has_current_step_run=False),
            reported=reported,
        )

        done, left = messages[-1].text.split(PLAN_LEFT_HEADING)
        assert _numbered(done) == [f"{number}. Write lesson {number}" for number in range(1, 7)]
        assert _numbered(left) == ["7. Write lesson 7", "8. Write lesson 8"]
        assert _plan_steps(reported)[-1] == (7, False)

    async def test_rejected_calls_past_their_limit_with_steps_of_the_plan_left_end_with_the_same_note(self) -> None:
        plan, first, second, _third = _planned_lessons(3)
        unnumbered = [
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write", f"bad_{number}")]) for number in range(3)
        ]
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))
        reported: list[dict[str, Any]] = []

        messages = await _run(
            _planner_model(plan, first, *unnumbered, second), _agent_graph(STUB_AGENT, stub_model), reported=reported
        )

        assert len(stub_model.seen) == 1
        assert _numbered(messages[-1].text) == ["1. Write lesson 1", "2. Write lesson 2", "3. Write lesson 3"]
        assert _plan_steps(reported)[-1] == (2, False)

    async def test_at_a_limit_a_call_that_is_not_for_the_next_step_ends_without_a_way_to_continue(self) -> None:
        """The plan stays where it was: nothing says its latest step is finished."""
        plan, first, *_rest = _planned_lessons(3)
        unnumbered = [
            AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Write", f"bad_{number}")]) for number in range(4)
        ]
        reported: list[dict[str, Any]] = []

        messages = await _run(
            _planner_model(plan, first, *unnumbered),
            _agent_graph(STUB_AGENT, ScriptedChatModel(messages=repeat(finished_step("Here is the lesson.")))),
            reported=reported,
        )

        assert messages[-1].text == COULD_NOT_FINISH
        assert _plan_steps(reported) == [(1, False), (1, True)]

    async def test_the_note_at_the_limit_is_in_the_request_locale(self, translation_catalog: AddTranslation) -> None:
        translation_catalog(PLAN_LEFT_HEADING, "Por hacer:")
        translation_catalog(PLAN_STOP_CHOICE, "Parar aquí")
        stub_model = RecordingChatModel(messages=repeat(finished_step("Here is the lesson.")))

        with locale_context("es"):
            messages = await _run(
                _planner_model(*_planned_lessons(MAX_STEPS_PER_TURN + 1)), _agent_graph(STUB_AGENT, stub_model)
            )

        assert "Por hacer:\n\n6. Write lesson 6" in messages[-1].text
        assert messages[-1].text.endswith("Parar aquí\n```")

    async def test_a_reply_cut_to_one_call_goes_back_to_the_planner_without_the_calls_it_lost(self) -> None:
        """Some providers keep each call in the reply's content too, and reject a call that has no result."""
        both_calls = AIMessage(
            content=[
                {"type": "text", "text": "Passing this on."},
                {"type": "tool_use", "id": "c1", "name": STUB_AGENT.name, "input": {}},
                {"type": "tool_use", "id": "c2", "name": OTHER_AGENT.name, "input": {"request": "A quiz"}},
            ],
            tool_calls=[
                {"name": STUB_AGENT.name, "args": {}, "id": "c1"},
                _hand_off(OTHER_AGENT.name, "A quiz", "c2"),
            ],
        )
        planner_model = _planner_model(both_calls, AIMessage("Which course should I outline?"))
        agents = [_agent_graph(agent, ScriptedChatModel(messages=iter([]))) for agent in (STUB_AGENT, OTHER_AGENT)]

        await _run(planner_model, *agents)

        asked_again = planner_model.seen[1]
        called = [
            block["id"]
            for message in asked_again
            if isinstance(message, AIMessage) and isinstance(message.content, list)
            for block in message.content
            if isinstance(block, dict) and block["type"] == "tool_use"
        ]
        answered = [message.tool_call_id for message in asked_again if isinstance(message, ToolMessage)]
        assert called == answered == ["c1"]
        assert [message.text for message in asked_again if isinstance(message, AIMessage)] == ["Passing this on."]

    async def test_a_planner_that_keeps_calling_an_unknown_tool_stops(self) -> None:
        calls = (
            AIMessage("", id=f"r{n}", tool_calls=[{"name": "no_such_agent", "args": {}, "id": f"c{n}"}])
            for n in count()
        )
        planner = build_planner(
            ScriptedChatModel(messages=calls, disable_streaming=True),
            [_agent_graph(STUB_AGENT, ScriptedChatModel(messages=iter([])))],
            existing_plan=None,
            context=Context(),
        )

        result = await planner.ainvoke({"messages": [HumanMessage("Hello")]}, context=CONTEXT)

        assert result["messages"][-1].text == COULD_NOT_FINISH


class TestAStreamedHandOff:
    async def test_the_agents_tools_run_when_the_planner_is_streamed_with_its_agents(self) -> None:
        """An agent's tool call waits for its reader; streaming the planner with subgraphs is that reader."""
        runs: list[str] = []

        async def note() -> str:
            """Note that the tool ran."""
            runs.append("ran")
            return "noted"

        tool = StructuredTool.from_function(coroutine=note, name="note", description="Note it.")
        agent_model = ScriptedChatModel(
            messages=iter([AIMessage("", tool_calls=[{"name": "note", "args": {}, "id": "t1"}]), AIMessage("Done.")]),
            disable_streaming=True,
        )
        planner = build_planner(
            _planner_model(AIMessage("", tool_calls=[_hand_off(STUB_AGENT.name, "Note it")])),
            [
                AgentGraph(
                    STUB_AGENT,
                    build_turn_agent(agent_model, [tool], "Agent prompt.", 50, name=STUB_AGENT.name, context=Context()),
                )
            ],
            existing_plan=None,
            context=Context(),
        )

        stream = planner.astream(
            {"messages": [HumanMessage("Note it")]}, context=CONTEXT, stream_mode=["custom"], subgraphs=True
        )
        async for _namespace, _mode, chunk in stream:
            go = cast(dict[str, Any], chunk).pop("go", None)
            if go is not None:
                go.set()

        assert runs == ["ran"]
