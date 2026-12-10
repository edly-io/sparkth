"""Connecting and disconnecting the Slack workspace need ``slack.workspace.connect`` at ``plugin:slack``."""

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.permissions import revoke_role
from sparkth.lib.permissions.scopes import GLOBAL, PLUGIN
from sparkth.lib.testing import AuditEventsFetcher, grant_permissions
from sparkth.plugins.slack.constants import SLACK_PLUGIN_NAME

BASE = "/api/v1/slack"
CONNECT = "slack.workspace.connect"

pytestmark = pytest.mark.usefixtures("mock_slack_credentials")

# method, url, the status a caller who may connect the workspace gets.
ROUTES = [
    pytest.param("GET", f"{BASE}/oauth/authorize", 200, id="oauth-authorize"),
    pytest.param("DELETE", f"{BASE}/oauth/disconnect", 404, id="oauth-disconnect"),
]


async def _take_connect_away(session: AsyncSession) -> None:
    await revoke_role(1, CONNECT, PLUGIN, SLACK_PLUGIN_NAME, session)
    await session.commit()


@pytest.mark.parametrize(("method", "url", "expected"), ROUTES)
async def test_holder_at_the_slack_plugin_passes(
    method: str, url: str, expected: int, client: AsyncClient, current_user: User
) -> None:
    response = await client.request(method, url)

    assert response.status_code == expected


@pytest.mark.parametrize(("method", "url", "expected"), ROUTES)
async def test_caller_without_a_grant_is_denied_and_audited(
    method: str,
    url: str,
    expected: int,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    audit_events: AuditEventsFetcher,
) -> None:
    await _take_connect_away(session)

    response = await client.request(method, url)

    assert response.status_code == 403
    event = (await audit_events())[-1]
    assert (event.category, event.action, event.target_id, event.error_detail) == (
        "permission",
        "denied",
        CONNECT,
        f"scope=plugin:{SLACK_PLUGIN_NAME}",
    )


@pytest.mark.parametrize(("method", "url", "expected"), ROUTES)
async def test_global_holder_passes(
    method: str, url: str, expected: int, client: AsyncClient, current_user: User, session: AsyncSession
) -> None:
    await _take_connect_away(session)
    await grant_permissions(session, current_user, [CONNECT], GLOBAL.name, None)
    await session.commit()

    response = await client.request(method, url)

    assert response.status_code == expected


async def test_status_needs_no_connect_permission(
    client: AsyncClient, current_user: User, session: AsyncSession
) -> None:
    await _take_connect_away(session)

    response = await client.get(f"{BASE}/oauth/status")

    assert response.status_code == 200
