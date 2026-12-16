"""Reads a course as its author sees it in Studio: the draft outline, and what a block holds now.

This module was generated with LLM (Claude) assistance.

The LMS serves only what is published. In a Studio session most of what matters is a draft, so
the structure is read from Studio.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from sparkth.plugins.openedx.client import OpenEdxApiClient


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
