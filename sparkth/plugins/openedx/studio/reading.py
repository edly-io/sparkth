"""Reads a course as its author sees it in Studio: the draft outline, and what a block holds now.

This module was generated with LLM (Claude) assistance.

The LMS serves only what is published. In a Studio session most of what matters is a draft, so
the structure is read from Studio.
"""

import asyncio
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote

from aiohttp import ClientError

from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.log import get_logger
from sparkth.plugins.openedx.client import OpenEdxApiClient, get_xblock_endpoint
from sparkth.plugins.openedx.constants import (
    STUDIO_COMPONENT_CONTENT_MAX_CHARS,
    STUDIO_CONTENT_READS_AT_ONCE,
    STUDIO_UNIT_CONTENT_MAX_CHARS,
)

logger = get_logger(__name__)

# Ends a component's content that was cut to its limit.
CUT_MARKER = "[Cut here: the rest of this component was left out. Read it on its own to see all of it.]"

# What an agent reads in place of content, for each reason a component's content is not returned.
CONTENT_LEFT_OUT = (
    "Its content was left out to keep this answer short. Read it on its own with openedx_get_block_contentstore."
)
NO_TEXT_CONTENT = "This component holds no text content to read here."
UNREADABLE = "This component could not be read."


@dataclass(frozen=True)
class ChildBlock:
    """A block another block holds, as a listing names it.

    Attributes:
        locator: The block's usage key.
        type: The block's type, such as ``html``.
        display_name: The block's title as the author sees it.
    """

    locator: str
    type: str
    display_name: str


async def get_children(client: OpenEdxApiClient, locator: str) -> list[ChildBlock]:
    """Return the blocks a block holds in Studio right now, drafts included.

    Args:
        client: The client that acts as the author.
        locator: The usage key of the block to list.

    Returns:
        The children in the order Studio lists them, empty for a block that holds none.

    Raises:
        LMSRequestError: Studio refuses the request.
        ValueError: Studio's answer does not list the children by usage key.
    """
    answer = await client.get(client.studio_url, f"api/contentstore/v1/container/{quote(locator, safe='')}/children")
    children = answer.get("children")
    if not isinstance(children, list):
        raise ValueError("Studio's answer lists no children")
    listed: list[ChildBlock] = []
    for child in children:
        key = child.get("block_id") if isinstance(child, dict) else None
        if not isinstance(key, str):
            raise ValueError("Studio's answer names a child without a usage key")
        listed.append(ChildBlock(key, str(child.get("block_type") or ""), str(child.get("name") or "")))
    return listed


def _get_outline_node(block: dict[str, Any]) -> dict[str, Any]:
    """Return one block of Studio's outline with only what an agent needs, and its children the same way."""
    child_info = block.get("child_info")
    children = child_info.get("children") if isinstance(child_info, dict) else None
    return {
        "locator": block.get("id"),
        "type": block.get("category"),
        "display_name": block.get("display_name"),
        "has_unpublished_changes": bool(block.get("has_changes")),
        "children": [_get_outline_node(child) for child in children or [] if isinstance(child, dict)],
    }


async def get_draft_outline(client: OpenEdxApiClient, course_id: str) -> dict[str, Any]:
    """Return the course's draft outline from Studio, from the course block down to its units.

    Each block carries its usage key, type, title, whether it has unpublished changes, and its
    children. Units list no components: Studio's outline stops at units.

    Args:
        client: The client that acts as the author.
        course_id: The course key.

    Returns:
        The course block, with the outline nested under ``children``.

    Raises:
        LMSRequestError: Studio refuses the request.
        ValueError: Studio's answer holds no outline.
    """
    answer = await client.get(client.studio_url, f"api/contentstore/v1/course_index/{course_id}")
    course = answer.get("course_structure")
    if not isinstance(course, dict) or not isinstance(course.get("id"), str):
        raise ValueError("Studio's answer holds no course outline")
    return _get_outline_node(course)


async def _get_component_data_or_note(
    client: OpenEdxApiClient, course_id: str, locator: str, reads: asyncio.Semaphore
) -> tuple[str | None, str | None]:
    """Return a component's content as Studio stores it, or why there is none.

    Args:
        client: The client that acts as the author.
        course_id: The course key.
        locator: The component's usage key.
        reads: Limits how many components are read from Studio at once.

    Returns:
        The content and ``None``, or ``None`` and the note an agent reads instead. A read that fails
        is answered with a note, never raised.
    """
    async with reads:
        try:
            answer = await client.get(client.studio_url, get_xblock_endpoint(course_id, locator))
        except (LMSRequestError, AuthenticationError, ClientError, TimeoutError, ValueError) as e:
            logger.warning(f"Could not read a component of a unit for user {client.user_id}: {type(e).__name__}")
            return None, UNREADABLE
    data = answer.get("data")
    if not isinstance(data, str) or not data.strip():
        return None, NO_TEXT_CONTENT
    return data, None


async def get_unit_components(client: OpenEdxApiClient, course_id: str, unit_locator: str) -> list[dict[str, str]]:
    """Return the components a unit holds in Studio, each with its content where there is room.

    Components are read a few at a time. Each one's content is cut to its own limit, with a marker
    where it was cut, and once the unit's content reaches its limit the components after it carry
    a note instead. A component without text content, or one that cannot be read, carries a note.

    Args:
        client: The client that acts as the author.
        course_id: The course key.
        unit_locator: The unit's usage key.

    Returns:
        One entry per component in the unit's order: its ``locator``, ``type`` and ``display_name``,
        then ``content`` or ``content_note``.

    Raises:
        LMSRequestError: Studio refuses to list the unit's components.
        ValueError: Studio's listing cannot be read.
    """
    children = await get_children(client, unit_locator)
    reads = asyncio.Semaphore(STUDIO_CONTENT_READS_AT_ONCE)
    found = await asyncio.gather(
        *(_get_component_data_or_note(client, course_id, child.locator, reads) for child in children)
    )
    components: list[dict[str, str]] = []
    total = 0
    for child, (data, note) in zip(children, found, strict=True):
        entry = asdict(child)
        if data is None:
            entry["content_note"] = note or UNREADABLE
        else:
            content = data
            if len(content) > STUDIO_COMPONENT_CONTENT_MAX_CHARS:
                content = f"{content[:STUDIO_COMPONENT_CONTENT_MAX_CHARS]}\n{CUT_MARKER}"
            if total + len(content) > STUDIO_UNIT_CONTENT_MAX_CHARS:
                entry["content_note"] = CONTENT_LEFT_OUT
            else:
                entry["content"] = content
                total += len(content)
        components.append(entry)
    return components
