"""Middleware that trims a planner reply or ends the turn early: one call per reply, a limit on steps,
a limit on rejected calls, and no step while one is in progress or after one that failed. A step that
proposed a call ends the turn on a question to the author. A turn about something else ends by
telling the author that the existing plan waits. Also the middleware that sends the author's message
straight to the agent working on a step in progress."""

import json
from collections.abc import Sequence
from typing import Any, cast

from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    after_agent,
    after_model,
    before_agent,
    before_model,
)
from langchain_core.messages import AIMessage, AnyMessage, RemoveMessage, ToolMessage
from langgraph.runtime import Runtime

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.i18n import gettext
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import (
    MAX_REJECTED_PLANNER_CALLS,
    MAX_STEPS_PER_TURN,
    PLAN_WAITING_NOTICE,
    PROPOSED_CALL_FENCE,
    STEP_NOT_FINISHED_NOTICE,
    STOPPED_EARLY_NOTICE,
)
from sparkth.plugins.compose.enums import StepOutcome, TurnEventType
from sparkth.plugins.compose.lib.constants import DROP_PLAN_TOOL_NAME
from sparkth.plugins.compose.lib.enums import OptionsFence
from sparkth.plugins.compose.planner.middleware.messages import get_step_number, get_step_results, with_calls
from sparkth.plugins.compose.planner.middleware.plan import get_outcome_or_none, get_plan, get_rejection_reason
from sparkth.plugins.compose.planner.types import AgentProposedCall, ExistingPlan, PlannedStep, StepResult
from sparkth.plugins.compose.translation import get_filled_translation

logger = get_logger(__name__)


