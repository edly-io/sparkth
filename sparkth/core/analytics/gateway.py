"""The analytics emission gateway — validate an event, then land it in raw_events.

The single write path for analytics events: resolve the versioned schema, validate
the payload against it, and insert one immutable row into ``raw_events``. Callers
provide the analytics session — the API injects ``get_analytics_session``; future
background callers wrap ``analytics_session_scope()``.
"""

from datetime import datetime
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from sparkth.core.analytics import get_event_schema
from sparkth.core.analytics.models import raw_events
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


async def ingest_event(
    session: AsyncSession,
    event_type: str,
    version: int,
    payload: dict[str, Any],
    actor_id: str | None = None,
    occurred_at: datetime | None = None,
    commit: bool = True,
) -> None:
    """Validate ``payload`` against the registered schema and land it in ``raw_events``.

    Args:
        session: An async session bound to the analytics database.
        event_type: The base event name, e.g. ``"assessment.submitted"``.
        version: The schema version, e.g. ``1``.
        payload: The raw event body to validate.
        actor_id: The authenticated user id, stored for provenance.
        occurred_at: When the event happened; defaults to ``now(UTC)``.
        commit: Whether to commit the insert. Pass ``False`` to land a group of events
            in one transaction — the caller then owns the commit, and a failure on any
            event rolls back the whole group.

    Raises:
        UnknownEventTypeError: No schema is registered for ``(event_type, version)``.
        TypeError: The payload holds ``actor_id`` or ``occurred_at``.
        pydantic.ValidationError: The payload does not satisfy the schema.
        sqlalchemy.exc.SQLAlchemyError: The insert failed.
    """
    # An event needs an actor. The empty one stands in when there is none and is never stored.
    event = get_event_schema(event_type, version)(**payload, actor_id=actor_id or "")
    # The caller's actor and time replace the event's own.
    row = {**event.to_dict(), "actor_id": actor_id, "occurred_at": occurred_at or event.occurred_at}

    try:
        await session.execute(raw_events.insert().values(row))
        if commit:
            await session.commit()
    except SQLAlchemyError:
        logger.exception("Failed to land analytics event %s v%s", event_type, version)
        await session.rollback()
        raise
