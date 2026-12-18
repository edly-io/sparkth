"""Keeps what a Studio turn changes in blocks that existed before it, so the change can be reviewed and undone.

This module was generated with LLM (Claude) assistance.

Before a turn first changes a block it did not create, the block is read from Studio and kept as
it was. After each change it is read again, and a fingerprint of each field the turn changed is
kept, so a later undo can tell whether anyone has changed the block since.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from aiohttp import ClientError

from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.studio import BlockChange, StudioTurn, get_block_type
from sparkth.plugins.openedx.client import OpenEdxApiClient, get_xblock_endpoint
from sparkth.plugins.openedx.studio.policy import PROBLEM_SETTINGS, REORDERED_CATEGORIES
from sparkth.plugins.openedx.studio.reading import ChildBlock, get_children

logger = get_logger(__name__)

# The settings kept as they were before a change. Studio's problem editor keeps a problem's markdown
# beside its OLX, and Compose drops it when it writes OLX, so the markdown is kept to be restored too.
KEPT_SETTINGS = PROBLEM_SETTINGS | {"markdown", "markdown_edited"}

# The fields of a block that are not settings.
CONTENT_FIELDS = frozenset({"data", "display_name", "children"})


@dataclass(frozen=True)
class BlockState:
    """A block as Studio holds it now, as far as a Studio turn may change it.

    Attributes:
        title: The block's title as the author sees it, its type's default when none is set.
        display_name: The title set on the block, or ``None`` when it uses the default.
        data: The block's content, or ``None`` for a block without content.
        settings: The kept settings by name, ``None`` for each one that is not set on the block.
        children: The blocks a unit holds, in order; ``None`` for any other block.
    """

    title: str
    display_name: str | None
    data: str | None
    settings: dict[str, Any]
    children: list[ChildBlock] | None

    def get_field(self, name: str) -> Any:
        """Return the value of a field a turn may change, by the name a change set lists it under."""
        if name == "data":
            return self.data
        if name == "display_name":
            return self.display_name
        if name == "children":
            return [child.locator for child in self.children or []]
        return self.settings.get(name)

    def to_record(self) -> dict[str, Any]:
        """Return the state in the form it is stored in."""
        record = asdict(self)
        record["children"] = None if self.children is None else [asdict(child) for child in self.children]
        return record


def get_state_from_record(record: dict[str, Any]) -> BlockState:
    """Return a block state stored with a change set.

    Args:
        record: The state as stored.

    Returns:
        The state.
    """
    children = record.get("children")
    return BlockState(
        str(record.get("title") or ""),
        record.get("display_name"),
        record.get("data"),
        dict(record.get("settings") or {}),
        None if children is None else [ChildBlock(**child) for child in children],
    )


def get_fingerprint(value: Any) -> str:
    """Return a short fingerprint of a field's value, which changes whenever the value does."""
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def get_portable_data(data: str, course_id: str) -> str:
    """Return content with the course's asset links written as ``/static/`` links.

    Studio answers a block's content with its ``/static/`` links rewritten to the course's asset
    URLs, versioned or not, with or without a host, and its own editor writes them back as
    ``/static/`` links so they survive a course rerun or export. Content Compose writes is turned
    back the same way.

    Args:
        data: The content to write.
        course_id: The course key.

    Returns:
        The content with the course's asset links made portable.
    """
    course = re.escape(course_id.removeprefix("course-v1:"))
    # An asset with a digest is served under a versioned prefix, as Studio's contentstore builds it.
    versioned = r"(?:/assets/courseware/(?:v\d+/)?[a-f0-9]{32})?"
    # A live Studio ends the key with "block/" in the versioned form and "block@" otherwise.
    return re.sub(rf"(?:https?://[^\"'\s/]+)?{versioned}/asset-v1:{course}\+type@asset\+block[@/]", "/static/", data)


