"""Tests for the route that opens a Studio session from an author's JWT."""

import json
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import DEFAULT, AsyncMock, MagicMock, patch

import jwt
import pytest
from aiohttp import ClientConnectionError
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from redis.exceptions import RedisError
from sqlalchemy import select as sa_select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.models import AuditEvent, User
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import AuditEventsFetcher, FakeRedis, mock_http_session
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.models import OpenEdxIdentity, OpenEdxSite
from sparkth.plugins.openedx.studio.accounts import get_identity_or_none
from sparkth.plugins.openedx.tests.studio_helpers import (
    COURSE_KEY,
    SITE_ID,
    STUDIO_ORIGIN,
    generate_signing_key,
    get_access_body,
    get_site,
    sign_author_token,
)

SESSION_URL = "/api/v1/openedx/studio/session"

# existing_user seeds the default roles and takes user id 1, so an author's account is a second user.
pytestmark = pytest.mark.usefixtures("existing_user", "fake_redis")


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return generate_signing_key()


@pytest.fixture(autouse=True)
def studio_sessions_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)


@pytest.fixture(autouse=True)
async def registered_site(session: AsyncSession, signing_key: rsa.RSAPrivateKey) -> None:
    session.add(get_site(signing_key))
    await session.commit()


@pytest.fixture
def studio() -> Generator[MagicMock]:
    """Studio answering the access check with an author who may write; tests replace the answer."""
    http = mock_http_session(json.dumps(get_access_body()))
    with patch("sparkth.lib.http.ClientSession", return_value=http):
        yield http


def set_studio_answer(studio: MagicMock, status: int = 200, **overrides: Any) -> None:
    """Make Studio answer the access check with ``status`` and the default body changed by ``overrides``."""
    response = studio.request.return_value
    response.status = status
    response.text.return_value = json.dumps(get_access_body(**overrides))


async def get_author_accounts(session: AsyncSession) -> list[User]:
    """Return every account except the one the suite seeds."""
    result = await session.exec(select(User).where(User.username != "existing-user"))
    return list(result.all())


def get_body(token: str, **overrides: str) -> dict[str, str]:
    return {"site_id": SITE_ID, "course_key": COURSE_KEY, "token": token, **overrides}


async def get_login_methods(analytics_session: SQLAlchemyAsyncSession, event_type: str) -> list[str]:
    """Return the ``method`` of every analytics event of ``event_type``, in the order they were written."""
    result = await analytics_session.execute(
        sa_select(raw_events.c.payload).where(raw_events.c.event_type == event_type)
    )
    return [payload["method"] for payload in result.scalars().all()]


def get_auth_events(events: list[AuditEvent]) -> list[AuditEvent]:
    """Return the authentication events among ``events``, leaving out the role grants a new account records."""
    return [event for event in events if event.category == "auth"]


def get_event_names(events: list[AuditEvent]) -> list[str]:
    return [f"{event.category}.{event.action}" for event in get_auth_events(events)]


