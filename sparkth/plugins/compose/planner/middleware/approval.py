"""Middleware of a turn that only shows its plan: the turn ends once the plan is shown, and no step runs."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentState, ToolCallRequest, before_model, wrap_tool_call
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import REJECT_STEP_BEFORE_APPROVAL
from sparkth.plugins.compose.lib.constants import DROP_PLAN_TOOL_NAME, REFUSAL_TOOL_NAME, SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.planner.middleware.messages import get_shown_plan

logger = get_logger(__name__)


@before_model(can_jump_to=["end"], name="end_turn_once_plan_is_shown")
def end_turn_once_plan_is_shown(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any] | None:
    """End the turn as soon as its plan is shown, so the author can approve it before anything runs.

    Args:
        state: the planner's conversation so far
        runtime: the planner's run

    Returns:
        A jump to the end of the turn once a plan is shown, or None to ask the planner
    """
    if get_shown_plan(state["messages"]) is None:
        return None
    logger.info("The plan is shown; the turn ends there and waits for the author's approval")
    return {"jump_to": "end"}


@wrap_tool_call(name="hold_steps_until_approved")
async def hold_steps_until_approved(
    request: ToolCallRequest, handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]]
) -> ToolMessage | Command[Any]:
    """Reject every step the planner hands to an agent, and tell it to show a plan.

    Showing a plan, dropping one and refusing the message run as usual.

    Args:
        request: the planner's call
        handler: runs the call

    Returns:
        The call's result, or the rejection the planner reads when the call is a step
    """
    call = request.tool_call
    if call["name"] in (SHOW_PLAN_TOOL_NAME, DROP_PLAN_TOOL_NAME, REFUSAL_TOOL_NAME):
        return await handler(request)
    logger.warning("Planner's call to '%s' was held back: the turn only shows the plan", call["name"])
    return ToolMessage(REJECT_STEP_BEFORE_APPROVAL, tool_call_id=call["id"], name=call["name"], status="error")
