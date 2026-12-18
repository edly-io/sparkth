"""The planner's middleware: calls to agents it wasn't given recorded, calls checked against the plan, one
call per reply, a limit on steps, a limit on rejected calls, no step while one is in progress or after
one that failed, a message sent straight to the agent working on a step in progress, no step at all in a
turn that only shows its plan, and the turn's context on each model call."""

from sparkth.plugins.compose.planner.middleware.approval import end_turn_once_plan_is_shown, hold_steps_until_approved
from sparkth.plugins.compose.planner.middleware.context import append_context
from sparkth.plugins.compose.planner.middleware.denials import record_denied_agent_calls
from sparkth.plugins.compose.planner.middleware.plan import enforce_plan
from sparkth.plugins.compose.planner.middleware.turn_limits import (
    end_turn_after_failed_step,
    enforce_rejected_call_limit,
    enforce_step_limit,
    first_hand_off_only,
    route_to_agent_in_progress,
    wait_for_author_while_step_in_progress,
)

__all__ = [
    "append_context",
    "end_turn_after_failed_step",
    "end_turn_once_plan_is_shown",
    "hold_steps_until_approved",
    "enforce_plan",
    "enforce_rejected_call_limit",
    "enforce_step_limit",
    "first_hand_off_only",
    "record_denied_agent_calls",
    "route_to_agent_in_progress",
    "wait_for_author_while_step_in_progress",
]
