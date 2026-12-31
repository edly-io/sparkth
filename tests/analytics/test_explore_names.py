"""Tests for actor names and the permissions of ``GET /api/v1/analytics/query``."""

from collections.abc import Generator
from datetime import datetime, timezone
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics import ANALYTICS_EVENTS
from sparkth.core.analytics.models import raw_events
from sparkth.core.models.user import User
from sparkth.lib.analytics import AnalyticsEventSchema
from sparkth.lib.auth import get_current_user
from sparkth.lib.permissions.scopes import USER
from sparkth.lib.testing import grant_global_permission, grant_permission_at_scope

URL = "/api/v1/analytics/query"
EVENT = "test.explore_names"


class _Named(AnalyticsEventSchema):
    event_type = EVENT
    version = 1

    outcome: str
    label: str


@pytest.fixture(autouse=True)
def _registered() -> Generator[None, None, None]:
    ANALYTICS_EVENTS.add_item(_Named)
    yield
    ANALYTICS_EVENTS.remove((_Named.event_type, _Named.version))


def _params(**params: Any) -> dict[str, Any]:
    return {"from": "2026-03-01", "to": "2026-03-31", "event_type": EVENT, "group_by": "actor", **params}


async def _setup(session: AsyncSession, analytics: SQLAlchemyAsyncSession, *permissions: str) -> None:
    reader = User(id=1, name="Reader", username="reader", email="r@example.com", hashed_password="x")
    other = User(id=2, name="Other", username="other", email="o@example.com", hashed_password="x")
    session.add_all([reader, other])
    await session.flush()
    for permission in permissions:
        await grant_global_permission(session, 1, permission)
    await session.commit()

    from sparkth.main import app

    async def override() -> User:
        return reader

    app.dependency_overrides[get_current_user] = override
    for actor in ("1", "2", "999", "abc"):
        row = _Named(actor_id=actor, outcome="succeeded", label="1").to_dict()
        at = datetime(2026, 3, 2, 12, tzinfo=timezone.utc)
        await analytics.execute(raw_events.insert().values({**row, "occurred_at": at}))
    await analytics.commit()


async def test_actor_names_present_when_grouped_by_actor(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    await _setup(session, analytics_session, "analytics.read", "user.read")

    response = await client.get(URL, params=_params(group_by="actor", **{"filter": "outcome:succeeded"}))

    assert response.status_code == 200
    assert response.json()["actor_names"] == {"1": "reader", "2": "other"}


@pytest.mark.parametrize(
    "permissions", [("analytics.read",), ("user.read",)], ids=["no-user.read", "no-analytics.read"]
)
async def test_query_needs_analytics_read_and_user_read(
    permissions: tuple[str, ...], client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    await _setup(session, analytics_session, *permissions)

    response = await client.get(URL, params=_params())

    assert response.status_code == 403


async def test_query_refuses_user_read_on_one_user(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    """Explore shows every user's activity, so ``user.read`` on one user is not enough."""
    await _setup(session, analytics_session, "analytics.read")
    await grant_permission_at_scope(session, 1, "user.read", USER, "2")

    response = await client.get(URL, params=_params())

    assert response.status_code == 403


async def test_actor_names_skip_unknown_and_non_numeric_ids(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    await _setup(session, analytics_session, "analytics.read", "user.read")

    response = await client.get(URL, params=_params())

    assert response.status_code == 200
    names = response.json()["actor_names"]
    assert "999" not in names and "abc" not in names


async def test_actor_names_only_for_group_by_actor(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    await _setup(session, analytics_session, "analytics.read", "user.read")

    response = await client.get(URL, params=_params(group_by="label"))

    assert response.status_code == 200
    assert response.json()["actor_names"] == {}
