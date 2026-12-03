"""Uploaded text is bounded before a model call, with durable notices for omitted suffixes."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import tiktoken
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.compose.planner import TurnRouting
from sparkth.plugins.compose.tests.helpers import STREAM_TURN, replay_turn, seed_conversation, seed_llm_config

URL = "/api/v1/compose/completions"


@pytest.mark.parametrize("stream", [False, True])
async def test_new_file_uses_remaining_tokens_and_notice_survives_reload(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, stream: bool
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation = await seed_conversation(session, current_user.id or 1)
    encoding = tiktoken.get_encoding("cl100k_base")
    # The combined bytes stay below the upload ceiling while tokens exceed the model budget.
    old_text = "lesson " * 5_000
    new_text = "a b " * 15_000
    seen: list[list[dict[str, Any]]] = []

    async def answer(messages: list[dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.append(messages)
        return {"content": "Answer", "metadata": {}, "routing": TurnRouting()}

    async def streamed_answer(messages: list[dict[str, Any]], *args: Any, **kwargs: Any) -> Any:
        seen.append(messages)
        async for event in replay_turn([{"type": "token", "content": "Answer"}], messages, *args, **kwargs):
            yield event

    payload = {
        "llm_config_id": config_id,
        "conversation_id": conversation,
        "messages": [{"role": "user", "content": "Read this"}],
        "stream": stream,
    }
    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock()),
        patch("sparkth.plugins.compose.routes.completions.complete_turn", new=answer),
        patch(STREAM_TURN, new=streamed_answer),
    ):
        first = await client.post(URL, json={**payload, "files": [{"name": "old.txt", "text": old_text}]})
        assert first.status_code == 200
        second = await client.post(URL, json={**payload, "files": [{"name": "new.txt", "text": new_text}]})
        assert second.status_code == 200
        later = await client.post(URL, json={**payload, "files": []})
        assert later.status_code == 200

    file_turns = [turn["content"] for turn in seen[1] if str(turn["content"]).startswith("[File: ")]
    assert file_turns[0] == f"[File: old.txt]\n\n{old_text}"
    used_new = str(file_turns[1]).split("\n\n", 1)[1]
    assert new_text.startswith(used_new) and used_new != new_text
    used_tokens = len(encoding.encode_ordinary(used_new))
    assert len(encoding.encode_ordinary(old_text)) + used_tokens <= 16_000
    assert f"[File: new.txt]\n\n{used_new}" in [turn["content"] for turn in seen[2]]

    history = await client.get(f"/api/v1/compose/conversations/{conversation}")
    replies = [message for message in history.json()["messages"] if message["role"] == "assistant"]
    assert not replies[0].get("upload_notices")
    assert len(replies[1]["upload_notices"]) == 1
    notice = replies[1]["upload_notices"][0]
    assert "new.txt" in notice and f"{used_tokens:,}" in notice and "left out" in notice
    assert not replies[2].get("upload_notices")
    if stream:
        assert '"upload_notices"' in second.text
    else:
        assert second.json()["metadata"]["upload_notices"] == replies[1]["upload_notices"]


@pytest.mark.parametrize("text", ["界" * 35_000, "x" * (100 * 1024 + 1)], ids=["multibyte", "ascii"])
async def test_upload_over_100kb_is_refused_before_turn_is_stored(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, text: str
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation = await seed_conversation(session, current_user.id or 1)
    response = await client.post(
        URL,
        json={
            "llm_config_id": config_id,
            "conversation_id": conversation,
            "messages": [{"role": "user", "content": "Read this"}],
            "files": [{"name": "large.txt", "text": text}],
        },
    )
    assert response.status_code in (413, 422)
    assert "100 KB" in response.text
    assert not any(key.startswith("compose:files:") for key in fake_redis.store)
    history = await client.get(f"/api/v1/compose/conversations/{conversation}")
    assert history.json()["messages"] == []


async def test_token_truncation_does_not_split_a_multibyte_character(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation = await seed_conversation(session, current_user.id or 1)
    seen: list[list[dict[str, Any]]] = []

    async def answer(messages: list[dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.append(messages)
        return {"content": "Answer", "metadata": {}, "routing": TurnRouting()}

    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock()),
        patch("sparkth.plugins.compose.routes.completions.complete_turn", new=answer),
        patch("sparkth.plugins.compose.uploaded_files.MAX_COMBINED_UPLOAD_TOKENS", 15_999),
    ):
        response = await client.post(
            URL,
            json={
                "llm_config_id": config_id,
                "conversation_id": conversation,
                "messages": [{"role": "user", "content": "Read this"}],
                "files": [{"name": "unicode.txt", "text": "😀" * 9_000}],
            },
        )
    assert response.status_code == 200
    content = next(str(m["content"]) for m in seen[0] if str(m["content"]).startswith("[File: "))
    retained = content.split("\n\n", 1)[1]
    assert "\ufffd" not in retained
    assert ("😀" * 9_000).startswith(retained)
    used = len(tiktoken.get_encoding("cl100k_base").encode_ordinary(retained))
    assert used <= 15_999
    assert f"{used:,}" in response.json()["metadata"]["upload_notices"][0]


async def test_truncated_file_still_counts_its_original_size_on_later_turns(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation = await seed_conversation(session, current_user.id or 1)
    payload = {
        "llm_config_id": config_id,
        "conversation_id": conversation,
        "messages": [{"role": "user", "content": "Read this"}],
        "stream": False,
    }
    with (
        patch("sparkth.plugins.compose.routes.completions.get_provider", return_value=MagicMock()),
        patch(
            "sparkth.plugins.compose.routes.completions.complete_turn",
            new=AsyncMock(return_value={"content": "Answer", "metadata": {}, "routing": TurnRouting()}),
        ),
    ):
        first = await client.post(
            URL,
            json={
                **payload,
                "files": [{"name": "old.txt", "text": "a b " * 24_000}, {"name": "remove.txt", "text": "x" * 1_000}],
            },
        )
        assert first.status_code == 200
        assert first.json()["metadata"]["upload_notices"]
        await client.post(URL, json={**payload, "files": []})
        assert (
            await client.delete(f"/api/v1/compose/conversations/{conversation}/uploaded-files/remove.txt")
        ).status_code == 204
        later = await client.post(URL, json={**payload, "files": [{"name": "new.txt", "text": "x" * 10_000}]})
        replacement = await client.post(URL, json={**payload, "files": [{"name": "old.txt", "text": "x" * 1_000}]})
    assert later.status_code == 413
    assert "100 KB" in later.text
    assert replacement.status_code == 200
