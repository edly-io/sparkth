"""What a call rejected for arguments that do not fit its tool's schema leaves behind, without the arguments."""

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from sparkth.lib.audit import record_event_now
from sparkth.lib.audit.events import AuditOutcome, AuditToolCall, ToolFailedAuditEvent
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import MAX_REJECTION_ERRORS

logger = get_logger(__name__)


def get_rejection_summary(error: ValidationError) -> str:
    """Get where and why arguments did not fit a schema, leaving out the values the model submitted.

    Each error gives its location, message and type. Only the first errors are given, and the rest are counted.

    Args:
        error: The validation error of the arguments.

    Returns:
        The errors, separated by semicolons.
    """
    errors = error.errors(include_url=False, include_context=False, include_input=False)
    parts = [
        f"{'.'.join(str(step) for step in found['loc'])}: {found['msg']} ({found['type']})"
        for found in errors[:MAX_REJECTION_ERRORS]
    ]
    if len(errors) > MAX_REJECTION_ERRORS:
        parts.append(f"and {len(errors) - MAX_REJECTION_ERRORS} more")
    return "; ".join(parts)


async def record_rejected_call(tool_name: str, summary: str) -> None:
    """Record a call that never reached its tool as a failed tool call, without its arguments.

    Args:
        tool_name: The name of the tool the call was for.
        summary: Why the arguments were rejected.
    """
    try:
        await record_event_now(
            ToolFailedAuditEvent(outcome=AuditOutcome.FAILURE, tool=AuditToolCall(name=tool_name), error_detail=summary)
        )
    # The model reads the rejection whether or not it is on record, so a store that is down must not end the turn.
    except SQLAlchemyError:
        logger.exception("Audit 'tool.failed' write failed for the rejected call to tool '%s'", tool_name)
