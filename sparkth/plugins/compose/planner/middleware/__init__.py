"""The planner's middleware: calls to agents it wasn't given recorded, calls checked against the plan, one
call per reply, a limit on steps, a limit on rejected calls, a limit on an agent's tool calls, an agent's
structured reply that is not valid, no step while one is in progress or after one that failed, a question to
the author after a step that proposed a call, a message sent straight to the agent working on a step in
progress, a note to the author that the existing plan waits, and the turn's context on each model call."""

from sparkth.plugins.compose.planner.middleware.context import append_context
from sparkth.plugins.compose.planner.middleware.denials import record_denied_agent_calls
from sparkth.plugins.compose.planner.middleware.plan import enforce_plan
from sparkth.plugins.compose.planner.middleware.structured_reply import (
    end_after_invalid_structured_replies,
    keep_an_unreadable_structured_reply,
)
from sparkth.plugins.compose.planner.middleware.tool_call_limit import AgentToolCallLimiter
from sparkth.plugins.compose.planner.middleware.turn_limits import (
    ask_for_approval,
    end_turn_after_failed_step,
    end_turn_on_call_after_failed_step,
    enforce_rejected_call_limit,
    enforce_step_limit,
    first_hand_off_only,
    notify_author_of_waiting_plan,
    route_to_agent_in_progress,
    wait_for_author_while_step_in_progress,
)

__all__ = [
    "AgentToolCallLimiter",
    "append_context",
    "ask_for_approval",
    "end_after_invalid_structured_replies",
    "end_turn_after_failed_step",
    "end_turn_on_call_after_failed_step",
    "enforce_plan",
    "enforce_rejected_call_limit",
    "enforce_step_limit",
    "first_hand_off_only",
    "keep_an_unreadable_structured_reply",
    "notify_author_of_waiting_plan",
    "record_denied_agent_calls",
    "route_to_agent_in_progress",
    "wait_for_author_while_step_in_progress",
]
