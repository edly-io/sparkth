"""Puts back blocks a Compose reply changed, and shows what it changed, from what was kept about each change.

This module was generated with LLM (Claude) assistance.
"""

from typing import Any

from aiohttp import ClientError

from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.lib.studio import BlockChange
from sparkth.plugins.openedx.client import OpenEdxApiClient, get_xblock_endpoint
from sparkth.plugins.openedx.enums import UndoStatus
from sparkth.plugins.openedx.studio.edits import (
    CONTENT_FIELDS,
    BlockState,
    get_block_state,
    get_fingerprint,
    get_portable_data,
    get_state_from_record,
)
from sparkth.plugins.openedx.studio.reading import get_children
from sparkth.plugins.openedx.studio.schemas import BlockView, ChangeDiffResponse, ChildView, UndoResult

logger = get_logger(__name__)


def _get_restore_failed_result(locator: str) -> UndoResult:
    """Return the result of a block Studio could not put back, with the sentence the author reads.

    Args:
        locator: The block's usage key.

    Returns:
        The failed result.
    """
    detail = str(_("Studio could not restore this block. Try again, or change it back in Studio."))
    return UndoResult(locator=locator, status=UndoStatus.FAILED, detail=detail)


async def _is_gone(client: OpenEdxApiClient, locator: str, parent: str | None) -> bool:
    """Say whether a block Studio would not answer for is gone: its parent no longer holds it.

    Studio answers 500, not 404, for a block it does not hold, so the parent is asked instead.

    Args:
        client: The client that acts as the author.
        locator: The block's usage key.
        parent: The block's parent when the change was made, or ``None`` when it is not known.

    Returns:
        Whether the parent was listed and no longer holds the block. A parent that cannot be
        listed, or none known, answers no.
    """
    if parent is None:
        return False
    try:
        return locator not in {child.locator for child in await get_children(client, parent)}
    except (LMSRequestError, ClientError, TimeoutError, ValueError) as e:
        logger.warning(f"Could not list a block's parent to tell whether the block is gone: {type(e).__name__}")
        return False


def _has_changed_since(current: BlockState, change: BlockChange, after: dict[str, Any], created: set[str]) -> bool:
    """Say whether any field the reply changed holds something else now than when the reply ended.

    A unit's order leaves out a block the reply created that is gone now, and expects one it added
    after the reorder at the end, where Studio puts a new block. So undoing one first, or adding one
    later, never stops the order from being put back, and moving one since does.
    """
    for name in change.changed_fields or []:
        if name == "children":
            now = current.get_field("children")
            reordered = after.get("children") or []
            kept = [locator for locator in reordered if locator in now or locator not in created]
            added = [locator for locator in now if locator in created and locator not in reordered]
            if now != kept + added:
                return True
        elif get_fingerprint(current.get_field(name)) != after.get(name):
            return True
    return False


def _get_restore_body(change: BlockChange, before: BlockState, current: BlockState, course_key: str) -> dict[str, Any]:
    """Return the change that puts back each field the reply changed, as Studio takes it.

    A unit's components go back to their order, and any component the reply added and kept stays,
    at the end, since Studio refuses an order that leaves a component out.

    Raises:
        ValueError: The block had no content before, which Studio cannot set back.
    """
    body: dict[str, Any] = {}
    metadata: dict[str, Any] = {}
    for name in change.changed_fields or []:
        if name == "data":
            if not before.data:
                raise ValueError("Studio cannot set content back to empty")
            body["data"] = get_portable_data(before.data, course_key)
            if change.block_type == "problem":
                metadata["markdown"] = before.settings.get("markdown")
                metadata["markdown_edited"] = before.settings.get("markdown_edited")
        elif name == "display_name":
            metadata["display_name"] = before.display_name
        elif name == "children":
            now = current.get_field("children")
            earlier = before.get_field("children")
            body["children"] = [key for key in earlier if key in now] + [key for key in now if key not in earlier]
        else:
            metadata[name] = before.settings.get(name)
    if metadata:
        body["metadata"] = metadata
    return body


