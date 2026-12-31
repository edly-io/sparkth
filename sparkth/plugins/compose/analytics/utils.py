"""Record a turn's replies, tool calls and failures as analytics events.

Order events by ``occurred_at`` (when it happened), not ``received_at`` (when the row
landed).

Known gap: the events of a request are dropped when its route raises, because their flush is queued on
``background_tasks``. Those counts are lower bounds. ``compose.message_sent``, ``compose.tool_invoked`` and
``compose.turn_failed`` are written on detached tasks instead, so a failed turn still counts them.
"""

from datetime import datetime, timezone

from sparkth.lib.analytics import AnalyticsEventBuffer
from sparkth.lib.audit import ToolFailureKind
from sparkth.plugins.compose.analytics.events import (
    ComposeToolInvoked,
    ComposeTurnFailed,
    ComposeTurnServedV3,
    ToolOutcome,
    TurnFailureCause,
)
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution, ServedTurn, StreamedTurn
from sparkth.plugins.compose.tools import tool_category


def as_utc(value: datetime) -> datetime:
    """Read a stored timestamp as UTC-aware; SQLite returns a ``timezone=True`` column naive."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def record_turn_served(
    event_buffer: AnalyticsEventBuffer, attribution: AnalyticsAttribution, served_turn: ServedTurn
) -> None:
    """Record one served turn in a buffer.

    Args:
        event_buffer: The buffer to add the event to, which is not flushed here.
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
            tool_call_count=served_turn.tool_call_count,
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


def record_tool_call(
    event_buffer: AnalyticsEventBuffer,
    attribution: AnalyticsAttribution,
    tool_name: str,
    failure: ToolFailureKind | None,
) -> None:
    """Record one finished tool call in a buffer.

    Args:
        event_buffer: The buffer to add the event to, which is not flushed here.
        attribution: The conversation and author of the turn.
        tool_name: The name of the tool.
        failure: How the call failed, or None if it succeeded.
    """
    event_buffer.add(
        ComposeToolInvoked(
            actor_id=attribution.actor_id,
            conversation_id=attribution.conversation_id,
            tool_name=tool_name,
            tool_category=tool_category(tool_name),
            outcome=ToolOutcome.SUCCEEDED if failure is None else ToolOutcome.FAILED,
            failure_kind=failure,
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
