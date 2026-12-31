"""What a call rejected for arguments that do not fit its tool's schema leaves behind, without the arguments."""

from pydantic import ValidationError

from sparkth.lib.audit import record_event_now, scrub_error_detail
from sparkth.lib.audit.events import AuditModelInfo, AuditOutcome, AuditToolCall, ToolFailedAuditEvent


async def record_rejected_call(tool_name: str, error: ValidationError, model: AuditModelInfo) -> None:
    """Record a call that never reached its tool as a failed tool call, without its arguments.

    The call has no earlier record, so a record that cannot be written raises.

    Args:
        tool_name: The name of the tool the call was for.
        error: How the call's arguments did not fit the tool's schema.
        model: The model that made the call.
    """
    await record_event_now(
        ToolFailedAuditEvent(
            outcome=AuditOutcome.FAILURE,
            tool=AuditToolCall(name=tool_name),
            model=model,
            error_detail=scrub_error_detail(error),
        )
    )
