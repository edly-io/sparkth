"""Hold analytics events in memory and write them in one batch."""

from sqlalchemy import insert
from sqlalchemy.exc import SQLAlchemyError

from sparkth.core.analytics.models import raw_events
from sparkth.core.analytics.schemas.base import AnalyticsEventSchema
from sparkth.lib.db import analytics_session_scope
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


class AnalyticsEventBuffer:
    """Hold analytics events until they are written.

    Attributes:
        events: The events that are not written yet.
    """

    def __init__(self) -> None:
        self.events: list[AnalyticsEventSchema] = []

    def add(self, event: AnalyticsEventSchema) -> None:
        """Add an event to the ones the next flush writes.

        Args:
            event: The event to add.
        """
        self.events.append(event)

    async def flush(self) -> None:
        """Write every held event with one insert.

        A failed write is logged and its events are dropped.
        """
        events, self.events = self.events, []
        if not events:
            return
        try:
            async with analytics_session_scope() as session:
                await session.execute(insert(raw_events).values([event.to_dict() for event in events]))
                await session.commit()
        except SQLAlchemyError, OSError:
            logger.exception("Failed to write %d analytics events", len(events))
