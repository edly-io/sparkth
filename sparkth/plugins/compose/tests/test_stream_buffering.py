"""A streamed reply tells a buffering reverse proxy to pass each event on as it is written."""

import json
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.settings import get_settings
from sparkth.plugins.compose.tests.helpers import START_CONVERSATION_URL
from sparkth.plugins.compose.types import ConversationDocuments


async def _fake_stream() -> AsyncGenerator[str, None]:
    yield f"data: {json.dumps({'done': True})}\n\n"


async def _seed_llm_config(session: AsyncSession, user_id: int) -> int:
    """Save an active AI key for ``user_id`` and return its id."""
    settings = get_settings()
    llm_config = LLMConfig(
        user_id=user_id,
        name="test-cfg-buffering",
        provider="openai",
        model="gpt-4o",
        encrypted_key=get_encryption_service(settings.ENCRYPTION_KEY).encrypt("sk-test"),
        masked_key="sk-***",
        is_active=True,
    )
    session.add(llm_config)
    await session.commit()
    return llm_config.id or 0


async def test_a_streamed_reply_asks_the_proxy_not_to_buffer_it(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    llm_config_id = await _seed_llm_config(session, current_user.id or 0)
    message = MagicMock()
    message.id = 1
    processor = MagicMock()
    processor.stream.return_value = _fake_stream()

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider"),
        patch(
            "sparkth.plugins.compose.service.ComposeService.add_message",
            new_callable=AsyncMock,
            return_value=message,
        ),
        patch(
            "sparkth.plugins.compose.service.ComposeService.get_conversation_messages",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "sparkth.plugins.compose.service.ComposeService.list_conversation_attachments",
            new_callable=AsyncMock,
            return_value=ConversationDocuments(ready=[], unusable=[]),
        ),
        patch("sparkth.plugins.compose.routes.utils.turn.ComposeStreamProcessor", return_value=processor),
        patch("sparkth.plugins.compose.conversation_title.generate_conversation_title"),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": llm_config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": True,
            },
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
