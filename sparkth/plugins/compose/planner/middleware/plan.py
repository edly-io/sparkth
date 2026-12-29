"""Holding the planner to the plan the author was shown."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest, wrap_tool_call
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langgraph.types import Command

from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import (
    PLANNER_STEP_REQUEST,
    REJECT_AGENT_RETURNED_MESSAGE,
    REJECT_MISSING_STEP_NUMBER,
    REJECT_OTHER_AGENTS_STEP,
    REJECT_PLAN_AFTER_A_STEP,
    REJECT_SECOND_PLAN,
    REJECT_STEP_AFTER_PLAN,
    REJECT_STEP_NOT_NEXT,
    REJECT_STEP_WHILE_PLAN_WAITS,
)
from sparkth.plugins.compose.enums import StepOutcome, TurnEventType
from sparkth.plugins.compose.lib.constants import REFUSAL_TOOL_NAME, SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.planner.middleware.messages import get_shown_plan, get_step_number, get_step_results
from sparkth.plugins.compose.planner.middleware.types import Plan
from sparkth.plugins.compose.planner.types import ExistingPlan, StepResult

logger = get_logger(__name__)

ToolCallHandler = Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]]


def _rejected_call(request: ToolCallRequest, reason: str) -> ToolMessage:
    """The result of the planner's ``request`` when it is rejected for ``reason``: the call never
    runs, and the planner reads the reason."""
    call = request.tool_call
    logger.warning("Planner's call to '%s' was rejected: %s", call["name"], reason)
    return ToolMessage(reason, tool_call_id=call["id"], name=call["name"], status="error")


def get_outcome_or_none(result: ToolMessage) -> StepOutcome | None:
    """Get how the step that returned ``result`` stands.

    Args:
        result: what one of the planner's calls returned

    Returns:
        The step's outcome, or None when the call was not a step
    """
    return result.artifact.outcome if isinstance(result.artifact, StepResult) else None


def _get_first_step_number(messages: list[AnyMessage], pending_number: int | None) -> int | None:
    """Get the step number that the turn's first step names.

    Args:
        messages: The planner's conversation so far.
        pending_number: The step number of the call being checked, or None.

    Returns:
        The number that the first step that ran names, or ``pending_number`` when no step has run yet.
    """
    step_results = get_step_results(messages)
    if not step_results:
        return pending_number
    calls = (call for message in messages if isinstance(message, AIMessage) for call in message.tool_calls)
    first = next(call for call in calls if call["id"] == step_results[0].tool_call_id)
    return get_step_number(first)


def get_plan(messages: list[AnyMessage], existing_plan: ExistingPlan | None, pending_number: int | None) -> Plan | None:
    """Get the plan the turn follows.

    - A turn that showed a plan follows that plan.
    - A turn whose first step names a step of ``existing_plan`` follows ``existing_plan``.
    - A turn in which an agent returned the author's message to the planner follows no existing plan.

    Args:
        messages: The planner's conversation so far.
        existing_plan: A plan from an earlier message that isn't finished, or None.
        pending_number: The step number of the call being checked, or None when the call gives none.

    Returns:
        The plan, or None when the turn follows none.
    """
    step_results = get_step_results(messages)

    # No step runs before the turn's own plan is shown, so its next step is the count of steps run plus one.
    shown = get_shown_plan(messages)
    if shown is not None:
        return Plan(shown, (len(step_results) + 1,))

    # The existing plan is continued only when the turn's first step names a step. A first step that
    # names none leaves the plan aside for the whole turn.
    first = _get_first_step_number(messages, pending_number)
    if existing_plan is None or first is None:
        return None

    # The existing plan waits as the message returned by an agent is about something else
    if any(get_outcome_or_none(result) is StepOutcome.RETURNED_TO_PLANNER for result in step_results):
        return None

    # Once continued, its steps run in order from the first one the turn ran.
    if step_results:
        return Plan(existing_plan.steps, (first + len(step_results),))

    # A step that has not finished runs next, and so does the step after one that has.
    current_step = existing_plan.current_step
    if not existing_plan.has_current_step_run:
        return Plan(existing_plan.steps, (current_step,))
    return Plan(existing_plan.steps, (current_step + 1,))


def get_rejection_reason(tool_name: str, number: int, plan: Plan) -> str | None:
    """Why a call to ``tool_name`` for step ``number`` doesn't fit ``plan``, or None when it does:
    the step must be one that may run next, and the plan must have given it to this agent."""
    allowed_numbers = [allowed for allowed in plan.allowed_numbers if allowed <= len(plan.steps)]
    if not allowed_numbers:
        return REJECT_STEP_AFTER_PLAN
    if number not in allowed_numbers:
        following = " or ".join(str(allowed) for allowed in allowed_numbers)
        return REJECT_STEP_NOT_NEXT.format(step=number, next=following)
    if plan.steps[number - 1].agent != tool_name:
        return REJECT_OTHER_AGENTS_STEP.format(step=number)
    return None


async def _run_and_report_step(
    request: ToolCallRequest, handler: ToolCallHandler, step_number: int
) -> ToolMessage | Command[Any]:
    """Run the call for step ``step_number``, reporting the step on the stream as started, and as run
    once it has finished. A step in progress, one that failed and one its agent returned to the planner are not
    reported as run."""
    request.runtime.stream_writer({"type": TurnEventType.PLAN_STEP, "number": step_number, "ran": False})
    result = await handler(request)
    if isinstance(result, ToolMessage) and get_outcome_or_none(result) is StepOutcome.FINISHED:
        request.runtime.stream_writer({"type": TurnEventType.PLAN_STEP, "number": step_number, "ran": True})
    return result


def enforce_plan(existing_plan: ExistingPlan | None) -> AgentMiddleware[Any, Any, Any]:
    """Middleware that holds the planner to the plan shown to the author. Each of its calls is checked
    before it runs: one that fits the plan runs, and one that doesn't is rejected. ``existing_plan``
    is a plan from an earlier message that isn't finished.

    - A turn shows at most one plan, before its first step.
    - A turn continues the existing plan when its first step names one of that plan's steps. A first
      step that names none leaves the existing plan aside for the whole turn.
    - After an agent returned the author's message, an existing plan the turn was continuing waits.
    - While that plan waits, a call that names a step is rejected for the rest of the turn.
    - With a plan, every hand-off names the step it carries out. The steps run in order, each by the
      agent the plan gave it to.
    - An agent carrying out a step of a plan is told which step it is and its task, and to carry out only that step.
    - Each step of a plan is reported on the stream when it starts, and again once it has finished.
    - An agent that returned the author's message to the planner is not handed it again, with or without a plan.
    """

    @wrap_tool_call(name="enforce_plan")
    async def check(request: ToolCallRequest, handler: ToolCallHandler) -> ToolMessage | Command[Any]:
        messages = request.state["messages"]
        call = request.tool_call
        tool_name = call["name"]
        step_results = get_step_results(messages)

        # Refusing the message has nothing to do with a plan.
        if tool_name == REFUSAL_TOOL_NAME:
            return await handler(request)

        # The plan is shown once, and before any step runs. After one, that agent's reply could shape it.
        if tool_name == SHOW_PLAN_TOOL_NAME:
            if get_shown_plan(messages) is not None:
                return _rejected_call(request, REJECT_SECOND_PLAN)
            if step_results:
                return _rejected_call(request, REJECT_PLAN_AFTER_A_STEP)
            return await handler(request)

        # The agent has said the message is not its work.
        returned_by = {
            result.name for result in step_results if get_outcome_or_none(result) is StepOutcome.RETURNED_TO_PLANNER
        }
        if tool_name in returned_by:
            return _rejected_call(request, REJECT_AGENT_RETURNED_MESSAGE)

        # Without a plan every call runs, but for a step of the existing plan that the turn was continuing
        # when an agent returned the message.
        step_number = get_step_number(call)
        plan = get_plan(messages, existing_plan, step_number)
        if plan is None:
            continued_plan = existing_plan is not None and _get_first_step_number(messages, None) is not None
            if returned_by and continued_plan and step_number is not None:
                return _rejected_call(request, REJECT_STEP_WHILE_PLAN_WAITS)
            return await handler(request)

        # With a plan, the call must name a step that may run next, and the plan must have given that
        # step to this agent.
        if step_number is None:
            return _rejected_call(request, REJECT_MISSING_STEP_NUMBER)
        reason = get_rejection_reason(tool_name, step_number, plan)
        if reason is not None:
            return _rejected_call(request, reason)

        # An agent is told which step of the plan it is carrying out, so it leaves the other steps to their agents.
        framed = PLANNER_STEP_REQUEST.format(
            number=step_number,
            total=len(plan.steps),
            task=plan.steps[step_number - 1].task,
            request=call["args"].get("request", ""),
        )
        request = request.override(tool_call={**call, "args": {**call["args"], "request": framed}})

        return await _run_and_report_step(request, handler, step_number)

    return check