async def get_block_state(client: OpenEdxApiClient, course_id: str, locator: str) -> BlockState:
    """Return a block as Studio holds it now, drafts included.

    Args:
        client: The client that acts as the author.
        course_id: The course key.
        locator: The block's usage key.

    Returns:
        The block's state. The children of the course, a section, a subsection or a unit are
        listed too.

    Raises:
        LMSRequestError: Studio refuses the request, or does not hold the block.
        ValueError: Studio's answer cannot be read.
    """
    answer = await client.get(client.studio_url, get_xblock_endpoint(course_id, locator))
    metadata = answer.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Studio's answer for the block holds no settings")
    data = answer.get("data")
    children = await get_children(client, locator) if get_block_type(locator) in REORDERED_CATEGORIES else None
    display_name = metadata.get("display_name")
    return BlockState(
        str(answer.get("display_name") or ""),
        display_name if isinstance(display_name, str) else None,
        data if isinstance(data, str) else None,
        {name: metadata.get(name) for name in KEPT_SETTINGS},
        children,
    )


async def get_parent_or_none(client: OpenEdxApiClient, course_id: str, locator: str) -> str | None:
    """Return the usage key of the block a block sits in, or ``None`` when it sits in none.

    Raises:
        LMSRequestError: Studio refuses the request.
    """
    answer = await client.get(client.studio_url, get_xblock_endpoint(course_id, locator), {"fields": "ancestorInfo"})
    ancestors = answer.get("ancestors")
    if not isinstance(ancestors, list) or not ancestors or not isinstance(ancestors[0], dict):
        return None
    parent = ancestors[0].get("id")
    return parent if isinstance(parent, str) else None


async def remember_before_change(
    client: OpenEdxApiClient, course_id: str, locator: str, turn: StudioTurn, parent: str | None
) -> None:
    """Keep a block as it is now, before the turn first changes it.

    Does nothing for a block the turn created, whose undo deletes it, or one already kept.

    Args:
        client: The client that acts as the author.
        course_id: The course key.
        locator: The block's usage key.
        turn: The Studio turn in progress.
        parent: The block's parent, when it was already looked up.

    Raises:
        LMSRequestError: Studio refuses to answer for the block.
        ValueError: Studio's answer cannot be read.
    """
    if locator in turn.snapshots or locator in turn.get_created_locators():
        return
    state = await get_block_state(client, course_id, locator)
    if parent is None:
        parent = await get_parent_or_none(client, course_id, locator)
    turn.snapshots[locator] = {"before": state.to_record(), "parent": parent, "after": {}}


async def remember_change(
    client: OpenEdxApiClient, course_id: str, locator: str, fields: set[str], turn: StudioTurn
) -> None:
    """List a change to a block that existed before the turn, and keep what the block holds after it.

    The change is listed first, so it is never left out. The block is then read again, so the
    fingerprints match what Studio stores. A block's children are kept as their usage keys, so an
    undo can leave out those the turn created and undid since. When the block cannot be read
    again, no fingerprint is kept, and an undo treats the block as changed since: it is never put
    back blindly. Does nothing for a block that was not kept before the change.

    Args:
        client: The client that acts as the author.
        course_id: The course key.
        locator: The block's usage key.
        fields: The fields the change set.
        turn: The Studio turn in progress.
    """
    record = turn.snapshots.get(locator)
    if record is None:
        return
    listed = next((change for change in turn.changes if change.locator == locator), None)
    if listed is None:
        listed = BlockChange(
            action=ChangeAction.UPDATED,
            locator=locator,
            block_type=get_block_type(locator),
            display_name=str(record["before"].get("title") or ""),
            parent_locator=record.get("parent"),
            course_key=course_id,
            changed_fields=[],
        )
        turn.changes.append(listed)
    changed = set(listed.changed_fields or []) | fields
    listed.changed_fields = sorted(changed)
    try:
        state = await get_block_state(client, course_id, locator)
    except (LMSRequestError, AuthenticationError, ClientError, TimeoutError, ValueError) as e:
        logger.warning(f"Could not read back a block Compose changed (user {client.user_id}): {type(e).__name__}")
        record["after"] = {}
        return
    listed.display_name = state.title
    after: dict[str, Any] = {}
    for name in changed:
        value = state.get_field(name)
        after[name] = value if name == "children" else get_fingerprint(value)
    record["after"] = after
