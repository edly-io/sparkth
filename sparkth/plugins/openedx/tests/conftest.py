import asyncio
from collections.abc import AsyncIterator, Generator, Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.plugins.openedx.config import OpenEdxConfig, get_openedx_settings
from sparkth.plugins.openedx.models import OpenEdxIdentity
from sparkth.plugins.openedx.tests.studio_helpers import (
    AUTHOR_ID,
    GET_PROVIDER,
    SITE_ID,
    generate_signing_key,
    get_site,
)

OPENEDX_CONFIG = OpenEdxConfig.model_validate(
    {
        "lms_url": "https://lms.example.com",
        "studio_url": "https://studio.example.com",
        "lms_username": "testuser",
        "lms_password": "testpass",
    }
)


def http_response(status: int, body: str) -> AsyncMock:
    """An aiohttp response answering ``status`` with ``body`` as its text."""
    response = AsyncMock()
    response.status = status
    response.text = AsyncMock(return_value=body)
    response.__aenter__.return_value = response
    response.__aexit__.return_value = None
    return response


def http_session(token_body: str, *api_responses: AsyncMock) -> MagicMock:
    """A session whose token endpoint answers ``token_body`` and whose API calls answer in order."""
    session = MagicMock()
    session.post.return_value = http_response(200, token_body)
    session.request.side_effect = list(api_responses)
    session.closed = False
    session.close = AsyncMock()
    return session


@pytest.fixture
def stored_config() -> Generator[None, None, None]:
    """Make the Open edX tools act for user 1, with ``OPENEDX_CONFIG`` as that user's stored settings."""
    with (
        patch("sparkth.plugins.openedx.tools.current_user_id", return_value=1),
        patch("sparkth.plugins.openedx.tools.load_plugin_config", AsyncMock(return_value=OPENEDX_CONFIG)),
    ):
        yield


@pytest.fixture
def no_real_model() -> Iterator[None]:
    """Keep every test away from a real model: a turn that reaches one fails, and no title is generated.

    A test that runs a turn patches the provider itself, inside this patch.
    """
    unreachable = AssertionError("A test reached the model provider without standing in for it")
    with (
        patch("sparkth.plugins.compose.conversation_title.generate_conversation_title"),
        patch(GET_PROVIDER, side_effect=unreachable),
    ):
        yield


@pytest.fixture
def studio_sessions_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch Studio sessions on for the test."""
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)


@pytest.fixture
async def finished_turn_tasks() -> AsyncIterator[None]:
    """Wait for the work a turn leaves running after its reply, before the test's database goes.

    A turn records its analytics on tasks of their own. One still writing when the database is torn
    down would fail whichever test runs next.
    """
    yield
    for _round in range(3):
        pending = asyncio.all_tasks() - {asyncio.current_task()}
        if not pending:
            break
        await asyncio.wait(pending, timeout=10)


@pytest.fixture
async def studio_author(session: AsyncSession) -> None:
    """A registered site whose author 42 signs in as user 1."""
    session.add(get_site(generate_signing_key()))
    await session.commit()
    session.add(OpenEdxIdentity(site_id=SITE_ID, lms_user_id=42, user_id=AUTHOR_ID, lms_username="author1"))
    await session.commit()
