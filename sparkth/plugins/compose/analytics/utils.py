"""Record a turn's replies and failures as analytics events, and read the tools it executed.

Order events by ``occurred_at`` (when it happened), not ``received_at`` (when the row
landed).

Known gap: the events of a request are dropped when its route raises, because their flush is queued on
``background_tasks``. Those counts are lower bounds. ``compose.message_sent`` and ``compose.turn_failed``
are written on detached tasks instead, so a failed turn still counts both.
"""

from datetime import datetime, timezone
from typing import Any

from sparkth.lib.analytics import AnalyticsEventBuffer
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.analytics.events import (
    ComposeToolInvoked,
    ComposeTurnFailed,
    ComposeTurnServedV3,
    ToolOutcome,
    TurnFailureCause,
)
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution, ExecutedTool, ServedTurn, StreamedTurn
from sparkth.plugins.compose.tools import tool_category

logger = get_logger(__name__)


# The two completion paths report executions under different keys: the streaming
# path records {"name": …, "failure": …} from its tool_end events, while the non-streaming
# provider records {"tool": …, "tool_input": …, "output": …, "failure": …}. Both are read
# here so the mapping exists in exactly one place.
_TOOL_NAME_KEYS = ("name", "tool")


def _record_name(record: dict[str, Any]) -> str | None:
    """Return the first non-empty string found under either path's name key."""
    for key in _TOOL_NAME_KEYS:
        value = record.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def executed_tools_from(records: list[dict[str, Any]]) -> list[ExecutedTool]:
    """Read the executed tools from either completion path's execution records.

    Order and duplicates are preserved — two executions are two authoring actions. An
    unusable record is dropped and logged rather than raising.

    Only the name and failure are read, and only the *keys* of a bad record are logged:
    ``tool_input`` and ``output`` can hold course content and must never reach a payload or
    a log line.
    """
    executed: list[ExecutedTool] = []
    for record in records:
        name = _record_name(record)
        if name is None:
            logger.warning(
                "Dropping a chat tool execution record with no usable name key; keys present: %s",
                sorted(record),
            )
            continue
        executed.append(ExecutedTool(name, record.get("failure")))
    return executed


def as_utc(value: datetime) -> datetime:
    """Read a stored timestamp as UTC-aware; SQLite returns a ``timezone=True`` column naive."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def record_turn_served(
    event_buffer: AnalyticsEventBuffer, attribution: AnalyticsAttribution, served_turn: ServedTurn
) -> None:
    """Add one served turn, then one ``compose.tool_invoked`` per tool it executed.

    Args:
        event_buffer: The buffer to add the events to. The caller flushes it.
        attribution: The conversation, provider, model and author of the turn.
        served_turn: What happened in the turn.
    """
    event_buffer.add(
        ComposeTurnServedV3(
            actor_id=attribution.actor_id,
            conversation_id=attribution.conversation_id,
            provider=attribution.provider,
            model=attribution.model,
            streamed=isinstance(served_turn, StreamedTurn),
            rag_used=served_turn.rag_used,
            tool_call_count=len(served_turn.executed_tools),
            stopped_at=served_turn.stopped_at if isinstance(served_turn, StreamedTurn) else None,
            agent=served_turn.routing.agent,
            refused=served_turn.routing.refused,
            agents=list(served_turn.agents),
            routed_to_agent_in_progress=served_turn.routed_to_agent_in_progress,
            returned_to_planner=served_turn.returned_to_planner,
            call_proposed=served_turn.call_proposed,
            approval_answer=served_turn.approval_answer,
        )
    )
    for tool in served_turn.executed_tools:
        event_buffer.add(
            ComposeToolInvoked(
                actor_id=attribution.actor_id,
                conversation_id=attribution.conversation_id,
                tool_name=tool.name,
                tool_category=tool_category(tool.name),
                outcome=ToolOutcome.SUCCEEDED if tool.failure is None else ToolOutcome.FAILED,
                failure_kind=tool.failure,
            )
        )


async def record_turn_failed(
    *,
    conversation_id: str | None,
    provider: str | None,
    model: str | None,
    cause: TurnFailureCause,
    streamed: bool,
    actor_id: str,
) -> None:
    """Write one failed turn with a buffer of its own.

    Args:
        conversation_id: The conversation of the turn, or None when there is none.
        provider: The provider of the turn's model, or None when it is not known.
        model: The model of the turn, or None when it is not known.
        cause: Why the turn failed.
        streamed: Whether the reply was to be streamed.
        actor_id: The author.
    """
    event_buffer = AnalyticsEventBuffer()
    event_buffer.add(
        ComposeTurnFailed(
            actor_id=actor_id,
            conversation_id=conversation_id,
            provider=provider,
            model=model,
            cause=cause,
            streamed=streamed,
        )
    )
    await event_buffer.flush()