async def restore_block(
    client: OpenEdxApiClient, course_key: str, change: BlockChange, record: dict[str, Any] | None, created: set[str]
) -> UndoResult:
    """Put back the fields a reply changed in a block that existed before it, and say what became of it.

    Nothing is written when the block changed after the reply.

    Args:
        client: The client that acts as the author.
        course_key: The course the block belongs to.
        change: The reply's change to the block.
        record: What was kept about the change, or ``None`` when nothing was.
        created: The usage keys of the blocks the reply created.

    Returns:
        The block's result.

    Raises:
        AuthenticationError: Studio no longer accepts the author's token.
    """
    locator = change.locator
    if record is None or not isinstance(record.get("before"), dict):
        logger.error(f"A reply's change to a block has no record to restore it from (user {client.user_id})")
        return _get_restore_failed_result(locator)
    before = get_state_from_record(record["before"])
    try:
        current = await get_block_state(client, course_key, locator)
    except LMSRequestError as e:
        if e.status_code == 404 or await _is_gone(client, locator, record.get("parent")):
            return UndoResult(locator=locator, status=UndoStatus.ALREADY_GONE)
        logger.error(f"Studio answered {e.status_code} for a block Compose changed (user {client.user_id})")
        return _get_restore_failed_result(locator)
    except (ClientError, TimeoutError, ValueError) as e:
        logger.error(f"Could not read a block Compose changed: {type(e).__name__}")
        return _get_restore_failed_result(locator)

    if _has_changed_since(current, change, dict(record.get("after") or {}), created):
        logger.info(f"Kept a block of user {client.user_id} that changed after its reply")
        detail = _(
            "This block was changed after this reply, so it was left as it is. "
            "Change it back in Studio if you still want the earlier version."
        )
        return UndoResult(locator=locator, status=UndoStatus.FAILED, detail=str(detail))
    try:
        body = _get_restore_body(change, before, current, course_key)
        await client.patch(client.studio_url, get_xblock_endpoint(course_key, locator), body)
    except LMSRequestError as e:
        logger.error(f"Studio answered {e.status_code} to the restore of a block Compose changed")
        return _get_restore_failed_result(locator)
    except (ClientError, TimeoutError, ValueError) as e:
        logger.error(f"Could not restore a block Compose changed: {type(e).__name__}")
        return _get_restore_failed_result(locator)
    return UndoResult(locator=locator, status=UndoStatus.UNDONE)


def _get_block_view(state: BlockState, fields: list[str]) -> BlockView:
    """Return a block's state as a review shows it: its title, and only the other fields that were changed."""
    settings = {name: state.settings.get(name) for name in fields if name not in CONTENT_FIELDS}
    children = None
    if "children" in fields:
        children = [
            ChildView(locator=c.locator, type=c.type, display_name=c.display_name) for c in state.children or []
        ]
    return BlockView(
        display_name=state.title,
        data=state.data if "data" in fields else None,
        settings=settings,
        children=children,
    )


async def get_change_diff(
    client: OpenEdxApiClient, course_key: str, change: BlockChange, record: dict[str, Any]
) -> ChangeDiffResponse:
    """Return a block a reply changed as it was before the reply and as Studio holds it now.

    Args:
        client: The client that acts as the author.
        course_key: The course the block belongs to.
        change: The reply's change to the block.
        record: What was kept about the change.

    Returns:
        The changed fields before and now. ``after`` is absent when the block is gone.

    Raises:
        AuthenticationError: Studio no longer accepts the author's token.
        LMSRequestError: Studio could not answer for a block it still holds.
        ValueError: Studio's answer cannot be read.
    """
    fields = list(change.changed_fields or [])
    before = _get_block_view(get_state_from_record(record["before"]), fields)
    try:
        after: BlockView | None = _get_block_view(await get_block_state(client, course_key, change.locator), fields)
    except LMSRequestError as e:
        if e.status_code != 404 and not await _is_gone(client, change.locator, record.get("parent")):
            raise
        after = None
    return ChangeDiffResponse(
        locator=change.locator, block_type=change.block_type, changed_fields=fields, before=before, after=after
    )
