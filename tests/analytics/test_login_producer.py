from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.core.config import get_settings
from sparkth.core.models.user import User
from sparkth.core.models.whitelist import WhitelistedEmail
from sparkth.core.security import get_password_hash

pytestmark = pytest.mark.usefixtures("existing_user")

LOGIN_URL = "/api/v1/auth/login"
GOOGLE_CALLBACK_URL = "/api/v1/auth/google/callback?code=x"


async def _make_verified_user(session: AsyncSession, username: str, password: str) -> User:
    user = User(
        name="Login Producer",
        username=username,
        email=f"{username}@example.com",
        hashed_password=get_password_hash(password),
        email_verified=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def test_successful_login_emits_user_logged_in_event(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    user = await _make_verified_user(session, "loginproducer", "testpassword")
    before = datetime.now(timezone.utc)

    response = await client.post(LOGIN_URL, json={"username": "loginproducer", "password": "testpassword"})
    assert response.status_code == 200

    rows = (await analytics_session.execute(select(raw_events))).mappings().all()
    assert len(rows) == 1
    assert rows[0]["event_type"] == "user.logged_in"
    assert rows[0]["event_version"] == 1
    assert rows[0]["actor_id"] == str(user.id)
    assert rows[0]["payload"] == {"method": "password"}
    assert before <= rows[0]["occurred_at"].replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc)


async def test_login_succeeds_when_the_analytics_write_fails(
    client: AsyncClient,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _make_verified_user(session, "stilllogsin", "testpassword")
    await analytics_session.execute(text("DROP TABLE raw_events"))
    await analytics_session.commit()

    response = await client.post(LOGIN_URL, json={"username": "stilllogsin", "password": "testpassword"})

    assert response.status_code == 200
    assert "access_token" in response.json()
    assert "Failed to write 1 analytics events" in caplog.text


def _google_patches(google_id: str, email: str) -> tuple[Any, Any]:
    return (
        patch("sparkth.api.v1.auth.exchange_auth_code", new_callable=AsyncMock, return_value={"access_token": "t"}),
        patch(
            "sparkth.api.v1.auth.get_google_user_info",
            new_callable=AsyncMock,
            return_value={"id": google_id, "email": email, "name": "Google User"},
        ),
    )


async def test_google_login_emits_user_logged_in_event(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    user = await _make_verified_user(session, "googleproducer", "testpassword")
    exchange, user_info = _google_patches("gid-producer", user.email)

    with exchange, user_info:
        response = await client.get(GOOGLE_CALLBACK_URL)
    assert response.status_code == 302
    assert response.headers["location"].startswith("/login/callback")

    rows = (await analytics_session.execute(select(raw_events))).mappings().all()
    assert len(rows) == 1
    assert rows[0]["event_type"] == "user.logged_in"
    assert rows[0]["event_version"] == 1
    assert rows[0]["actor_id"] == str(user.id)
    assert rows[0]["payload"] == {"method": "google"}


async def test_google_signup_counts_as_a_login(
    client: AsyncClient,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A first Google sign-in creates the account and logs the user in, so it is a login too."""
    monkeypatch.setattr(get_settings(), "REGISTRATION_ENABLED", True)
    session.add(WhitelistedEmail(value="newgoogle@example.com", entry_type="email", added_by_id=None))
    await session.commit()
    exchange, user_info = _google_patches("gid-new", "newgoogle@example.com")

    with exchange, user_info:
        response = await client.get(GOOGLE_CALLBACK_URL)
    assert response.status_code == 302

    result = await analytics_session.execute(select(raw_events).where(raw_events.c.event_type == "user.logged_in"))
    assert [row["payload"] for row in result.mappings().all()] == [{"method": "google"}]


async def test_refused_google_login_emits_nothing(
    client: AsyncClient, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    """A callback that sends the user back to the login page did not log anyone in."""
    with patch("sparkth.api.v1.auth.exchange_auth_code", new_callable=AsyncMock, side_effect=ValueError("denied")):
        response = await client.get(GOOGLE_CALLBACK_URL)
    assert response.headers["location"].startswith("/login?error=")

    assert (await analytics_session.execute(select(raw_events))).mappings().all() == []


async def test_an_invalid_event_is_raised_by_the_google_callback(client: AsyncClient, session: AsyncSession) -> None:
    """An invalid event is a ValueError, and the callback must not turn it into a login page redirect."""
    user = await _make_verified_user(session, "googleinvalid", "testpassword")
    exchange, user_info = _google_patches("gid-invalid", user.email)

    with (
        exchange,
        user_info,
        patch("sparkth.api.v1.auth.UserLoggedIn", side_effect=ValueError("wrong fields")),
        pytest.raises(ValueError, match="wrong fields"),
    ):
        await client.get(GOOGLE_CALLBACK_URL)
