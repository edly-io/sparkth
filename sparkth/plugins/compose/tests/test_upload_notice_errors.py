"""Truncated-upload notices survive provider failures and conversation reloads."""

import asyncio
import json
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.routes.utils.live_turns import request_stop
from sparkth.plugins.compose.routes.utils.stream_processor import ComposeStreamProcessor
from sparkth.plugins.compose.schemas import UploadedFile
from sparkth.plugins.compose.service import ComposeService
from sparkth.plugins.compose.tests.conftest import STUB_AGENT
from sparkth.plugins.compose.tests.helpers import STREAM_TURN, handing_off_to, seed_conversation, seed_llm_config
from sparkth.plugins.compose.uploaded_files import add_uploaded_files_with_notices


@pytest.mark.parametrize(("stream", "partial"), [(False, False), (True, False), (True, True)])
async def test_upload_notice_survives_provider_failure(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, stream: bool, partial: bool
) -> None:
    user_id = current_user.id or 1
    config_id = await seed_llm_config(session, user_id)
    conversation = await seed_conversation(session, user_id)

    async def failed_stream(*args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        if partial:
            yield {"type": "token", "content": "Partial answer"}
        raise httpx.RemoteProtocolError("connection reset")

    provider = MagicMock(model="test-model")
    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=provider),
        patch(
            "sparkth.plugins.compose.routes.completions.complete_turn",
            new=AsyncMock(side_effect=httpx.RemoteProtocolError("connection reset")),
        ),
        patch(STREAM_TURN, new=failed_stream),
    ):
        response = await client.post(
            "/api/v1/compose/completions",
            json={
                "llm_config_id": config_id,
                "conversation_id": conversation,
                "messages": [{"role": "user", "content": "Read this"}],
                "files": [{"name": "large.txt", "text": "a b " * 9_000}],
                "stream": stream,
            },
        )
    assert response.status_code == (200 if stream else 502)
    history = (await client.get(f"/api/v1/compose/conversations/{conversation}")).json()
    errors = [message for message in history["messages"] if message["role"] == "assistant" and message["is_error"]]
    assert len(errors) == 1
    assert "large.txt" in errors[0]["upload_notices"][0]
    if partial:
        partial_reply = next(message for message in history["messages"] if message.get("content") == "Partial answer")
        assert not partial_reply.get("upload_notices")
    if stream:
        events = [
            json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")
        ]
        error = next(event for event in events if event.get("error"))
        assert error["upload_notices"] == errors[0]["upload_notices"]


@pytest.mark.parametrize("partial", [False, True])
async def test_new_conversation_error_identifies_saved_conversation(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, partial: bool
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)

    async def failed_stream(*args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        if partial:
            yield {"type": "token", "content": "Partial answer"}
        raise httpx.RemoteProtocolError("connection reset")

    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock(model="test-model")),
        patch(
            "sparkth.plugins.compose.conversation_title.get_provider",
            return_value=MagicMock(send_message=AsyncMock(return_value={"content": "Read this"})),
        ),
        patch(STREAM_TURN, new=failed_stream),
    ):
        response = await client.post(
            "/api/v1/compose/completions",
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Read this"}],
                "files": [{"name": "large.txt", "text": "a b " * 9_000}],
                "stream": True,
            },
        )
    assert response.status_code == 200
    events = [
        json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    error = next(event for event in events if event.get("error"))
    conversation_id = str(UUID(error["conversation_id"]))
    history_response = await client.get(f"/api/v1/compose/conversations/{conversation_id}")
    assert history_response.status_code == 200
    history = history_response.json()
    assert history["id"] == conversation_id
    saved_error = next(
        message for message in history["messages"] if message["role"] == "assistant" and message["is_error"]
    )
    assert "large.txt" in saved_error["upload_notices"][0]
    assert error["upload_notices"] == saved_error["upload_notices"]
    if partial:
        assert any(message["content"] == "Partial answer" for message in history["messages"])


async def test_upload_notice_survives_unexpected_nonstream_failure(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    user_id = current_user.id or 1
    config_id = await seed_llm_config(session, user_id)
    conversation = await seed_conversation(session, user_id)
    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock(model="test-model")),
        patch(
            "sparkth.plugins.compose.routes.completions.complete_turn",
            new=AsyncMock(side_effect=RuntimeError("failed")),
        ),
    ):
        response = await client.post(
            "/api/v1/compose/completions",
            json={
                "llm_config_id": config_id,
                "conversation_id": conversation,
                "messages": [{"role": "user", "content": "Read this"}],
                "files": [{"name": "large.txt", "text": "a b " * 9_000}],
                "stream": False,
            },
        )
    assert response.status_code == 500
    history = (await client.get(f"/api/v1/compose/conversations/{conversation}")).json()
    error = next(message for message in history["messages"] if message["role"] == "assistant" and message["is_error"])
    assert "large.txt" in error["upload_notices"][0]


