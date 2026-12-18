"""Tests for what Compose offers another plugin to read a reply's stored change set and mark changes undone."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.plugins.compose.lib.change_sets import get_stored_change_set, mark_changes_undone
from sparkth.plugins.compose.lib.exceptions import ChangeSetNotFound
from sparkth.plugins.compose.models import Conversation, Message

SITE_ID = "edly-acme"
COURSE_KEY = "course-v1:Acme+BIO101+2027"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
FIRST = "block-v1:Acme+BIO101+2027+type@html+block@one"
SECOND = "block-v1:Acme+BIO101+2027+type@html+block@two"


def get_change(locator: str, **changes: Any) -> dict[str, Any]:
    """A stored change set entry for a block the reply created in the unit."""
    entry = {
        "action": "created",
        "locator": locator,
        "block_type": "html",
        "display_name": "Summary",
        "parent_locator": UNIT,
        "course_key": COURSE_KEY,
        "changed_fields": None,
    }
    return {**entry, **changes}


async def seed_reply(
    session: AsyncSession,
    change_set: list[dict[str, Any]] | None,
    user_id: int = 1,
    snapshots: dict[str, Any] | None = None,
) -> tuple[UUID, int]:
    """A conversation held at the site and course with one reply storing ``change_set``; its uuid and the reply's id."""
    conversation = Conversation(
        user_id=user_id, provider="openai", model="gpt-4o", studio_site_id=SITE_ID, studio_course_key=COURSE_KEY
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    assert conversation.id is not None
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="Added.",
        change_set=change_set,
        change_snapshots=snapshots,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)
    assert message.id is not None
    return conversation.uuid, message.id


async def test_a_replys_change_set_reads_back_with_where_its_conversation_is_held(session: AsyncSession) -> None:
    conversation_uuid, message_id = await seed_reply(session, [get_change(FIRST), get_change(SECOND, undone=True)])

    stored = await get_stored_change_set(conversation_uuid, message_id, 1, session)

    assert (stored.site_id, stored.course_key) == (SITE_ID, COURSE_KEY)
    assert [(change.locator, change.undone) for change in stored.changes] == [(FIRST, False), (SECOND, True)]


async def test_a_replys_private_records_of_its_changes_read_back_with_it(session: AsyncSession) -> None:
    snapshots = {FIRST: {"before": {"display_name": "Old"}}}
    change = get_change(FIRST, action="updated")
    conversation_uuid, message_id = await seed_reply(session, [change], snapshots=snapshots)

    stored = await get_stored_change_set(conversation_uuid, message_id, 1, session)

    assert stored.snapshots == snapshots


async def test_a_reply_without_private_records_reads_back_none(session: AsyncSession) -> None:
    conversation_uuid, message_id = await seed_reply(session, [get_change(FIRST)])

    stored = await get_stored_change_set(conversation_uuid, message_id, 1, session)

    assert stored.snapshots == {}


async def test_no_change_set_is_found_for_someone_elses_conversation(session: AsyncSession) -> None:
    conversation_uuid, message_id = await seed_reply(session, [get_change(FIRST)], user_id=2)

    with pytest.raises(ChangeSetNotFound):
        await get_stored_change_set(conversation_uuid, message_id, 1, session)


async def test_no_change_set_is_found_for_a_message_of_another_conversation(session: AsyncSession) -> None:
    conversation_uuid, _message_id = await seed_reply(session, [get_change(FIRST)])
    _other_uuid, other_message_id = await seed_reply(session, [get_change(SECOND)])

    with pytest.raises(ChangeSetNotFound):
        await get_stored_change_set(conversation_uuid, other_message_id, 1, session)


async def test_no_change_set_is_found_for_a_reply_that_stored_none(session: AsyncSession) -> None:
    conversation_uuid, message_id = await seed_reply(session, None)

    with pytest.raises(ChangeSetNotFound):
        await get_stored_change_set(conversation_uuid, message_id, 1, session)


async def test_no_change_set_is_found_for_an_unknown_conversation(session: AsyncSession) -> None:
    with pytest.raises(ChangeSetNotFound):
        await get_stored_change_set(uuid4(), 1, 1, session)


@pytest.mark.usefixtures("current_user")
async def test_changes_marked_undone_stay_undone_when_the_conversation_is_reloaded(
    client: AsyncClient, session: AsyncSession, default_user_roles: object
) -> None:
    conversation_uuid, message_id = await seed_reply(session, [get_change(FIRST), get_change(SECOND)])

    changes = await mark_changes_undone(conversation_uuid, message_id, 1, {SECOND}, session)

    assert [(change.locator, change.undone) for change in changes] == [(FIRST, False), (SECOND, True)]
    reloaded = await client.get(f"/api/v1/compose/conversations/{conversation_uuid}")
    assert reloaded.json()["messages"][0]["change_set"] == [
        get_change(FIRST, undone=False),
        get_change(SECOND, undone=True),
    ]


async def test_marking_a_block_the_reply_never_changed_marks_nothing(session: AsyncSession) -> None:
    conversation_uuid, message_id = await seed_reply(session, [get_change(FIRST)])

    changes = await mark_changes_undone(conversation_uuid, message_id, 1, {SECOND}, session)

    assert [(change.locator, change.undone) for change in changes] == [(FIRST, False)]