@after_model(name="first_hand_off_only")
def first_hand_off_only(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
    """Keep only the first tool call of a planner reply, so one step runs at a time."""
    reply = state["messages"][-1]
    if not (isinstance(reply, AIMessage) and len(reply.tool_calls) > 1):
        return None
    logger.warning("Planner asked for %d tool calls in one reply; only the first runs", len(reply.tool_calls))
    return {"messages": [with_calls(reply, reply.tool_calls[:1])]}


def _create_paused_plan_message(steps: Sequence[PlannedStep], done: int) -> str:
    """Create the message that lists a plan's tasks done and left, and offers to continue or stop.

    Args:
        steps: The plan's steps, in order.
        done: How many of the steps, from the first, are done.

    Returns:
        The message, ending with the block of choices.
    """
    tasks = [f"{number}. {step.task}" for number, step in enumerate(steps, start=1)]
    choices = [f"```{OptionsFence.SINGLE}", gettext("Continue"), gettext("Stop here"), "```"]
    return "\n\n".join(
        [
            gettext("I've paused here so you can check the work so far."),
            gettext("Done:"),
            "\n".join(tasks[:done]),
            gettext("Still to do:"),
            "\n".join(tasks[done:]),
            "\n".join([gettext("Shall I continue with the rest?"), *choices]),
        ]
    )


def _get_turn_ending_response(
    messages: list[AnyMessage],
    reply: AIMessage,
    existing_plan: ExistingPlan | None,
    runtime: Runtime[AuditModelInfo],
    notice: str,
) -> dict[str, Any]:
    """What a limit hook returns to end the turn in place of the call ``reply`` asks for.

    When that call is for the next step of the plan the turn follows, after at least one step ran,
    the turn ends with what is done, what is left and the offer to continue, and the plan is
    reported as waiting at that step: not run, which is where the next message continues from.
    Otherwise the turn ends with ``notice``.
    """
    call = reply.tool_calls[0]
    number = get_step_number(call)
    plan = get_plan(messages, existing_plan, number)
    if plan is not None and number is not None and get_step_results(messages):
        if get_rejection_reason(call["name"], number, plan) is None:
            runtime.stream_writer({"type": TurnEventType.PLAN_STEP, "number": number, "ran": False})
            return {
                "jump_to": "end",
                "messages": [AIMessage(content=_create_paused_plan_message(plan.steps, number - 1))],
            }
    return {"jump_to": "end", "messages": [AIMessage(content=notice)]}


def enforce_step_limit(existing_plan: ExistingPlan | None) -> AgentMiddleware[Any, Any, Any]:
    """Middleware that ends the turn when the planner asks for another call after the turn's max
    number of steps has run. ``existing_plan`` is a plan from an earlier message that isn't finished."""

    @after_model(can_jump_to=["end"], name="enforce_step_limit")
    def enforce_step_limit(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
        messages = state["messages"]
        reply = messages[-1]
        if not (isinstance(reply, AIMessage) and reply.tool_calls):
            return None
        steps_run = len(get_step_results(messages))
        if steps_run < MAX_STEPS_PER_TURN:
            return None
        logger.warning(
            "Planner asked for another call after %d steps (limit %d); the turn ends there",
            steps_run,
            MAX_STEPS_PER_TURN,
        )
        return _get_turn_ending_response(messages, reply, existing_plan, runtime, gettext(STOPPED_EARLY_NOTICE))

    return enforce_step_limit


def enforce_rejected_call_limit(existing_plan: ExistingPlan | None) -> AgentMiddleware[Any, Any, Any]:
    """Middleware that ends the turn when the planner asks for another call after more of its calls
    were rejected than a turn allows. ``existing_plan`` is a plan from an earlier message that isn't
    finished.

    A call is rejected when it names no tool the planner has, its arguments don't fit the tool, or
    it doesn't fit the plan. Nothing ran, so it is not a step, and a planner that fixes its call
    still gets to finish the turn.
    """

    @after_model(can_jump_to=["end"], name="enforce_rejected_call_limit")
    def enforce_rejected_call_limit(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
        messages = state["messages"]
        reply = messages[-1]
        if not (isinstance(reply, AIMessage) and reply.tool_calls):
            return None
        rejected = sum(1 for message in messages if isinstance(message, ToolMessage) and message.status == "error")
        if rejected <= MAX_REJECTED_PLANNER_CALLS:
            return None
        logger.warning(
            "Planner asked for another call after %d rejected calls (limit %d); the turn ends there",
            rejected,
            MAX_REJECTED_PLANNER_CALLS,
        )
        could_not_finish = gettext("Something went wrong and I couldn't finish this. Please send your message again.")
        return _get_turn_ending_response(messages, reply, existing_plan, runtime, could_not_finish)

    return enforce_rejected_call_limit


def _create_question_for_approval(call: AgentProposedCall) -> str:
    """Create the question that asks for approval of a proposed call.

    Args:
        call: the proposed call

    Returns:
        The question, a fenced block tagged as a proposed call, and the choices to confirm or cancel. The
        block is tagged with the call's tool and holds the call's arguments in full, as JSON
    """
    # JSON keeps an argument from closing the block. It writes a line break inside a value as an escape, so
    # no line of the block can start with a fence. The indent only makes the block easier to read.
    arguments = json.dumps(call.args, indent=2, ensure_ascii=False)
    proposed_call = f"```{PROPOSED_CALL_FENCE} {call.name}\n{arguments}\n```"
    choices = [f"```{OptionsFence.SINGLE}", gettext("Confirm"), gettext("Cancel"), "```"]
    return "\n\n".join([gettext("Shall I make this change?"), proposed_call, "\n".join(choices)])


@before_model(can_jump_to=["end"], name="ask_for_approval")
def ask_for_approval(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
    """End the turn on a question when the latest step proposed a call.

    Args:
        state: the planner's conversation so far
        runtime: the planner's run

    Returns:
        The question and a jump to the end of the turn, or None when the latest step proposed no call
    """
    just_ran = get_step_results(state["messages"][-1:])
    if not just_ran or not isinstance(just_ran[0].artifact, StepResult):
        return None
    call = just_ran[0].artifact.agent_proposed_call
    if call is None:
        return None
    logger.info("The step of '%s' proposed a call to '%s'; the author is asked to approve", just_ran[0].name, call.name)
    return {"jump_to": "end", "messages": [AIMessage(content=_create_question_for_approval(call))]}


@before_model(can_jump_to=["end"], name="wait_for_author_while_step_in_progress")
def wait_for_author_while_step_in_progress(
    state: AgentState[Any], runtime: Runtime[AuditModelInfo]
) -> dict[str, Any] | None:
    """Leave the latest step with its agent while it is in progress: the planner is not asked again.

    A step is in progress when its agent has not reported it finished or failed, nor returned the message
    to the planner. The agent is waiting for the author, for example for the answer to a question it asked,
    so the turn stops at the agent's reply and the author's next message continues the step.

    Args:
        state: the planner's conversation so far
        runtime: the planner's run

    Returns:
        A jump to the end of the turn while the latest step is in progress, or None to ask the planner
    """
    # The result of a step that has just run, when the last message is one.
    just_ran = get_step_results(state["messages"][-1:])
    if not just_ran:
        return None
    if get_outcome_or_none(just_ran[0]) is StepOutcome.IN_PROGRESS:
        logger.info("The step of '%s' is in progress; its agent waits for the author", just_ran[0].name)
        return {"jump_to": "end"}
    return None


def route_to_agent_in_progress(agent: str, existing_plan: ExistingPlan | None) -> AgentMiddleware[Any, Any, Any]:
    """Create middleware that routes the author's message to ``agent`` before the planner is asked.

    The routing goes through the same checks as one the planner makes. The planner is asked only after
    the step ends.

    Args:
        agent: The agent working on a step in progress.
        existing_plan: The existing plan, or None.

    Returns:
        The middleware.
    """
    # The request is empty because the conversation already ends with the author's message.
    args: dict[str, Any] = {"request": ""}
    # An agent in progress outside the plan continues without a step number, and the plan waits.
    if (
        existing_plan is not None
        and not existing_plan.has_current_step_run
        and existing_plan.steps[existing_plan.current_step - 1].agent == agent
    ):
        args["step"] = existing_plan.current_step

    @before_agent(can_jump_to=["tools"], name="route_to_agent_in_progress")
    def route_to_agent_in_progress(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any]:
        logger.info("The step of '%s' is in progress; the author's message goes straight to it", agent)
        hand_off = {"name": agent, "args": args, "id": "step_in_progress"}
        return {"messages": [AIMessage("", tool_calls=[hand_off])], "jump_to": "tools"}

    return route_to_agent_in_progress


@before_model(can_jump_to=["end"], name="end_turn_after_failed_step")
def end_turn_after_failed_step(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
    """End the turn as it stands when the latest step failed.

    - A failed step whose agent wrote to the author ends the turn at that reply.
    - A failed step whose agent wrote nothing to the author ends the turn with a notice.
    - A failed step whose reply is data for the planner leaves the planner to answer the author from it.

    Args:
        state: the planner's conversation so far
        runtime: the planner's run

    Returns:
        A jump to the end of the turn after a failed step, or None to ask the planner
    """
    just_ran = get_step_results(state["messages"][-1:])
    if not just_ran or get_outcome_or_none(just_ran[0]) is not StepOutcome.FAILED:
        return None
    result = just_ran[0].artifact
    if result.reply_is_data and result.reply:
        logger.info("The step of '%s' could not be done; the planner answers from what it left", just_ran[0].name)
        return None
    logger.info("The step of '%s' could not be done; the turn ends there", just_ran[0].name)
    if result.reply:
        return {"jump_to": "end"}
    return {"jump_to": "end", "messages": [AIMessage(content=gettext(STEP_NOT_FINISHED_NOTICE))]}


@after_model(can_jump_to=["end"], name="end_turn_on_call_after_failed_step")
def end_turn_on_call_after_failed_step(
    state: AgentState[Any], runtime: Runtime[AuditModelInfo]
) -> dict[str, Any] | None:
    """Block the call the planner makes after a step that failed, and end the turn on its text.

    - A reply with no call is left as it is.
    - A reply with a call is replaced by its text, so no step runs, and the turn ends on that text.
    - A reply with a call and no text ends the turn with a notice.

    Args:
        state: The planner's conversation so far, ending with the planner's reply.
        runtime: The planner's run.

    Returns:
        The removal of the reply, a new message with its text, and a jump to the end of the turn, or None when there
        is nothing to block.
    """
    *earlier, reply = state["messages"]
    if not (isinstance(reply, AIMessage) and reply.tool_calls):
        return None
    just_ran = get_step_results(earlier[-1:])
    if not just_ran or get_outcome_or_none(just_ran[0]) is not StepOutcome.FAILED:
        return None
    logger.warning("Planner asked for a call after the step of '%s' failed; the turn ends there", just_ran[0].name)
    text = with_calls(reply, []).text.strip() or gettext(STEP_NOT_FINISHED_NOTICE)
    # A new message replaces the reply: the stream drops a message whose id it has already seen, and the text of
    # a reply that called a tool is held back.
    return {"jump_to": "end", "messages": [RemoveMessage(id=cast(str, reply.id)), AIMessage(content=text)]}


def _get_waiting_step_number_or_none(messages: list[AnyMessage], existing_plan: ExistingPlan) -> int | None:
    """Get the number of the step ``existing_plan`` waits at, for a turn that ends by notifying the author.

    - The author is notified only when an agent worked outside the plan and the last agent isn't waiting for them.
    - A turn that still follows a plan when it ends, or that dropped ``existing_plan``, notifies nobody.

    Args:
        messages: The planner's conversation at the end of the turn.
        existing_plan: The existing plan.

    Returns:
        The step's number, or None when the author isn't notified.
    """
    dropped = any(
        isinstance(message, ToolMessage) and message.name == DROP_PLAN_TOOL_NAME and message.status != "error"
        for message in messages
    )
    results = get_step_results(messages)
    if dropped or not results or get_plan(messages, existing_plan, None) is not None:
        return None

    # A turn continued the plan when its first step named a step. Each of its calls that names a step
    # is then a step of the plan, and any other call is work outside the plan.
    calls = {call["id"]: call for message in messages if isinstance(message, AIMessage) for call in message.tool_calls}
    numbers = [get_step_number(calls[result.tool_call_id]) for result in results]
    outcomes = [get_outcome_or_none(result) for result in results]
    in_plan = [numbers[0] is not None and number is not None for number in numbers]
    worked_outside = any(
        outcome in (StepOutcome.FINISHED, StepOutcome.FAILED) and not of_plan
        for outcome, of_plan in zip(outcomes, in_plan, strict=True)
    )
    if not worked_outside or outcomes[-1] is StepOutcome.IN_PROGRESS:
        return None

    # The plan waits
    # - at its current step, when that step has not run
    # - at the next step, when the current step has run
    # and one step further for each of its steps that finished in this turn.
    waiting_at = existing_plan.current_step + 1 if existing_plan.has_current_step_run else existing_plan.current_step
    finished = [outcome is StepOutcome.FINISHED and of_plan for outcome, of_plan in zip(outcomes, in_plan, strict=True)]
    return waiting_at + sum(finished)


def notify_author_of_waiting_plan(existing_plan: ExistingPlan) -> AgentMiddleware[Any, Any, Any]:
    """Create middleware that ends a turn about something else by notifying the author ``existing_plan`` waits.

    - The author is notified only when an agent worked outside the plan and the last agent isn't waiting for them.
    - A turn that still follows a plan when it ends, or that dropped ``existing_plan``, adds nothing.

    Args:
        existing_plan: The existing plan.

    Returns:
        The middleware.
    """

    @after_agent(name="notify_author_of_waiting_plan")
    def notify_author_of_waiting_plan(
        state: AgentState[Any], runtime: Runtime[AuditModelInfo]
    ) -> dict[str, Any] | None:
        number = _get_waiting_step_number_or_none(state["messages"], existing_plan)
        if number is None:
            return None
        logger.info("The existing plan waits at step %d; the author is notified", number)
        notice = get_filled_translation(
            PLAN_WAITING_NOTICE,
            {"number": number, "total": len(existing_plan.steps), "task": existing_plan.steps[number - 1].task},
        )
        return {"messages": [AIMessage(content=notice)]}

    return notify_author_of_waiting_plan
