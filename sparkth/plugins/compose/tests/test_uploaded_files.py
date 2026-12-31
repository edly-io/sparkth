"""Files uploaded from the computer come with one turn, and the cache keeps them for the turns after it."""

import json
from collections.abc import Mapping, Sequence
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.compose.constants import (
    MAX_COMBINED_UPLOAD_BYTES,
    MAX_UPLOADED_FILE_TEXT_CHARS,
    UPLOADED_FILES_TTL_SECONDS,
)
from sparkth.plugins.compose.planner.types import NonStreamedReply, TurnRouting
from sparkth.plugins.compose.schemas import UploadedFile
from sparkth.plugins.compose.tests.helpers import (
    build_conversation_turn_url,
    seed_conversation,
    seed_llm_config,
    stored_messages,
)

WEEK1 = {"name": "week1.txt", "text": "Photosynthesis basics"}
WEEK1_FILE = UploadedFile(name="week1.txt", text="Photosynthesis basics")


async def _complete_turn(
    client: AsyncClient, config_id: int, conversation_uuid: str, text: str, files: Sequence[Mapping[str, object]]
) -> tuple[list[dict[str, object]], list[UploadedFile]]:
    """Send one turn and return the messages the turn was given, then the files in its context."""
    reply = NonStreamedReply("Here is the outline.", {}, TurnRouting(), (), (), (), False)
    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=MagicMock()),
        patch("sparkth.plugins.compose.routes.utils.turn.complete_turn", new=AsyncMock(return_value=reply)) as turn,
    ):
        response = await client.post(
            build_conversation_turn_url(conversation_uuid),
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": text}],
                "files": files,
                "stream": False,
            },
        )
    assert response.status_code == 200
    messages: list[dict[str, object]] = turn.await_args_list[0].args[0]
    context_files: list[UploadedFile] = turn.await_args_list[0].kwargs["planner_setup"].context.files.files
    return messages, context_files


async def test_a_file_reaches_the_turn_in_its_context_and_only_the_typed_turn_is_sent_and_stored(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)

    messages, context_files = await _complete_turn(
        client,
        config_id,
        conversation_uuid,
        "Outline a course from this",
        [WEEK1],
    )

    assert context_files == [WEEK1_FILE]
    assert messages == [{"role": "user", "content": "Outline a course from this"}]
    stored = await stored_messages(session, conversation_uuid)
    assert [message.content for message in stored] == ["Outline a course from this", "Here is the outline."]


async def test_a_file_sent_once_is_in_the_context_of_later_turns(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(
        client,
        config_id,
        conversation_uuid,
        "Outline a course from this",
        [WEEK1],
    )

    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "Add a quiz", [])

    assert context_files == [WEEK1_FILE]


