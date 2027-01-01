"""TimescaleDB parity test for the period summary (the ``pg``-marked lane)."""

from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.analytics import AnalyticsEventSchema, LoginMethod, UserLoggedIn, UserRegistered, summarize

pytestmark = pytest.mark.pg


def _at(day: str, hour: int = 12) -> datetime:
    return datetime.fromisoformat(day).replace(hour=hour, tzinfo=timezone.utc)


async def _insert(session: AsyncSession, event: AnalyticsEventSchema, occurred_at: datetime) -> None:
    await session.execute(raw_events.insert().values({**event.to_dict(), "occurred_at": occurred_at}))
    await session.commit()


async def test_pg_summary_matches_sqlite_on_edges_and_distinct_actors(
    pg_analytics_session: AsyncSession, pg_refresh: Callable[[], Awaitable[None]]
) -> None:
    s = pg_analytics_session
    await _insert(s, UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD), _at("2026-03-11", 0))
    await _insert(s, UserLoggedIn(actor_id="1", method=LoginMethod.PASSWORD), _at("2026-03-20", 23))
    await _insert(s, UserLoggedIn(actor_id="2", method=LoginMethod.PASSWORD), _at("2026-03-21", 0))
    await _insert(s, UserRegistered(actor_id="3", method=LoginMethod.PASSWORD), _at("2026-03-10"))
    await pg_refresh()

    rows = await summarize(s, date(2026, 3, 11), date(2026, 3, 20))

    core = {r.key: (r.current, r.previous) for r in rows if r.plugin is None}
    assert core == {"logins": (2, 0), "active_users": (1, 1), "signups": (0, 1)}
