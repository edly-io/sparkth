"""Recording the planner's calls to agents it wasn't given, and to names no agent has."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import ToolCallRequest, wrap_tool_call
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from sparkth.lib.audit import record_event_now
from sparkth.lib.audit.events import (
    AuditOutcome,
    AuditTarget,
    AuditToolCall,
    PermissionDeniedAuditEvent,
    ToolFailedAuditEvent,
)
from sparkth.plugins.compose.constants import UNKNOWN_AGENT_DETAIL
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS


@wrap_tool_call(name="record_denied_agent_calls")
async def record_denied_agent_calls(
    request: ToolCallRequest, handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]]
) -> ToolMessage | Command[Any]:
    """Record a call to an agent the planner wasn't given as a denial, and one to a name no agent has as a
    failed tool call, then let it go on.

    Args:
        request: the planner's call
        handler: runs the call

    Returns:
        The call's result; an agent the planner wasn't given gets an error back, unchanged
    """
    if request.tool is None:
        name = request.tool_call["name"]
        # A registered agent that wasn't given to the planner: the author may not use it.
        if any(agent.name == name for _, agent in COMPOSE_AGENTS.iter_items()):
            await record_event_now(
                PermissionDeniedAuditEvent(outcome=AuditOutcome.DENIED, target=AuditTarget(type="agent", id=name))
            )
        # A name no registered agent has: the model made it up.
        else:
            await record_event_now(
                ToolFailedAuditEvent(
                    outcome=AuditOutcome.FAILURE, tool=AuditToolCall(name=name), error_detail=UNKNOWN_AGENT_DETAIL
                )
            )
    return await handler(request)