@pytest.mark.parametrize("partial", [False, True])
async def test_upload_notice_survives_stop_and_reload(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, partial: bool
) -> None:
    user_id = current_user.id or 1
    config_id = await seed_llm_config(session, user_id)
    conversation = await seed_conversation(session, user_id)
    turn_id = str(uuid4())

    async def stopped_stream(*args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        if partial:
            yield {"type": "token", "content": "Partial answer"}
        assert request_stop(turn_id, user_id)
        await asyncio.Event().wait()

    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock(model="test-model")),
        patch(STREAM_TURN, new=stopped_stream),
    ):
        async with asyncio.timeout(10):
            response = await client.post(
                "/api/v1/compose/completions",
                json={
                    "llm_config_id": config_id,
                    "conversation_id": conversation,
                    "turn_id": turn_id,
                    "messages": [{"role": "user", "content": "Read this"}],
                    "files": [{"name": "large.txt", "text": "a b " * 9_000}],
                    "stream": True,
                },
            )
    assert response.status_code == 200
    events = [
        json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    done = next(event for event in events if event.get("done"))
    assert done["stopped"] is True
    history = (await client.get(f"/api/v1/compose/conversations/{conversation}")).json()
    reply = next(message for message in history["messages"] if message["role"] == "assistant")
    assert reply["content"] == ("Partial answer" if partial else "")
    assert reply["stopped"] is True
    assert "large.txt" in reply["upload_notices"][0]
    assert done["message"]["upload_notices"] == reply["upload_notices"]


@pytest.mark.parametrize("partial", [False, True])
async def test_upload_notice_survives_disconnect_and_reload(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, partial: bool
) -> None:
    conversation_id = await seed_conversation(session, current_user.id or 1)
    conversation_uuid = UUID(conversation_id)
    service = ComposeService()
    conversation = await service.get_conversation(session, conversation_uuid)
    _, notices = await add_uploaded_files_with_notices(
        conversation_uuid, [UploadedFile(name="large.txt", text="a b " * 9_000)]
    )
    assert notices
    waiting = asyncio.Event()
    release = asyncio.Event()
    received = asyncio.Event()

    async def paused_stream(*args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        if partial:
            yield {"type": "token", "content": "Partial answer"}
        waiting.set()
        await release.wait()
        yield {"type": "token", "content": "Final answer"}

    processor = ComposeStreamProcessor(
        MagicMock(),
        [{"role": "user", "content": "Read this"}],
        conversation,
        service,
        current_user.id,
        planner_setup=handing_off_to(STUB_AGENT),
        upload_notices=notices,
    )

    async def consume() -> None:
        async for chunk in processor.stream():
            if json.loads(chunk.removeprefix("data: ")).get("token") == "Partial answer":
                received.set()

    with patch(STREAM_TURN, new=paused_stream):
        task = asyncio.create_task(consume())
        try:
            async with asyncio.timeout(10):
                await waiting.wait()
                if partial:
                    await received.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert processor.disconnected.is_set()
        finally:
            release.set()
            await join_live_tasks()

    history = (await client.get(f"/api/v1/compose/conversations/{conversation_id}")).json()
    reply = next(message for message in history["messages"] if message["role"] == "assistant")
    assert reply["content"] == ("Partial answerFinal answer" if partial else "Final answer")
    assert reply["upload_notices"] == notices
