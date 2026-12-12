"""Middleware that sends the author's message straight to the agent working on a step in progress."""

from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, before_agent
from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.planner.types import ExistingPlan

logger = get_logger(__name__)


def route_to_agent_in_progress(agent: str, existing_plan: ExistingPlan | None) -> AgentMiddleware[Any, Any, Any]:
    """Build middleware that routes the author's message to ``agent`` before the planner is asked.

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
    if existing_plan is not None and not existing_plan.has_current_step_run:
        if existing_plan.steps[existing_plan.current_step - 1].agent == agent:
            args["step"] = existing_plan.current_step

    @before_agent(can_jump_to=["tools"], name="route_to_agent_in_progress")
    def route_to_agent_in_progress(state: AgentState[Any], runtime: Runtime[AuditModelInfo]) -> dict[str, Any]:
        logger.info("The step of '%s' is in progress; the author's message goes straight to it", agent)
        hand_off = {"name": agent, "args": args, "id": "step_in_progress"}
        return {"messages": [AIMessage("", tool_calls=[hand_off])], "jump_to": "tools"}

    return route_to_agent_in_progress
