"""Shared fixtures for Slack plugin tests."""

import os

# Slack OAuth credentials default to "" in core config, so they are optional for
# app boot. Set test values before importing app modules so settings-reading
# tests see them. This env is plugin-local — it stays out of the shared
# sparkth.lib.testing module.
os.environ.setdefault("SLACK_CLIENT_ID", "test-slack-client-id")
os.environ.setdefault("SLACK_CLIENT_SECRET", "test-slack-client-secret")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-slack-signing-secret")
os.environ.setdefault("SLACK_REDIRECT_URI", "http://localhost:7727/api/v1/slack/callback")

import hashlib
import hmac
import time
from collections.abc import AsyncGenerator, Generator
from typing import Any, cast
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_request_user, get_current_user
from sparkth.lib.models import User
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import grant_permission_at_scope
from sparkth.main import app
from sparkth.plugins.slack.config import SlackSettings
from sparkth.plugins.slack.constants import SLACK_PLUGIN_NAME
from sparkth.plugins.slack.models import SlackWorkspace
from sparkth.plugins.slack.service import encrypt_token


def make_slack_signature(secret: str, timestamp: str, body: bytes) -> str:
    """Return the Slack v0 request signature for ``body`` at ``timestamp``."""
    base = f"v0:{timestamp}:{body.decode()}"
    return "v0=" + hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest()


def signed_event_headers(secret: str, body: bytes) -> dict[str, str]:
    """Return JSON headers carrying a current timestamp and a valid signature for ``body``."""
    timestamp = str(int(time.time()))
    return {
        "Content-Type": "application/json",
        "X-Slack-Request-Timestamp": timestamp,
        "X-Slack-Signature": make_slack_signature(secret, timestamp, body),
    }


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Generator[None, None, None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def workspace_connect_holder(session: AsyncSession, default_user_roles: object) -> None:
    """Give user 1 the default roles and ``slack.workspace.connect`` at the Slack plugin."""
    await grant_permission_at_scope(session, 1, "slack.workspace.connect", PLUGIN, SLACK_PLUGIN_NAME)
    await session.commit()


@pytest.fixture
def client(client: AsyncClient, workspace_connect_holder: None) -> AsyncClient:
    """Seeds user 1's roles and workspace-connect grant for every test that makes a request."""
    return client


@pytest.fixture
async def test_user(session: AsyncSession) -> User:
    user = User(
        name="Slack Test User",
        username="slackuser",
        email="slack@example.com",
        hashed_password="fakehashedpassword",
    )
    session.add(user)
    # Commit (not just flush) so handlers running on their own engine-backed session
    # see the seeded row and don't roll it back when their session_scope closes.
    await session.commit()
    await session.refresh(user)
    return user


@pytest.fixture
async def test_workspace(session: AsyncSession, test_user: User) -> SlackWorkspace:
    workspace = SlackWorkspace(
        user_id=cast(int, test_user.id),
        team_id="T123ABC",
        team_name="Test Workspace",
        bot_token_encrypted=encrypt_token("xoxb-fake-bot-token"),
        bot_user_id="U_BOT_ID",
        is_active=True,
    )
    session.add(workspace)
    await session.commit()
    await session.refresh(workspace)
    return workspace


@pytest.fixture
def mock_slack_credentials() -> Generator[None, None, None]:
    fake = SlackSettings(
        client_id="fake_client_id",
        client_secret="fake_client_secret",
        redirect_uri="http://localhost/callback",
        signing_secret="fake_signing_secret",
    )
    with patch(
        "sparkth.plugins.slack.routes.oauth.get_slack_credentials",
        return_value=fake,
    ):
        yield


@pytest.fixture
async def slack_client(
    session: AsyncSession,
    workspace_connect_holder: None,
    test_user: User,
    mock_slack_credentials: Any,
) -> AsyncGenerator[AsyncClient, None]:
    # No get_async_session override: handlers open their own engine-backed session on
    # the same in-memory StaticPool DB as the `session` fixture. Only auth is faked.
    async def get_user_override() -> User:
        bind_request_user(test_user)
        return test_user

    app.dependency_overrides[get_current_user] = get_user_override

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.pop(get_current_user, None)