async def test_each_turn_renews_how_long_the_files_are_kept(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(
        client,
        config_id,
        conversation_uuid,
        "Outline a course from this",
        [WEEK1],
    )
    fake_redis.ttls.clear()

    await _complete_turn(client, config_id, conversation_uuid, "Add a quiz", [])

    assert list(fake_redis.ttls.values()) == [UPLOADED_FILES_TTL_SECONDS]


async def test_a_file_sent_again_replaces_its_earlier_copy(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    """A retried turn brings its files again, and an edited file comes back under the same name."""
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [WEEK1])

    _, context_files = await _complete_turn(
        client,
        config_id,
        conversation_uuid,
        "Outline a course from this",
        [{"name": "week1.txt", "text": "Photosynthesis, revised"}],
    )

    assert context_files == [UploadedFile(name="week1.txt", text="Photosynthesis, revised")]


async def test_a_turn_still_gets_its_files_when_the_cache_cannot_be_reached(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    fake_redis: FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    unreachable = AsyncMock(side_effect=RedisConnectionError("Connection refused"))
    monkeypatch.setattr(fake_redis, "get", unreachable)
    monkeypatch.setattr(fake_redis, "set", unreachable)

    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [WEEK1])

    assert context_files == [WEEK1_FILE]


@pytest.mark.parametrize(
    "file",
    [
        pytest.param({"name": "a" * 256, "text": "notes"}, id="name-too-long"),
        pytest.param({"name": "notes.txt", "text": "notes", "size": -1}, id="negative-size"),
        pytest.param(
            {"name": "packed.pdf", "text": "a" * (MAX_UPLOADED_FILE_TEXT_CHARS + 1), "size": 2048}, id="text-too-long"
        ),
    ],
)
async def test_a_file_outside_its_limits_is_refused_before_the_turn_starts(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis, file: dict[str, object]
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    fake_redis.store.clear()

    response = await client.post(
        build_conversation_turn_url(conversation_uuid),
        json={
            "llm_config_id": config_id,
            "messages": [{"role": "user", "content": "Outline a course from this"}],
            "files": [file],
            "stream": False,
        },
    )

    assert response.status_code == 422
    assert fake_redis.store == {}


async def test_a_turn_taking_the_conversations_files_over_the_limit_is_refused_and_stores_nothing(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(
        client,
        config_id,
        conversation_uuid,
        "Outline a course from this",
        [{"name": "big.pdf", "text": "Week 1", "size": MAX_COMBINED_UPLOAD_BYTES - 1024}],
    )
    kept_before = dict(fake_redis.store)

    response = await client.post(
        build_conversation_turn_url(conversation_uuid),
        json={
            "llm_config_id": config_id,
            "messages": [{"role": "user", "content": "And this one"}],
            "files": [{"name": "more.pdf", "text": "Week 2", "size": 1025}],
            "stream": False,
        },
    )

    assert response.status_code == 413
    assert response.json() == {
        "detail": "These files weren't attached. A conversation can hold up to 100 KB of attachments."
    }
    assert fake_redis.store == kept_before
    stored = await stored_messages(session, conversation_uuid)
    assert [message.content for message in stored] == ["Outline a course from this", "Here is the outline."]

    # The refused turn gave the conversation back, so the next one runs.
    await _complete_turn(client, config_id, conversation_uuid, "Never mind the second file", [])


async def test_a_small_file_is_accepted_with_more_text_than_the_size_limit(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    packed = {"name": "packed.pdf", "text": "a" * (MAX_COMBINED_UPLOAD_BYTES + 1), "size": 2048}

    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "Outline a course", [packed])

    assert [file.name for file in context_files] == ["packed.pdf"]


async def test_a_file_sent_without_its_size_counts_as_nothing_toward_the_size_limit(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    full = {"name": "full.pdf", "text": "Week 1", "size": MAX_COMBINED_UPLOAD_BYTES}
    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [full])

    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "And this", [WEEK1])

    assert [file.name for file in context_files] == ["full.pdf", "week1.txt"]


async def test_a_file_over_the_token_cap_is_kept_cut_and_earlier_files_are_untouched(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [WEEK1])
    # Within the size limit, and more tokens than the files may take.
    long_text = "word " * 18000

    await _complete_turn(client, config_id, conversation_uuid, "And this", [{"name": "long.txt", "text": long_text}])

    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "Add a quiz", [])
    week1, long_file = context_files
    assert week1 == WEEK1_FILE
    assert len(long_file.text) < len(long_text)
    assert long_text.startswith(long_file.text)


async def test_the_reply_to_a_turn_whose_file_was_cut_is_stored_with_how_much_is_used(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    # Within the size limit, and more tokens than the files may take.
    long_file = {"name": "long.txt", "text": "word " * 18000}

    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [long_file])
    await _complete_turn(client, config_id, conversation_uuid, "Add a quiz", [])

    _, first_reply, _, second_reply = await stored_messages(session, conversation_uuid)
    [usage] = json.loads(first_reply.model_metadata or "{}")["pruned_file_usages"]
    assert usage["name"] == "long.txt"
    assert 0 < usage["retained_percent"] < 100
    # The cut text is what was kept, so the next turn cuts nothing.
    assert "pruned_file_usages" not in json.loads(second_reply.model_metadata or "{}")


async def test_a_conversations_uploaded_files_are_listed_without_their_text(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    week1_pdf = {"name": "week1.pdf", "text": "Photosynthesis basics", "size": 2048}
    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [week1_pdf])

    response = await client.get(f"/api/v1/compose/conversations/{conversation_uuid}/uploaded-files")

    assert response.status_code == 200
    assert response.json() == [{"name": "week1.pdf", "size": 2048}]


async def test_a_conversation_with_no_uploaded_files_lists_none(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    conversation_uuid = await seed_conversation(session, current_user.id or 1)

    response = await client.get(f"/api/v1/compose/conversations/{conversation_uuid}/uploaded-files")

    assert response.status_code == 200
    assert response.json() == []


async def test_another_users_uploaded_files_are_not_listed(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    someone_elses_conversation_uuid = await seed_conversation(session, (current_user.id or 1) + 1)

    response = await client.get(f"/api/v1/compose/conversations/{someone_elses_conversation_uuid}/uploaded-files")

    assert response.status_code == 403


async def test_a_removed_file_is_no_longer_listed_or_in_the_context(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    notes = UploadedFile(name="notes.txt", text="Cell division", size=13)
    await _complete_turn(
        client, config_id, conversation_uuid, "Outline a course from these", [WEEK1, notes.model_dump()]
    )

    response = await client.delete(f"/api/v1/compose/conversations/{conversation_uuid}/uploaded-files/week1.txt")

    assert response.status_code == 204
    listed = await client.get(f"/api/v1/compose/conversations/{conversation_uuid}/uploaded-files")
    assert listed.json() == [{"name": "notes.txt", "size": 13}]
    _, context_files = await _complete_turn(client, config_id, conversation_uuid, "Add a quiz", [])
    assert context_files == [notes]


async def test_removing_a_conversations_last_file_leaves_none_in_the_cache(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    config_id = await seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await seed_conversation(session, current_user.id or 1)
    await _complete_turn(client, config_id, conversation_uuid, "Outline a course from this", [WEEK1])

    response = await client.delete(f"/api/v1/compose/conversations/{conversation_uuid}/uploaded-files/week1.txt")

    assert response.status_code == 204
    assert not any(key.startswith("compose:files:") for key in fake_redis.store)


async def test_another_users_uploaded_file_cannot_be_removed(
    client: AsyncClient, current_user: User, session: AsyncSession, fake_redis: FakeRedis
) -> None:
    someone_elses_conversation_uuid = await seed_conversation(session, (current_user.id or 1) + 1)

    response = await client.delete(
        f"/api/v1/compose/conversations/{someone_elses_conversation_uuid}/uploaded-files/week1.txt"
    )

    assert response.status_code == 403
