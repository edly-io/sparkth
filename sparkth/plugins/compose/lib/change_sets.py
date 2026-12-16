"""Reading the change set a reply stored, and marking its changes undone.

This module was generated with LLM (Claude) assistance.

For the plugin that wrote the changes: it removes the blocks from the course, then records here
which changes no longer stand, so a reloaded conversation shows them as undone.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.i18n import _
from sparkth.plugins.compose.lib.exceptions import ChangeSetNotFound
from sparkth.plugins.compose.lib.studio import BlockChange
from sparkth.plugins.compose.models import Conversation, Message


@dataclass(frozen=True)
class StoredChangeSet:
    """The blocks one reply changed, as stored, and where the reply's conversation is held.

    Attributes:
        site_id: The id of the Open edX site the conversation is held at, or ``None`` when it is held at none.
        course_key: The course the conversation is about, or ``None`` when it names none.
        changes: Every block the reply's turn changed, in order.
        snapshots: What the plugin that made the changes kept about them, by usage key; empty when it kept nothing.
    """

    site_id: str | None
    course_key: str | None
    changes: list[BlockChange]
    snapshots: dict[str, Any]


async def _get_reply_with_change_set(
    conversation_uuid: UUID, message_id: int, owner_id: int, session: AsyncSession
) -> tuple[Conversation, Message]:
    """Return a conversation of ``owner_id`` and its reply ``message_id``, which stored a change set.

    Raises:
        ChangeSetNotFound: The owner has no such conversation, it has no such message, or the
            message stored no change set.
    """
    statement = (
        select(Conversation, Message)
        .join(Message, Message.conversation_id == Conversation.id)  # type: ignore[arg-type]
        .where(Conversation.uuid == conversation_uuid, Conversation.user_id == owner_id, Message.id == message_id)
    )
    row = (await session.exec(statement)).first()
    if row is None or row[1].change_set is None:
        raise ChangeSetNotFound(_("No changes were found for this reply."))
    return row


async def get_stored_change_set(
    conversation_uuid: UUID, message_id: int, owner_id: int, session: AsyncSession
) -> StoredChangeSet:
    """Return the change set a reply stored, for the user who owns the reply's conversation.

    Args:
        conversation_uuid: The conversation the reply belongs to.
        message_id: The id of the reply.
        owner_id: The id of the user who must own the conversation.
        session: The database session to read through.

    Returns:
        The reply's changes, what was kept about them, and the site and course its conversation is held at.

    Raises:
        ChangeSetNotFound: The owner has no such conversation, it has no such message, or the
            message stored no change set.
    """
    conversation, message = await _get_reply_with_change_set(conversation_uuid, message_id, owner_id, session)
    changes = [BlockChange.model_validate(change) for change in message.change_set or []]
    snapshots = dict(message.change_snapshots or {})
    return StoredChangeSet(conversation.studio_site_id, conversation.studio_course_key, changes, snapshots)


async def mark_changes_undone(
    conversation_uuid: UUID, message_id: int, owner_id: int, locators: Collection[str], session: AsyncSession
) -> list[BlockChange]:
    """Mark the changes of a reply's stored change set that name ``locators`` as undone, and commit.

    A locator the change set does not name marks nothing.

    Args:
        conversation_uuid: The conversation the reply belongs to.
        message_id: The id of the reply.
        owner_id: The id of the user who must own the conversation.
        locators: The usage keys of the blocks whose changes no longer stand.
        session: The database session to write through.

    Returns:
        The reply's whole change set as it is now stored.

    Raises:
        ChangeSetNotFound: The owner has no such conversation, it has no such message, or the
            message stored no change set.
    """
    _conversation, message = await _get_reply_with_change_set(conversation_uuid, message_id, owner_id, session)
    changes = [BlockChange.model_validate(change) for change in message.change_set or []]
    for change in changes:
        change.undone = change.undone or change.locator in locators
    # A new list, so the JSON column is seen as changed.
    message.change_set = [change.model_dump(mode="json") for change in changes]
    session.add(message)
    await session.commit()
    return changes
