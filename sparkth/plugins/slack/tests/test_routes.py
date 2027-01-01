"""Integration tests for Slack OAuth routes."""

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from httpx import ASGITransport, AsyncClient, Response
from itsdangerous import SignatureExpired
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import locale_context
from sparkth.lib.models import User
from sparkth.lib.testing import AddTranslation, AuditEventsFetcher, make_user, restrict_plugin_use
from sparkth.main import app
from sparkth.plugins.slack.config import SlackConfig
from sparkth.plugins.slack.constants import (
    AI_KEY_UNAVAILABLE_MESSAGE,
    NO_AI_KEY_MESSAGE,
    PLUGIN_DISABLED_MESSAGE,
    SLACK_PLUGIN_NAME,
    SYNTHESIS_SYSTEM_PROMPT,
)
from sparkth.plugins.slack.enums import ConnectionEventType, ResponseType
from sparkth.plugins.slack.models import (
    BotResponseLog,
    SlackConnectionLog,
    SlackWorkspace,
)
from sparkth.plugins.slack.oauth import generate_state
from sparkth.plugins.slack.routes import _dispatch_event
from sparkth.plugins.slack.service import WorkspaceService
from sparkth.plugins.slack.tests.conftest import signed_event_headers

pytestmark = pytest.mark.usefixtures("default_user_roles")

SIGNING_SECRET = "test-signing-secret"


@pytest.fixture
async def workspace_connected_by_another_user(session: AsyncSession, test_user: User) -> SlackWorkspace:
    other_user = await make_user(session, "otheruser")
    workspace = SlackWorkspace(
        user_id=cast(int, other_user.id),
        team_id="T_OTHER",
        team_name="Other Workspace",
        bot_token_encrypted="enc",
        bot_user_id="U_OTHER_BOT",
    )
    session.add(workspace)
    await session.commit()
    await session.refresh(workspace)
    return workspace


class TestGetAuthorizationUrl:
    @pytest.mark.asyncio
    async def test_returns_slack_install_url(self, slack_client: AsyncClient) -> None:
        response = await slack_client.get("/api/v1/slack/oauth/authorize")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "url" in data
        assert "slack.com" in data["url"]
        assert "client_id=fake_client_id" in data["url"]


class TestConnectionStatus:
    @pytest.mark.asyncio
    async def test_not_connected(self, slack_client: AsyncClient) -> None:
        response = await slack_client.get("/api/v1/slack/oauth/status")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["connected"] is False

    @pytest.mark.asyncio
    async def test_connected(self, slack_client: AsyncClient, test_workspace: SlackWorkspace) -> None:
        response = await slack_client.get("/api/v1/slack/oauth/status")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["connected"] is True
        assert data["team_name"] == "Test Workspace"
        assert data["team_id"] == "T123ABC"

    @pytest.mark.asyncio
    async def test_connected_for_a_user_who_did_not_connect_it(
        self, slack_client: AsyncClient, workspace_connected_by_another_user: SlackWorkspace
    ) -> None:
        response = await slack_client.get("/api/v1/slack/oauth/status")

        assert response.json()["connected"] is True
        assert response.json()["team_id"] == "T_OTHER"


class TestDisconnect:
    @pytest.mark.asyncio
    async def test_not_connected_returns_404(self, slack_client: AsyncClient) -> None:
        response = await slack_client.delete("/api/v1/slack/oauth/disconnect")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.asyncio
    async def test_disconnects_successfully(
        self, slack_client: AsyncClient, test_workspace: SlackWorkspace, session: AsyncSession
    ) -> None:
        response = await slack_client.delete("/api/v1/slack/oauth/disconnect")

        assert response.status_code == status.HTTP_200_OK
        assert "disconnected" in response.json()["detail"]

        await session.refresh(test_workspace)
        assert not test_workspace.is_active

    @pytest.mark.asyncio
    async def test_disconnects_a_workspace_another_user_connected(
        self, slack_client: AsyncClient, workspace_connected_by_another_user: SlackWorkspace, session: AsyncSession
    ) -> None:
        response = await slack_client.delete("/api/v1/slack/oauth/disconnect")

        assert response.status_code == status.HTTP_200_OK
        await session.refresh(workspace_connected_by_another_user)
        assert not workspace_connected_by_another_user.is_active


class TestOAuthCallback:
    @pytest.mark.asyncio
    async def test_valid_callback_saves_workspace_and_redirects(
        self, slack_client: AsyncClient, test_user: object
    ) -> None:
        fake_token_data = {
            "ok": True,
            "access_token": "xoxb-new-token",
            "bot_user_id": "U_NEW_BOT",
            "team": {"id": "T_NEW", "name": "New Team"},
        }
        state = generate_state(user_id=cast(int, getattr(test_user, "id")))

        with patch(
            "sparkth.plugins.slack.routes.oauth.exchange_code_for_tokens",
            new_callable=AsyncMock,
            return_value=fake_token_data,
        ):
            response = await slack_client.get(
                "/api/v1/slack/oauth/callback",
                params={"code": "valid_code", "state": state},
                follow_redirects=False,
            )

        assert response.status_code == status.HTTP_307_TEMPORARY_REDIRECT
        assert "/dashboard/slack?connected=true" in response.headers["location"]

    @pytest.mark.asyncio
    async def test_expired_state_returns_400(self, slack_client: AsyncClient) -> None:
        with patch(
            "sparkth.plugins.slack.routes.oauth.decode_state",
            side_effect=SignatureExpired("expired"),
        ):
            response = await slack_client.get(
                "/api/v1/slack/oauth/callback",
                params={"code": "code", "state": "expired_state"},
            )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "expired" in response.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_slack_api_error_returns_400(self, slack_client: AsyncClient, test_user: object) -> None:
        state = generate_state(user_id=cast(int, getattr(test_user, "id")))

        with patch(
            "sparkth.plugins.slack.routes.oauth.exchange_code_for_tokens",
            new_callable=AsyncMock,
            side_effect=ValueError("invalid_code"),
        ):
            response = await slack_client.get(
                "/api/v1/slack/oauth/callback",
                params={"code": "bad_code", "state": state},
            )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.asyncio
    async def test_callback_returns_409_while_a_workspace_is_connected(
        self, slack_client: AsyncClient, test_user: User, test_workspace: SlackWorkspace
    ) -> None:
        fake_token_data = {
            "ok": True,
            "access_token": "xoxb-tok",
            "bot_user_id": "U_BOT",
            "team": {"id": "T_SECOND", "name": "Second Team"},
        }

        with patch(
            "sparkth.plugins.slack.routes.oauth.exchange_code_for_tokens",
            new_callable=AsyncMock,
            return_value=fake_token_data,
        ):
            response = await slack_client.get(
                "/api/v1/slack/oauth/callback",
                params={"code": "code", "state": generate_state(user_id=cast(int, test_user.id))},
            )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == (
            "A Slack workspace is already connected. Disconnect it first before connecting a new one."
        )


