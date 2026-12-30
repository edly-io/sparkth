from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.config import OpenEdxConfig

OPENEDX_CONFIG = OpenEdxConfig.model_validate(
    {
        "lms_url": "https://lms.example.com",
        "studio_url": "https://studio.example.com",
        "lms_username": "testuser",
        "lms_password": "testpass",
    }
)

STUDIO_URL = str(OPENEDX_CONFIG.studio_url).rstrip("/")
COURSE_ID = "course-v1:Org+N+R"
TOKEN = '{"access_token": "tok-1"}'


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


@asynccontextmanager
async def create_studio_client(session: MagicMock) -> AsyncIterator[OpenEdxClient]:
    """Open a client for user 1 whose HTTP calls go to ``session``."""
    with patch("sparkth.lib.http.ClientSession", return_value=session):
        async with OpenEdxClient(OPENEDX_CONFIG, 1) as client:
            yield client


@pytest.fixture
def stored_config() -> Generator[None, None, None]:
    """Make the Open edX tools act for user 1, with ``OPENEDX_CONFIG`` as that user's stored settings."""
    with (
        patch("sparkth.plugins.openedx.tools.current_user_id", return_value=1),
        patch("sparkth.plugins.openedx.tools.load_plugin_config", AsyncMock(return_value=OPENEDX_CONFIG)),
    ):
        yield
