"""The planner's middleware: calls to agents it wasn't given recorded, calls checked against the plan, one
call per reply, a limit on steps, a limit on rejected calls, no repeat hand-off, no step after an agent's
choices or a step that failed, and the turn's context on each model call."""

from sparkth.plugins.compose.planner.middleware.context import append_context
from sparkth.plugins.compose.planner.middleware.denials import record_denied_agent_calls
from sparkth.plugins.compose.planner.middleware.plan import enforce_plan
from sparkth.plugins.compose.planner.middleware.turn_limits import (
    end_at_repeat_hand_off,
    end_turn_after_agent_offers_choices,
    end_turn_after_failed_step,
    enforce_rejected_call_limit,
    enforce_step_limit,
    first_hand_off_only,
)

__all__ = [
    "append_context",
    "end_at_repeat_hand_off",
    "end_turn_after_agent_offers_choices",
    "end_turn_after_failed_step",
    "enforce_plan",
    "enforce_rejected_call_limit",
    "enforce_step_limit",
    "first_hand_off_only",
    "record_denied_agent_calls",
]