class TestSlackEvents:
    @pytest.mark.asyncio
    async def test_url_verification_returns_challenge(self, slack_client: AsyncClient) -> None:
        payload = {"type": "url_verification", "challenge": "3eZbrw1aBm"}
        body = json.dumps(payload).encode()
        with patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings:
            mock_settings.return_value.signing_secret = SIGNING_SECRET
            response = await slack_client.post(
                "/api/v1/slack/events",
                content=body,
                headers=signed_event_headers(SIGNING_SECRET, body),
            )
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["challenge"] == "3eZbrw1aBm"

    @pytest.mark.asyncio
    async def test_bad_signature_returns_403(self, slack_client: AsyncClient) -> None:
        with patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings:
            mock_settings.return_value.signing_secret = "real_secret"

            response = await slack_client.post(
                "/api/v1/slack/events",
                json={"type": "event_callback"},
                headers={
                    "X-Slack-Request-Timestamp": str(int(time.time())),
                    "X-Slack-Signature": "v0=badsignature",
                },
            )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.asyncio
    async def test_event_callback_unknown_team_returns_ok(self, slack_client: AsyncClient) -> None:
        payload = {
            "type": "event_callback",
            "team_id": "T_UNKNOWN",
            "event": {"type": "app_mention", "text": "<@BOT> hi", "user": "U1", "channel": "C1"},
        }
        body = json.dumps(payload).encode()
        with patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings:
            mock_settings.return_value.signing_secret = SIGNING_SECRET
            response = await slack_client.post(
                "/api/v1/slack/events",
                content=body,
                headers=signed_event_headers(SIGNING_SECRET, body),
            )
        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"ok": "true"}

    @pytest.mark.asyncio
    async def test_event_callback_dispatches_background_task(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        payload = {
            "type": "event_callback",
            "team_id": test_workspace.team_id,
            "event": {
                "type": "app_mention",
                "text": f"<@{test_workspace.bot_user_id}> what is a loop?",
                "user": "U_STUDENT",
                "channel": "C_CHANNEL",
                "ts": "1234567890.000001",
            },
        }
        body = json.dumps(payload).encode()
        with (
            patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings,
            patch("sparkth.plugins.slack.routes._dispatch_event", new_callable=AsyncMock) as mock_dispatch,
        ):
            mock_settings.return_value.signing_secret = SIGNING_SECRET
            response = await slack_client.post(
                "/api/v1/slack/events",
                content=body,
                headers=signed_event_headers(SIGNING_SECRET, body),
            )

        assert response.status_code == status.HTTP_200_OK
        mock_dispatch.assert_called_once()
        kwargs = mock_dispatch.call_args.kwargs
        assert kwargs["workspace_id"] == test_workspace.id
        assert kwargs["user_id"] == test_workspace.user_id
        assert kwargs["event"]["type"] == "app_mention"
        assert "what is a loop?" in kwargs["event"]["text"]


def _app_mention_body(team_id: str) -> bytes:
    payload = {
        "type": "event_callback",
        "team_id": team_id,
        "event": {"type": "app_mention", "text": "<@BOT> hi", "user": "U1", "channel": "C1", "ts": "1.1"},
    }
    return json.dumps(payload).encode()


async def _post_event_with_empty_secret(
    slack_client: AsyncClient, body: bytes, headers: dict[str, str]
) -> tuple[Response, AsyncMock]:
    with (
        patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings,
        patch("sparkth.plugins.slack.routes._dispatch_event", new_callable=AsyncMock) as mock_dispatch,
    ):
        mock_settings.return_value.signing_secret = ""
        response = await slack_client.post("/api/v1/slack/events", content=body, headers=headers)
    return response, mock_dispatch


class TestSlackEventsEmptySecret:
    @pytest.mark.asyncio
    async def test_empty_secret_rejects_signature_made_with_empty_key(
        self, slack_client: AsyncClient, test_workspace: SlackWorkspace
    ) -> None:
        body = _app_mention_body(test_workspace.team_id)
        response, mock_dispatch = await _post_event_with_empty_secret(
            slack_client, body, signed_event_headers("", body)
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        mock_dispatch.assert_not_called()

    @pytest.mark.asyncio
    async def test_empty_secret_rejects_unsigned_event(
        self, slack_client: AsyncClient, test_workspace: SlackWorkspace
    ) -> None:
        body = _app_mention_body(test_workspace.team_id)
        response, mock_dispatch = await _post_event_with_empty_secret(
            slack_client, body, {"Content-Type": "application/json"}
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": "Slack signature verification failed."}
        mock_dispatch.assert_not_called()

    @pytest.mark.asyncio
    async def test_empty_secret_rejects_url_verification(self, slack_client: AsyncClient) -> None:
        body = json.dumps({"type": "url_verification", "challenge": "3eZbrw1aBm"}).encode()
        response, _ = await _post_event_with_empty_secret(slack_client, body, signed_event_headers("", body))
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "challenge" not in response.json()

    @pytest.mark.asyncio
    async def test_empty_secret_rejects_before_parsing_body(self, slack_client: AsyncClient) -> None:
        body = b"not json"
        response, _ = await _post_event_with_empty_secret(slack_client, body, signed_event_headers("", body))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.asyncio
    async def test_empty_secret_logs_an_error(
        self, slack_client: AsyncClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        body = b"not json"
        with caplog.at_level(logging.ERROR, logger="sparkth.plugins.slack.client"):
            await _post_event_with_empty_secret(slack_client, body, signed_event_headers("", body))
        assert any(
            record.levelno == logging.ERROR and "SLACK_SIGNING_SECRET" in record.getMessage()
            for record in caplog.records
        )


class TestDispatchEventGreeting:
    @pytest.mark.asyncio
    async def test_greeting_skips_rag_and_posts_greeting_message(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        payload = {
            "type": "event_callback",
            "team_id": test_workspace.team_id,
            "event": {
                "type": "app_mention",
                "text": f"<@{test_workspace.bot_user_id}> hi",
                "user": "U_STUDENT",
                "channel": "C_CHANNEL",
                "ts": "1234567890.000001",
            },
        }
        body = json.dumps(payload).encode()
        with (
            patch("sparkth.plugins.slack.routes.get_slack_settings") as mock_settings,
            patch("sparkth.plugins.slack.routes._dispatch_event", new_callable=AsyncMock) as mock_dispatch,
        ):
            mock_settings.return_value.signing_secret = SIGNING_SECRET
            response = await slack_client.post(
                "/api/v1/slack/events",
                content=body,
                headers=signed_event_headers(SIGNING_SECRET, body),
            )

        assert response.status_code == status.HTTP_200_OK
        mock_dispatch.assert_called_once()
        kwargs = mock_dispatch.call_args.kwargs
        assert "hi" in kwargs["event"]["text"]


class TestGetLogs:
    @pytest.mark.asyncio
    async def test_no_workspace_returns_404(self, slack_client: AsyncClient) -> None:
        response = await slack_client.get("/api/v1/slack/logs")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.asyncio
    async def test_returns_empty_logs(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        response = await slack_client.get("/api/v1/slack/logs")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0
        assert data["next_cursor"] is None

    @pytest.mark.asyncio
    async def test_message_item_has_correct_shape(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        log = BotResponseLog(
            workspace_id=test_workspace.id,  # type: ignore[arg-type]
            slack_channel="C1",
            slack_user="U1",
            slack_ts="1234.0001",
            question="what is a loop?",
            answer="A loop repeats code.",
            rag_matched=True,
            response_type=ResponseType.RAG_MATCH,
            slack_user_name="alice",
            slack_channel_name="general",
        )
        session.add(log)
        await session.commit()

        response = await slack_client.get("/api/v1/slack/logs")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["type"] == "message"
        assert item["question"] == "what is a loop?"
        assert item["rag_matched"] is True
        assert item["response_type"] == "rag_match"
        assert item["slack_user_name"] == "alice"
        assert item["slack_channel_name"] == "general"

    @pytest.mark.asyncio
    async def test_connection_item_appears_in_stream(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        session.add(
            SlackConnectionLog(
                workspace_id=test_workspace.id,  # type: ignore[arg-type]
                event_type=ConnectionEventType.CONNECTED,
                team_name="Test Workspace",
            )
        )
        await session.commit()

        response = await slack_client.get("/api/v1/slack/logs")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["type"] == "connection"
        assert item["event_type"] == "connected"
        assert item["team_name"] == "Test Workspace"

    @pytest.mark.asyncio
    async def test_merged_stream_sorted_newest_first(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        base = datetime.now(timezone.utc)

        msg_log = BotResponseLog(
            workspace_id=test_workspace.id,  # type: ignore[arg-type]
            slack_channel="C1",
            slack_user="U1",
            slack_ts="100.0",
            question="q1",
            answer="a1",
            rag_matched=False,
            response_type=ResponseType.FALLBACK,
            created_at=base - timedelta(seconds=1),
        )
        session.add(msg_log)
        await session.commit()

        conn_log = SlackConnectionLog(
            workspace_id=test_workspace.id,  # type: ignore[arg-type]
            event_type=ConnectionEventType.CONNECTED,
            team_name="Test Workspace",
            created_at=base,
        )
        session.add(conn_log)
        await session.commit()

        response = await slack_client.get("/api/v1/slack/logs")
        data = response.json()
        assert data["total"] == 2
        assert data["items"][0]["type"] == "connection"
        assert data["items"][1]["type"] == "message"

    @pytest.mark.asyncio
    async def test_next_cursor_is_iso_timestamp(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        base = datetime.now(timezone.utc)

        for i in range(3):
            session.add(
                BotResponseLog(
                    workspace_id=test_workspace.id,  # type: ignore[arg-type]
                    slack_channel="C1",
                    slack_user="U1",
                    slack_ts=f"100{i}.0",
                    question=f"q{i}",
                    answer=f"a{i}",
                    rag_matched=False,
                    response_type=ResponseType.FALLBACK,
                    created_at=base - timedelta(seconds=2 - i),
                )
            )
            await session.commit()

        response = await slack_client.get("/api/v1/slack/logs?limit=2")
        data = response.json()
        assert data["has_more"] is True
        cursor = data["next_cursor"]
        assert isinstance(cursor, str)
        ts_part, id_part, type_part = cursor.split("|")
        datetime.fromisoformat(ts_part)
        assert int(id_part) == data["items"][-1]["id"]
        assert type_part == data["items"][-1]["type"]

    @pytest.mark.asyncio
    async def test_timestamp_cursor_returns_older_entries(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        base = datetime.now(timezone.utc)

        ids = []
        for i in range(3):
            log = BotResponseLog(
                workspace_id=test_workspace.id,  # type: ignore[arg-type]
                slack_channel="C1",
                slack_user="U1",
                slack_ts=f"100{i}.0",
                question=f"q{i}",
                answer=f"a{i}",
                rag_matched=False,
                response_type=ResponseType.FALLBACK,
                created_at=base - timedelta(seconds=2 - i),
            )
            session.add(log)
            await session.commit()
            await session.refresh(log)
            ids.append(log.id)

        first = await slack_client.get("/api/v1/slack/logs?limit=2")
        first_data = first.json()
        assert len(first_data["items"]) == 2
        assert first_data["has_more"] is True
        cursor = first_data["next_cursor"]

        second = await slack_client.get(f"/api/v1/slack/logs?cursor={cursor}&limit=10")
        second_data = second.json()
        assert len(second_data["items"]) == 1
        assert second_data["items"][0]["id"] == ids[0]
        assert second_data["has_more"] is False

    @pytest.mark.asyncio
    async def test_since_id_returns_only_message_items(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        base = datetime.now(timezone.utc)

        old_log = BotResponseLog(
            workspace_id=test_workspace.id,  # type: ignore[arg-type]
            slack_channel="C1",
            slack_user="U1",
            slack_ts="100.0",
            question="old question",
            answer="old answer",
            rag_matched=False,
            response_type=ResponseType.FALLBACK,
            created_at=base - timedelta(seconds=2),
        )
        session.add(old_log)
        await session.commit()
        await session.refresh(old_log)
        since = old_log.id

        session.add(
            SlackConnectionLog(
                workspace_id=test_workspace.id,  # type: ignore[arg-type]
                event_type=ConnectionEventType.CONNECTED,
                team_name="Test Workspace",
                created_at=base - timedelta(seconds=1),
            )
        )
        await session.commit()

        new_log = BotResponseLog(
            workspace_id=test_workspace.id,  # type: ignore[arg-type]
            slack_channel="C1",
            slack_user="U1",
            slack_ts="200.0",
            question="new question",
            answer="new answer",
            rag_matched=True,
            response_type=ResponseType.RAG_MATCH,
            created_at=base,
        )
        session.add(new_log)
        await session.commit()

        response = await slack_client.get(f"/api/v1/slack/logs?since_id={since}&limit=10")
        data = response.json()
        assert all(item["type"] == "message" for item in data["items"])
        questions = [item["question"] for item in data["items"]]
        assert questions == ["new question"]

    @pytest.mark.asyncio
    async def test_malformed_cursor_returns_400(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        response = await slack_client.get("/api/v1/slack/logs?cursor=not-a-timestamp")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.asyncio
    async def test_cursor_and_since_id_together_returns_400(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        response = await slack_client.get("/api/v1/slack/logs?cursor=2026-01-01T00:00:00&since_id=3")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.asyncio
    async def test_limit_bounds_enforced(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
    ) -> None:
        response = await slack_client.get("/api/v1/slack/logs?limit=0")
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def _make_plugin_svc(preference: MagicMock | None) -> AsyncMock:
    """Return a PluginService mock whose get_preference_map returns the given plugin (or {})."""
    instance = AsyncMock()
    instance.get_preference_map.return_value = {SLACK_PLUGIN_NAME: preference} if preference else {}
    return instance


def _make_slack_client_mock() -> AsyncMock:
    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.post_message = AsyncMock(return_value={"ts": "9999.0000"})
    # _resolve_names runs for real against this mock; return real (None) names so the
    # BotResponseLog row persists on the real session.
    client.get_user_display_name = AsyncMock(return_value=None)
    client.get_channel_name = AsyncMock(return_value=None)
    return client


@pytest.mark.usefixtures("test_user")
class TestDispatchEvent:
    """Unit tests for _dispatch_event — the DB runs for real; external calls are mocked.

    These call _dispatch_event directly (not over HTTP), so they don't use the
    ``slack_client`` fixture's auth override; PluginService is mocked to supply the
    plugin row, and the real session_scope persists the BotResponseLog.
    """

    @pytest.mark.asyncio
    async def test_posts_not_configured_message_when_plugin_missing(self) -> None:
        """No preference row → post informative Slack message, do not process."""
        event = {"type": "app_mention", "text": "<@BOT> hi", "channel": "C1", "user": "U1", "ts": "1.0"}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(None)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert "hasn't been set up" in kwargs["text"]

    @pytest.mark.asyncio
    async def test_posts_disabled_message_when_plugin_disabled(self) -> None:
        """Plugin exists but enabled=False → post informative Slack message, do not process."""
        event = {"type": "app_mention", "text": "<@BOT> hi", "channel": "C1", "user": "U1", "ts": "1.0"}
        preference = MagicMock()
        preference.enabled = False
        preference.config = {"bot_name": "TA Bot"}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert "disabled" in kwargs["text"]

    @pytest.mark.asyncio
    async def test_posts_incomplete_config_message_when_config_empty(self) -> None:
        """Plugin enabled but config is empty → post informative message, do not process."""
        event = {"type": "app_mention", "text": "<@BOT> hi", "channel": "C1", "user": "U1", "ts": "1.0"}
        preference = MagicMock()
        preference.enabled = True
        preference.config = {}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert "incomplete" in kwargs["text"]

    @pytest.mark.asyncio
    async def test_greeting_posts_greeting_message(self) -> None:
        """is_greeting=True → posts greeting_message from config, rag_matched=False."""
        event = {"type": "app_mention", "text": "<@BOT> hello", "channel": "C1", "user": "U1", "ts": "1.0"}
        preference = MagicMock()
        preference.enabled = True
        preference.config = {"greeting_message": "Hey there, student!"}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert kwargs["text"] == "Hey there, student!"

    @pytest.mark.asyncio
    async def test_question_posts_rag_answer(self) -> None:
        """Non-greeting question → calls answer_question, posts its result."""
        event = {
            "type": "app_mention",
            "text": "<@BOT> what is a loop?",
            "channel": "C1",
            "user": "U1",
            "ts": "1.0",
        }
        preference = MagicMock()
        preference.enabled = True
        preference.config = {"fallback_message": "No answer found.", "llm_config_id": 1}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)
        mock_llm_provider = MagicMock()
        mock_llm_provider.create_llm = MagicMock(return_value=MagicMock())

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
            patch(
                "sparkth.plugins.slack.routes._build_llm_provider",
                new_callable=AsyncMock,
                return_value=mock_llm_provider,
            ),
            patch(
                "sparkth.plugins.slack.routes.answer_question",
                new_callable=AsyncMock,
                return_value=("A loop repeats code.", ResponseType.RAG_MATCH),
            ),
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert kwargs["text"] == "A loop repeats code."

    @pytest.mark.asyncio
    async def test_question_returns_no_ai_key_message_when_no_llm_config_id(self) -> None:
        """No llm_config_id configured → reply is NO_AI_KEY_MESSAGE, answer_question is NOT called."""
        event = {
            "type": "app_mention",
            "text": "<@BOT> what is recursion?",
            "channel": "C1",
            "user": "U1",
            "ts": "1.0",
        }
        preference = MagicMock()
        preference.enabled = True
        preference.config = {"fallback_message": "Bot temporarily unavailable."}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
            patch(
                "sparkth.plugins.slack.routes.answer_question",
                new_callable=AsyncMock,
            ) as mock_answer,
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert kwargs["text"] == str(NO_AI_KEY_MESSAGE)
        mock_answer.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_question_returns_ai_key_unavailable_when_build_llm_provider_fails(self) -> None:
        """_build_llm_provider returns None (key unresolvable) → reply is AI_KEY_UNAVAILABLE_MESSAGE."""
        event = {
            "type": "app_mention",
            "text": "<@BOT> what is recursion?",
            "channel": "C1",
            "user": "U1",
            "ts": "1.0",
        }
        preference = MagicMock()
        preference.enabled = True
        preference.config = {"fallback_message": "Bot misconfigured.", "llm_config_id": 99}
        slack_client = _make_slack_client_mock()
        mock_plugin_svc = _make_plugin_svc(preference)

        with (
            patch("sparkth.plugins.slack.routes.PluginService", return_value=mock_plugin_svc),
            patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
            patch("sparkth.plugins.slack.routes.SlackClient", return_value=slack_client),
            patch("sparkth.plugins.slack.routes._build_llm_provider", new_callable=AsyncMock, return_value=None),
            patch(
                "sparkth.plugins.slack.routes.answer_question",
                new_callable=AsyncMock,
            ) as mock_answer,
        ):
            await _dispatch_event(workspace_id=1, user_id=1, bot_token_encrypted="enc", bot_user_id="BOT", event=event)

        slack_client.post_message.assert_awaited_once()
        _, kwargs = slack_client.post_message.call_args
        assert kwargs["text"] == str(AI_KEY_UNAVAILABLE_MESSAGE)
        mock_answer.assert_not_awaited()


class TestRagSources:
    @pytest.mark.asyncio
    async def test_returns_empty_list_when_user_has_no_sources(
        self,
        slack_client: AsyncClient,
        test_user: User,
    ) -> None:
        with patch(
            "sparkth.plugins.slack.routes.list_ready_documents",
            new_callable=AsyncMock,
            return_value=[],
        ):
            response = await slack_client.get("/api/v1/slack/rag/sources")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data == {"sources": []}

    @pytest.mark.asyncio
    async def test_returns_distinct_sources_for_user(
        self,
        slack_client: AsyncClient,
        test_user: User,
    ) -> None:
        first = MagicMock()
        first.name = "doc_a"
        second = MagicMock()
        second.name = "doc_b"

        with patch(
            "sparkth.plugins.slack.routes.list_ready_documents",
            new_callable=AsyncMock,
            return_value=[first, second],
        ):
            response = await slack_client.get("/api/v1/slack/rag/sources")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert sorted(data["sources"]) == ["doc_a", "doc_b"]

    @pytest.mark.asyncio
    async def test_requires_authentication(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            response = await ac.get("/api/v1/slack/rag/sources")
            assert response.status_code in (
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_403_FORBIDDEN,
            )


@pytest.mark.asyncio
@pytest.mark.usefixtures("test_user")
async def test_dispatch_event_passes_llm_provider_when_configured() -> None:
    """When llm_config_id is set and resolves successfully, llm_provider is passed."""
    config = SlackConfig(llm_config_id=7)
    event = {
        "type": "app_mention",
        "text": "<@BOT> what is recursion?",
        "channel": "C123",
        "user": "U456",
        "ts": "1234.5678",
    }

    mock_llm_config = MagicMock()
    mock_llm_config.provider = "anthropic"
    mock_llm_config.model = "claude-haiku-4-5"

    mock_slack_client = AsyncMock()
    mock_slack_client.__aenter__ = AsyncMock(return_value=mock_slack_client)
    mock_slack_client.__aexit__ = AsyncMock(return_value=False)
    mock_slack_client.post_message = AsyncMock(return_value={"ts": "9999.0000"})
    mock_slack_client.get_user_display_name = AsyncMock(return_value=None)
    mock_slack_client.get_channel_name = AsyncMock(return_value=None)

    with (
        patch("sparkth.plugins.slack.routes.PluginService") as mock_plugin_svc,
        patch("sparkth.plugins.slack.routes.answer_question", new_callable=AsyncMock) as mock_aq,
        patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
        patch("sparkth.plugins.slack.routes.SlackClient", return_value=mock_slack_client),
        patch("sparkth.plugins.slack.routes.get_llm_service") as mock_get_llm_svc,
        patch("sparkth.plugins.slack.routes.get_provider") as mock_get_provider,
        patch("sparkth.plugins.slack.routes.get_slack_settings"),
    ):
        mock_aq.return_value = ("Synthesized answer", ResponseType.RAG_MATCH)

        # Simulate plugin config returning LLM-enabled config
        mock_plugin_instance = AsyncMock()
        mock_preference = MagicMock()
        mock_preference.enabled = True
        mock_preference.config = config.model_dump()
        mock_plugin_instance.get_preference_map.return_value = {SLACK_PLUGIN_NAME: mock_preference}
        mock_plugin_svc.return_value = mock_plugin_instance

        # Simulate get_llm_service returning a service that resolves config + decrypted key
        mock_llm_svc = AsyncMock()
        mock_llm_svc.resolve.return_value = (mock_llm_config, "sk-decrypted-key")
        mock_get_llm_svc.return_value = mock_llm_svc

        mock_provider_instance = MagicMock()
        mock_provider_instance.supports_native_structured_reply = True
        mock_get_provider.return_value = mock_provider_instance

        await _dispatch_event(
            workspace_id=1,
            user_id=1,
            bot_token_encrypted="encrypted-token",
            bot_user_id="BOT",
            event=event,
        )

        # Verify answer_question received an llm_provider
        mock_aq.assert_awaited_once()
        assert mock_aq.call_args.args[5] is mock_provider_instance
        assert mock_aq.call_args.kwargs["structured_reply_is_native"] is True

        # Verify get_provider was called with the resolved config values
        mock_get_provider.assert_called_once()
        gp_kwargs = mock_get_provider.call_args.kwargs
        assert gp_kwargs["provider_name"] == "anthropic"
        assert gp_kwargs["api_key"] == "sk-decrypted-key"
        assert gp_kwargs["model"] == "claude-haiku-4-5"
        assert gp_kwargs["system_prompt"] == SYNTHESIS_SYSTEM_PROMPT


@pytest.mark.asyncio
@pytest.mark.usefixtures("test_user")
async def test_dispatch_event_uses_model_override_when_configured() -> None:
    """When llm_model_override is set, get_provider is called with the override model."""
    config = SlackConfig(llm_config_id=7, llm_model_override="claude-haiku-4-5")
    event = {
        "type": "app_mention",
        "text": "<@BOT> what is recursion?",
        "channel": "C123",
        "user": "U456",
        "ts": "1234.5678",
    }

    mock_llm_config = MagicMock()
    mock_llm_config.provider = "anthropic"
    mock_llm_config.model = "claude-sonnet-4-6"  # the config's model — should be overridden

    mock_slack_client = AsyncMock()
    mock_slack_client.__aenter__ = AsyncMock(return_value=mock_slack_client)
    mock_slack_client.__aexit__ = AsyncMock(return_value=False)
    mock_slack_client.post_message = AsyncMock(return_value={"ts": "9999.0000"})
    mock_slack_client.get_user_display_name = AsyncMock(return_value=None)
    mock_slack_client.get_channel_name = AsyncMock(return_value=None)

    with (
        patch("sparkth.plugins.slack.routes.PluginService") as mock_plugin_svc,
        patch("sparkth.plugins.slack.routes.answer_question", new_callable=AsyncMock) as mock_aq,
        patch("sparkth.plugins.slack.routes.decrypt_token", return_value="xoxb-fake"),
        patch("sparkth.plugins.slack.routes.SlackClient", return_value=mock_slack_client),
        patch("sparkth.plugins.slack.routes.get_llm_service") as mock_get_llm_svc,
        patch("sparkth.plugins.slack.routes.get_provider") as mock_get_provider,
        patch("sparkth.plugins.slack.routes.get_slack_settings"),
    ):
        mock_aq.return_value = ("Synthesized answer", ResponseType.RAG_MATCH)

        mock_plugin_instance = AsyncMock()
        mock_preference = MagicMock()
        mock_preference.enabled = True
        mock_preference.config = config.model_dump()
        mock_plugin_instance.get_preference_map.return_value = {SLACK_PLUGIN_NAME: mock_preference}
        mock_plugin_svc.return_value = mock_plugin_instance

        mock_llm_svc = AsyncMock()
        mock_llm_svc.resolve.return_value = (mock_llm_config, "sk-decrypted-key")
        mock_get_llm_svc.return_value = mock_llm_svc

        mock_get_provider.return_value = MagicMock()

        await _dispatch_event(
            workspace_id=1,
            user_id=1,
            bot_token_encrypted="encrypted-token",
            bot_user_id="BOT",
            event=event,
        )

        mock_get_provider.assert_called_once()
        gp_kwargs = mock_get_provider.call_args.kwargs
        assert gp_kwargs["model"] == "claude-haiku-4-5", "Expected llm_model_override to override the LLMConfig's model"


@pytest.mark.usefixtures("test_user")
class TestDispatchEventLogging:
    """Test that _dispatch_event persists a BotResponseLog for every bot reply path."""

    @staticmethod
    async def _logs(session: AsyncSession) -> list[BotResponseLog]:
        session.expire_all()
        return list((await session.exec(select(BotResponseLog))).all())

    @pytest.mark.asyncio
    async def test_plugin_not_configured_logs_plugin_disabled(self, session: AsyncSession) -> None:
        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message",
                new_callable=AsyncMock,
                return_value="111.0",
            ),
            patch(
                "sparkth.plugins.slack.routes._resolve_names",
                new_callable=AsyncMock,
                return_value=(None, None),
            ),
        ):
            await _dispatch_event(
                workspace_id=1,
                user_id=1,
                bot_token_encrypted="enc",
                bot_user_id="U_BOT",
                event={"text": "<@U_BOT> hi", "user": "U1", "channel": "C1", "ts": "1.0"},
            )

        logs = await self._logs(session)
        assert len(logs) == 1
        assert logs[0].response_type == ResponseType.PLUGIN_DISABLED

    @pytest.mark.asyncio
    async def test_plugin_disabled_logs_plugin_disabled(self, session: AsyncSession) -> None:
        plugin = MagicMock()
        plugin.enabled = False
        plugin.config = {"fallback_message": "Bot is disabled"}

        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message",
                new_callable=AsyncMock,
                return_value="111.0",
            ),
            patch(
                "sparkth.plugins.slack.routes._resolve_names",
                new_callable=AsyncMock,
                return_value=(None, None),
            ),
        ):
            await _dispatch_event(
                workspace_id=1,
                user_id=1,
                bot_token_encrypted="enc",
                bot_user_id="U_BOT",
                event={"text": "<@U_BOT> hello", "user": "U1", "channel": "C1", "ts": "1.0"},
            )

        logs = await self._logs(session)
        assert len(logs) == 1
        assert logs[0].response_type == ResponseType.PLUGIN_DISABLED

    @pytest.mark.asyncio
    async def test_config_incomplete_logs_config_incomplete(self, session: AsyncSession) -> None:
        plugin = MagicMock()
        plugin.enabled = True
        plugin.config = None

        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message",
                new_callable=AsyncMock,
                return_value="111.0",
            ),
            patch(
                "sparkth.plugins.slack.routes._resolve_names",
                new_callable=AsyncMock,
                return_value=(None, None),
            ),
        ):
            await _dispatch_event(
                workspace_id=1,
                user_id=1,
                bot_token_encrypted="enc",
                bot_user_id="U_BOT",
                event={"text": "<@U_BOT> hello", "user": "U1", "channel": "C1", "ts": "1.0"},
            )

        logs = await self._logs(session)
        assert len(logs) == 1
        assert logs[0].response_type == ResponseType.CONFIG_INCOMPLETE

    @pytest.mark.asyncio
    async def test_greeting_logs_with_resolved_names(self, session: AsyncSession) -> None:
        plugin = MagicMock()
        plugin.enabled = True
        plugin.config = {
            "fallback_message": "I don't know",
            "greeting_message": "Hello! I am the TA Bot.",
        }

        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message",
                new_callable=AsyncMock,
                return_value="111.0",
            ),
            patch(
                "sparkth.plugins.slack.routes._resolve_names",
                new_callable=AsyncMock,
                return_value=("alice", "general"),
            ),
            patch("sparkth.plugins.slack.routes.is_greeting", return_value=True),
        ):
            await _dispatch_event(
                workspace_id=1,
                user_id=1,
                bot_token_encrypted="enc",
                bot_user_id="U_BOT",
                event={"text": "<@U_BOT> hi there", "user": "U1", "channel": "C1", "ts": "1.0"},
            )

        logs = await self._logs(session)
        assert len(logs) == 1
        assert logs[0].response_type == ResponseType.GREETING
        assert [log.rag_matched for log in logs] == [False]
        assert logs[0].slack_user_name == "alice"
        assert logs[0].slack_channel_name == "general"

    @pytest.mark.asyncio
    async def test_post_failure_means_no_log_created(self, session: AsyncSession) -> None:
        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message",
                new_callable=AsyncMock,
                return_value=None,
            ),
            patch(
                "sparkth.plugins.slack.routes._resolve_names",
                new_callable=AsyncMock,
                return_value=(None, None),
            ),
        ):
            await _dispatch_event(
                workspace_id=1,
                user_id=1,
                bot_token_encrypted="enc",
                bot_user_id="U_BOT",
                event={"text": "<@U_BOT> hi", "user": "U1", "channel": "C1", "ts": "1.0"},
            )

        assert await self._logs(session) == []

    @pytest.mark.asyncio
    async def test_dispatch_refuses_when_the_connecting_user_lacks_plugin_use(
        self, session: AsyncSession, audit_events: AuditEventsFetcher
    ) -> None:
        await restrict_plugin_use(session, None)
        plugin = MagicMock(enabled=True, config={"llm_config_id": 1})

        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
            ),
            patch(
                "sparkth.plugins.slack.routes._post_slack_message", new_callable=AsyncMock, return_value="1.1"
            ) as post,
            patch("sparkth.plugins.slack.routes._resolve_names", new_callable=AsyncMock, return_value=(None, None)),
            patch("sparkth.plugins.slack.routes.answer_question", new_callable=AsyncMock) as answer,
        ):
            await _dispatch_event(
                1, 1, "enc", "U_BOT", {"text": "<@U_BOT> what is a loop?", "user": "U1", "channel": "C1", "ts": "1.0"}
            )

        answer.assert_not_awaited()
        assert post.call_args.args[2] == str(PLUGIN_DISABLED_MESSAGE)
        logs = await self._logs(session)
        assert [log.response_type for log in logs] == [ResponseType.PLUGIN_DISABLED]
        assert [event for event in await audit_events() if event.action == "denied"] == []

    @pytest.mark.asyncio
    async def test_dispatch_answers_when_the_grant_is_at_the_slack_plugin(self, session: AsyncSession) -> None:
        await restrict_plugin_use(session, SLACK_PLUGIN_NAME)
        plugin = MagicMock(enabled=True, config={"llm_config_id": 1})

        with (
            patch(
                "sparkth.plugins.slack.routes.PluginService",
                return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
            ),
            patch("sparkth.plugins.slack.routes._post_slack_message", new_callable=AsyncMock, return_value="1.1"),
            patch("sparkth.plugins.slack.routes._resolve_names", new_callable=AsyncMock, return_value=(None, None)),
            patch("sparkth.plugins.slack.routes._build_llm_provider", new_callable=AsyncMock) as provider,
            patch(
                "sparkth.plugins.slack.routes.answer_question",
                new_callable=AsyncMock,
                return_value=("A loop repeats code.", ResponseType.RAG_MATCH),
            ) as answer,
        ):
            provider.return_value = MagicMock()
            await _dispatch_event(
                1, 1, "enc", "U_BOT", {"text": "<@U_BOT> what is a loop?", "user": "U1", "channel": "C1", "ts": "1.0"}
            )

        answer.assert_awaited_once()
        logs = await self._logs(session)
        assert [log.response_type for log in logs] == [ResponseType.RAG_MATCH]
        assert [log.rag_matched for log in logs] == [True]


@pytest.mark.asyncio
async def test_dispatch_refuses_when_the_connecting_user_does_not_exist(session: AsyncSession) -> None:
    plugin = MagicMock(enabled=True, config={"llm_config_id": 1})

    with (
        patch(
            "sparkth.plugins.slack.routes.PluginService",
            return_value=MagicMock(get_preference_map=AsyncMock(return_value={SLACK_PLUGIN_NAME: plugin})),
        ),
        patch("sparkth.plugins.slack.routes._post_slack_message", new_callable=AsyncMock, return_value="1.1") as post,
        patch("sparkth.plugins.slack.routes._resolve_names", new_callable=AsyncMock, return_value=(None, None)),
        patch("sparkth.plugins.slack.routes.answer_question", new_callable=AsyncMock) as answer,
    ):
        await _dispatch_event(
            1, 1, "enc", "U_BOT", {"text": "<@U_BOT> what is a loop?", "user": "U1", "channel": "C1", "ts": "1.0"}
        )

    answer.assert_not_awaited()
    assert post.call_args.args[2] == str(PLUGIN_DISABLED_MESSAGE)
    session.expire_all()
    logs = (await session.exec(select(BotResponseLog))).all()
    assert [log.response_type for log in logs] == [ResponseType.PLUGIN_DISABLED]


class TestConnectionEventLogging:
    @pytest.mark.asyncio
    async def test_oauth_callback_inserts_connected_log(
        self,
        slack_client: AsyncClient,
        test_user: object,
        session: AsyncSession,
    ) -> None:
        fake_token_data = {
            "ok": True,
            "access_token": "xoxb-conn-token",
            "bot_user_id": "U_BOT_CONN",
            "team": {"id": "T_CONN", "name": "Conn Team"},
        }
        state = generate_state(user_id=cast(int, getattr(test_user, "id")))

        with patch(
            "sparkth.plugins.slack.routes.oauth.exchange_code_for_tokens",
            new_callable=AsyncMock,
            return_value=fake_token_data,
        ):
            await slack_client.get(
                "/api/v1/slack/oauth/callback",
                params={"code": "valid_code", "state": state},
                follow_redirects=False,
            )

        logs = (await session.exec(select(SlackConnectionLog))).all()
        assert len(logs) == 1
        assert logs[0].event_type == ConnectionEventType.CONNECTED
        assert logs[0].team_name == "Conn Team"
        assert logs[0].workspace_id is not None

    @pytest.mark.asyncio
    async def test_disconnect_inserts_disconnected_log(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        workspace_id = test_workspace.id
        response = await slack_client.delete("/api/v1/slack/oauth/disconnect")
        assert response.status_code == status.HTTP_200_OK

        logs = (await session.exec(select(SlackConnectionLog))).all()
        assert len(logs) == 1
        assert logs[0].event_type == ConnectionEventType.DISCONNECTED
        assert logs[0].workspace_id == workspace_id

    @pytest.mark.asyncio
    async def test_disconnect_succeeds_when_the_disconnected_log_cannot_be_written(
        self,
        slack_client: AsyncClient,
        test_workspace: SlackWorkspace,
        session: AsyncSession,
    ) -> None:
        with patch("sparkth.plugins.slack.routes.oauth.SlackConnectionLog", side_effect=SQLAlchemyError("boom")):
            response = await slack_client.delete("/api/v1/slack/oauth/disconnect")

        assert response.status_code == status.HTTP_200_OK
        assert await WorkspaceService().get_connected_or_none(session) is None


def test_plugin_disabled_message_renders_in_the_active_locale(translation_catalog: AddTranslation) -> None:
    translation_catalog(
        "The TA Bot is currently disabled by your instructor.",
        "El bot de TA está desactivado actualmente por tu instructor.",
    )
    with locale_context("es"):
        assert str(PLUGIN_DISABLED_MESSAGE) == "El bot de TA está desactivado actualmente por tu instructor."
    assert str(PLUGIN_DISABLED_MESSAGE) == "The TA Bot is currently disabled by your instructor."