async def test_a_first_session_creates_the_account_and_returns_a_sparkth_token(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["site_id"] == SITE_ID
    assert body["user"]["username"] == "author1"
    assert body["user"]["name"] == "Author One"

    user = (await session.exec(select(User).where(User.username == "author1"))).one()
    assert user.email == "author1@example.com"
    assert user.email_verified is True
    assert user.hashed_password is None
    assert body["user"]["id"] == user.id

    identity = (await session.exec(select(OpenEdxIdentity))).one()
    assert (identity.site_id, identity.lms_user_id, identity.user_id) == (SITE_ID, 42, user.id)
    assert identity.lms_username == "author1"


async def test_the_sparkth_token_names_the_site_and_expires_with_the_author_token(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    token = sign_author_token(signing_key, lifetime=timedelta(minutes=10))

    response = await client.post(SESSION_URL, json=get_body(token))

    settings = get_settings()
    claims = jwt.decode(response.json()["access_token"], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert claims["sub"] == "author1"
    assert claims["oe_site"] == SITE_ID
    remaining = datetime.fromtimestamp(claims["exp"], timezone.utc) - datetime.now(timezone.utc)
    assert timedelta(minutes=8) < remaining <= timedelta(minutes=9)
    expires_at = datetime.fromisoformat(response.json()["expires_at"])
    assert abs(expires_at - datetime.fromtimestamp(claims["exp"], timezone.utc)) < timedelta(seconds=2)


async def test_studio_is_asked_about_the_course_with_the_author_token(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    token = sign_author_token(signing_key)

    await client.post(SESSION_URL, json=get_body(token))

    method, url = studio.request.call_args.args
    assert method == "GET"
    assert url == f"https://studio.acme.example/api/sparkth/v1/courses/{COURSE_KEY}/access"
    scheme, sent_token = studio.request.call_args.kwargs["headers"]["Authorization"].split(" ", 1)
    assert scheme.lower() == "jwt"
    assert sent_token == token


async def test_the_author_token_and_the_access_answer_are_cached(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock, fake_redis: FakeRedis
) -> None:
    token = sign_author_token(signing_key, lifetime=timedelta(minutes=10))

    response = await client.post(SESSION_URL, json=get_body(token))

    user_id = response.json()["user"]["id"]
    token_key = f"openedx:studio-token:{user_id}:{SITE_ID}"
    assert fake_redis.store[token_key] == token
    token_ttl = fake_redis.ttls[token_key]
    assert token_ttl is not None and 530 < token_ttl <= 540
    access_key = f"openedx:studio-access:{user_id}:{SITE_ID}:{COURSE_KEY}"
    assert json.loads(fake_redis.store[access_key])["can_write"] is True
    assert fake_redis.ttls[access_key] == 300


async def test_a_returning_author_keeps_the_same_account(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    first = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))
    set_studio_answer(studio, username="renamed")
    second = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert second.json()["user"]["id"] == first.json()["user"]["id"]
    assert len(await get_author_accounts(session)) == 1
    identity = (await session.exec(select(OpenEdxIdentity))).one()
    await session.refresh(identity)
    assert identity.lms_username == "renamed"


async def test_an_author_is_never_attached_to_an_account_that_already_has_their_email(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    existing = User(name="Existing", username="existing", email="author1@example.com", email_verified=False)
    session.add(existing)
    await session.commit()

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 409
    assert "access_token" not in response.json()
    assert (await session.exec(select(OpenEdxIdentity))).all() == []
    await session.refresh(existing)
    assert existing.email_verified is False


async def test_the_email_is_compared_without_regard_to_case(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    session.add(User(name="Existing", username="existing", email="author1@example.com"))
    await session.commit()
    set_studio_answer(studio, email="Author1@Example.com")

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 409


async def test_a_taken_username_gets_a_suffix(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    session.add(User(name="Other", username="author1", email="other@example.com"))
    await session.commit()

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    username = response.json()["user"]["username"]
    assert username != "author1"
    assert username.startswith("author1")
    assert len(username) <= 20


async def test_a_first_session_is_recorded_as_a_registration_and_a_login(
    client: AsyncClient,
    signing_key: rsa.RSAPrivateKey,
    studio: MagicMock,
    audit_events: AuditEventsFetcher,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    user_id = str(response.json()["user"]["id"])
    events = get_auth_events(await audit_events())
    assert get_event_names(events) == ["auth.registered", "auth.login"]
    assert [(event.outcome, event.actor_id) for event in events] == [("success", user_id), ("success", user_id)]
    assert await get_login_methods(analytics_session, "user.registered") == ["openedx"]
    assert await get_login_methods(analytics_session, "user.logged_in") == ["openedx"]


async def test_refreshing_a_live_session_is_not_recorded_as_another_login(
    client: AsyncClient,
    signing_key: rsa.RSAPrivateKey,
    studio: MagicMock,
    audit_events: AuditEventsFetcher,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))
    await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert get_event_names(await audit_events()) == ["auth.registered", "auth.login"]
    assert await get_login_methods(analytics_session, "user.logged_in") == ["openedx"]


async def test_a_session_that_starts_after_the_last_one_expired_is_a_new_login(
    client: AsyncClient,
    signing_key: rsa.RSAPrivateKey,
    studio: MagicMock,
    audit_events: AuditEventsFetcher,
    fake_redis: FakeRedis,
) -> None:
    await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))
    fake_redis.store.clear()
    await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert get_event_names(await audit_events()) == ["auth.registered", "auth.login", "auth.login"]


async def test_the_route_is_absent_while_studio_sessions_are_switched_off(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", False)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 404
    studio.request.assert_not_called()


async def test_an_unknown_site_is_refused(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key), site_id="nowhere"))

    assert response.status_code == 404
    studio.request.assert_not_called()


async def test_a_disabled_site_is_refused(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    site = await session.get(OpenEdxSite, SITE_ID)
    assert site is not None
    site.enabled = False
    session.add(site)
    await session.commit()

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 404


async def test_a_token_the_site_did_not_sign_is_refused_before_studio_is_asked(
    client: AsyncClient, session: AsyncSession, studio: MagicMock
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(generate_signing_key())))

    assert response.status_code == 401
    studio.request.assert_not_called()
    assert await get_author_accounts(session) == []


async def test_a_token_about_to_expire_is_refused(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    token = sign_author_token(signing_key, lifetime=timedelta(seconds=30))

    response = await client.post(SESSION_URL, json=get_body(token))

    assert response.status_code == 401


async def test_an_author_with_an_unverified_email_is_refused(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    token = sign_author_token(signing_key, email_verified=False)

    response = await client.post(SESSION_URL, json=get_body(token))

    assert response.status_code == 403
    assert await get_author_accounts(session) == []


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_an_author_studio_refuses_gets_no_account(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock, status: int
) -> None:
    set_studio_answer(studio, status)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 403
    assert await get_author_accounts(session) == []


async def test_an_author_who_cannot_write_is_refused(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    set_studio_answer(studio, can_write=False)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 403


async def test_a_course_with_compose_switched_off_is_refused_with_its_own_status(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    set_studio_answer(studio, enabled=False)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 409
    assert await get_author_accounts(session) == []


@pytest.mark.parametrize(
    "overrides",
    [{"lms_user_id": 7}, {"course_key": "course-v1:Acme+OTHER+2027"}, {"role": "learner"}],
    ids=["another-user", "another-course", "unknown-role"],
)
async def test_an_answer_that_does_not_match_the_request_is_a_failed_check(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock, overrides: dict[str, Any]
) -> None:
    set_studio_answer(studio, **overrides)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502


async def test_a_studio_error_is_a_failed_check(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    set_studio_answer(studio, 500)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502


async def test_a_studio_that_does_not_answer_in_time_is_a_failed_check(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    studio.request.side_effect = TimeoutError()

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502
    assert await get_author_accounts(session) == []


async def test_a_studio_that_cannot_be_reached_is_a_failed_check(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    studio.request.side_effect = ClientConnectionError()

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502


async def test_an_answer_that_is_not_an_object_is_a_failed_check(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    studio.request.return_value.text.return_value = "[]"

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502


@pytest.mark.parametrize(
    "overrides",
    [{"email": ""}, {"email": " "}, {"email": "not-an-email"}, {"username": ""}],
    ids=["no-email", "blank-email", "malformed-email", "no-username"],
)
async def test_an_answer_without_a_usable_identity_is_a_failed_check(
    client: AsyncClient,
    session: AsyncSession,
    signing_key: rsa.RSAPrivateKey,
    studio: MagicMock,
    overrides: dict[str, Any],
) -> None:
    set_studio_answer(studio, **overrides)

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 502
    assert await get_author_accounts(session) == []


async def test_an_email_too_long_for_an_account_is_refused(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    set_studio_answer(studio, email=f"{'a' * 45}@example.com")

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 422
    assert await get_author_accounts(session) == []


async def test_a_session_the_cache_cannot_keep_is_refused_and_is_not_a_login(
    client: AsyncClient,
    signing_key: rsa.RSAPrivateKey,
    studio: MagicMock,
    audit_events: AuditEventsFetcher,
    fake_redis: FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fake_redis, "set", AsyncMock(side_effect=RedisError("down")))

    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert response.status_code == 503
    assert "access_token" not in response.json()
    assert "auth.login" not in get_event_names(await audit_events())


async def test_a_first_session_that_loses_a_race_signs_in_to_the_account_the_other_created(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    first = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))
    lost_race = AsyncMock(side_effect=IntegrityError("INSERT", {}, Exception("duplicate")))

    with (
        patch("sparkth.plugins.openedx.studio.session.get_identity_or_none", wraps=get_identity_or_none) as lookup,
        patch("sparkth.plugins.openedx.studio.session.create_author_user", lost_race),
    ):
        # The first lookup misses, as it does for the request that loses the race.
        lookup.side_effect = [None, DEFAULT]
        second = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key)))

    assert second.status_code == 200
    assert second.json()["user"]["id"] == first.json()["user"]["id"]
    assert len(await get_author_accounts(session)) == 1


@pytest.mark.parametrize("site_id", ["Edly Acme", "edly\u0000acme", ""])
async def test_a_site_id_that_is_not_a_slug_is_rejected_at_the_boundary(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock, site_id: str
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key), site_id=site_id))

    assert response.status_code == 422
    studio.request.assert_not_called()


async def test_a_refusal_never_repeats_the_author_token(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock
) -> None:
    set_studio_answer(studio, 403)
    token = sign_author_token(signing_key)

    response = await client.post(SESSION_URL, json=get_body(token))

    assert token not in response.text


@pytest.mark.parametrize("course_key", ["BIO101", "course-v1:Acme+BIO101", "course-v1:Acme+BIO101+2027/../x"])
async def test_a_malformed_course_key_is_rejected_at_the_boundary(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey, studio: MagicMock, course_key: str
) -> None:
    response = await client.post(SESSION_URL, json=get_body(sign_author_token(signing_key), course_key=course_key))

    assert response.status_code == 422
    studio.request.assert_not_called()


async def test_the_site_origin_may_call_the_route_from_the_browser(client: AsyncClient) -> None:
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}

    trusted = await client.options(SESSION_URL, headers={"Origin": STUDIO_ORIGIN, **preflight})
    other = await client.options(SESSION_URL, headers={"Origin": "https://evil.example", **preflight})

    assert trusted.status_code == 200
    assert trusted.headers["access-control-allow-origin"] == STUDIO_ORIGIN
    assert "access-control-allow-origin" not in other.headers
