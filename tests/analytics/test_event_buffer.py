"""Tests for the buffer that holds analytics events and writes them in one batch."""

from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sparkth.core.analytics.db import get_analytics_engine
from sparkth.core.analytics.models import raw_events
from sparkth.core.analytics.schemas.v1 import LoginMethod, UserLoggedIn, UserRegistered
from sparkth.lib.analytics import AnalyticsEventBuffer, AnalyticsEventSchema
from sparkth.lib.testing import record_statements


class _Rejected(AnalyticsEventSchema):
    """An event whose row the database rejects, because the type column is not nullable."""

    event_type = "test.rejected"
    version = 1

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "event_type": None}


async def _get_saved_actor_ids(session: AsyncSession) -> list[str | None]:
    return list(await session.scalars(select(raw_events.c.actor_id).order_by(raw_events.c.actor_id)))


async def test_events_of_different_classes_are_flushed_with_one_insert(analytics_session: AsyncSession) -> None:
    event_buffer = AnalyticsEventBuffer()
    with record_statements(get_analytics_engine()) as statements:
        event_buffer.add(UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD))
        event_buffer.add(UserRegistered(actor_id="2", method=LoginMethod.GOOGLE))
        assert statements == []
        await event_buffer.flush()

    assert sum(statement.startswith("INSERT") for statement in statements) == 1
    rows = (await analytics_session.execute(select(raw_events).order_by(raw_events.c.actor_id))).mappings().all()
    assert [(row["event_type"], row["event_version"], row["actor_id"], row["payload"]) for row in rows] == [
        ("user.logged_in", 1, "1", {"method": "password"}),
        ("user.registered", 1, "2", {"method": "google"}),
    ]
    assert rows[0]["received_at"] is not None


async def test_a_second_flush_writes_nothing(analytics_session: AsyncSession) -> None:
    event_buffer = AnalyticsEventBuffer()
    event_buffer.add(UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD))
    await event_buffer.flush()
    await event_buffer.flush()

    assert await _get_saved_actor_ids(analytics_session) == ["1"]


async def test_an_empty_flush_opens_no_session() -> None:
    with patch("sparkth.core.analytics.buffer.analytics_session_scope", side_effect=AssertionError("opened")):
        await AnalyticsEventBuffer().flush()


async def test_two_buffers_never_write_the_events_of_each_other(analytics_session: AsyncSession) -> None:
    first, second = AnalyticsEventBuffer(), AnalyticsEventBuffer()
    first.add(UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD))
    second.add(UserLoggedIn(actor_id="2", method=LoginMethod.PASSWORD))
    await first.flush()

    assert await _get_saved_actor_ids(analytics_session) == ["1"]


async def test_a_rejected_row_loses_its_flush_and_the_next_flush_works(
    analytics_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    event_buffer = AnalyticsEventBuffer()
    event_buffer.add(UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD))
    event_buffer.add(_Rejected(actor_id="2"))
    await event_buffer.flush()

    assert "Failed to write 2 analytics events" in caplog.text
    assert await _get_saved_actor_ids(analytics_session) == []
    event_buffer.add(UserLoggedIn(actor_id="3", method=LoginMethod.PASSWORD))
    await event_buffer.flush()
    assert await _get_saved_actor_ids(analytics_session) == ["3"]


async def test_an_unreachable_database_is_logged_and_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    event_buffer = AnalyticsEventBuffer()
    event_buffer.add(UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD))
    with patch("sparkth.core.analytics.buffer.analytics_session_scope", side_effect=ConnectionRefusedError("down")):
        await event_buffer.flush()

    assert "Failed to write 1 analytics events" in caplog.text
