"""Undoes what a Compose reply did in a course: removes the blocks it created, puts back those it changed.

This module was generated with LLM (Claude) assistance.
"""

from functools import partial
from uuid import UUID

from aiohttp import ClientError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.lib.change_sets import StoredChangeSet, get_stored_change_set, mark_changes_undone
from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.exceptions import ChangeSetNotFound
from sparkth.plugins.compose.lib.studio import BlockChange, is_block_in_course
from sparkth.plugins.openedx.client import OpenEdxApiClient, get_xblock_endpoint
from sparkth.plugins.openedx.enums import UndoStatus
from sparkth.plugins.openedx.exceptions import CourseAccessCheckFailed
from sparkth.plugins.openedx.sites import get_enabled_site
from sparkth.plugins.openedx.studio.cache import get_author_token_or_none
from sparkth.plugins.openedx.studio.client import StudioAuthorClient, get_session_expired_error
from sparkth.plugins.openedx.studio.course_access import get_verified_course_access
from sparkth.plugins.openedx.studio.reading import get_children
from sparkth.plugins.openedx.studio.restore import get_change_diff, restore_block
from sparkth.plugins.openedx.studio.schemas import (
    ChangeDiffResponse,
    UndoChangesRequest,
    UndoChangesResponse,
    UndoResult,
)

logger = get_logger(__name__)


def _get_blocks(stored: StoredChangeSet, course_key: str, action: ChangeAction) -> dict[str, BlockChange]:
    """Return the blocks of the course a reply created, or changed, by usage key: the only blocks an undo touches."""
    return {
        change.locator: change
        for change in stored.changes
        if change.action == action and is_block_in_course(change.locator, course_key)
    }


async def _open_reply(
    conversation_id: UUID, message_id: int, site_id: str, user_id: int, session: AsyncSession
) -> tuple[StoredChangeSet, str, StudioAuthorClient]:
    """Return a reply's stored change set, its course, and a client that acts as the author in that course.

    Raises:
        ChangeSetNotFound: The caller has no such reply with a change set, or its conversation is
            held at another site or names no course.
        OpenEdxSiteNotFound: The site is no longer registered or enabled.
        StudioSessionExpired: The session has no cached author token.
        CourseAccessDenied: The author may no longer edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio could not confirm the author's access.
    """
    stored = await get_stored_change_set(conversation_id, message_id, user_id, session)
    course_key = stored.course_key
    if stored.site_id != site_id or course_key is None:
        logger.warning(f"Refused a request by user {user_id} of site '{site_id}' on a conversation held elsewhere")
        raise ChangeSetNotFound(_("No changes were found for this reply."))
    site = await get_enabled_site(site_id, session)
    token = await get_author_token_or_none(user_id, site_id)
    if token is None:
        raise get_session_expired_error()
    await get_verified_course_access(course_key, site, user_id)
    return stored, course_key, StudioAuthorClient(site_id, site.lms_url, site.studio_url, token, user_id)


async def _restore_blocks(
    locators: list[str], stored: StoredChangeSet, course_key: str, client: OpenEdxApiClient
) -> dict[str, UndoResult]:
    """Put back the blocks a reply changed. Once Studio stops accepting the author's token, every block left fails."""
    updated = _get_blocks(stored, course_key, ChangeAction.UPDATED)
    created = set(_get_blocks(stored, course_key, ChangeAction.CREATED))
    results: dict[str, UndoResult] = {}
    expired: str | None = None
    for locator in locators:
        change = updated[locator]
        if change.undone:
            results[locator] = UndoResult(locator=locator, status=UndoStatus.ALREADY_UNDONE)
        elif expired is not None:
            results[locator] = UndoResult(locator=locator, status=UndoStatus.FAILED, detail=expired)
        else:
            try:
                results[locator] = await restore_block(
                    client, course_key, change, stored.snapshots.get(locator), created
                )
            except AuthenticationError as e:
                logger.warning(f"Studio stopped accepting the token of user {client.user_id} during an undo")
                expired = e.message
                results[locator] = UndoResult(locator=locator, status=UndoStatus.FAILED, detail=expired)
    return results


def _get_depth(locator: str, created: dict[str, BlockChange]) -> int:
    """Return how many of the blocks a reply created a block sits inside."""
    depth = 0
    parent = created[locator].parent_locator
    # A parent the reply did not create ends the chain. The bound guards against a loop in stored data.
    while parent in created and depth < len(created):
        depth += 1
        parent = created[parent].parent_locator
    return depth


def _get_blocks_inside(locator: str, created: dict[str, BlockChange]) -> set[str]:
    """Return the blocks a reply created inside a block, at any depth. Removing the block removes them too."""
    inside: set[str] = set()
    parents = {locator}
    while parents:
        children = {key for key, change in created.items() if change.parent_locator in parents} - inside
        inside |= children
        parents = children
    return inside


async def _holds_other_content(client: OpenEdxApiClient, locator: str, created: dict[str, BlockChange]) -> bool:
    """Say whether a block holds, at any depth, a block the reply did not create.

    Deleting a block deletes all it holds, so a block that holds anything else must stay.

    Raises:
        LMSRequestError: Studio refuses to list a block's children.
        ValueError: Studio's answer cannot be read.
    """
    for child in await get_children(client, locator):
        if child.locator not in created or await _holds_other_content(client, child.locator, created):
            return True
    return False


async def _delete_block(
    client: OpenEdxApiClient, course_key: str, locator: str, created: dict[str, BlockChange]
) -> UndoResult:
    """Remove one block from Studio and say what became of it.

    The block is removed only when everything it holds now is something the reply created.

    Raises:
        AuthenticationError: Studio no longer accepts the author's token.
    """
    try:
        if await _holds_other_content(client, locator, created):
            logger.info(f"Kept a block of user {client.user_id} that now holds content its reply did not create")
            detail = _(
                "This block now holds content that this reply did not create. "
                "Remove it in Studio if you still want it gone."
            )
            return UndoResult(locator=locator, status=UndoStatus.FAILED, detail=str(detail))
        await client.delete(client.studio_url, get_xblock_endpoint(course_key, locator))
    except LMSRequestError as e:
        if e.status_code == 404:
            return UndoResult(locator=locator, status=UndoStatus.ALREADY_GONE)
        logger.error(
            f"Studio answered {e.status_code} to the removal of a block Compose created (user {client.user_id})"
        )
    except (ClientError, TimeoutError, ValueError) as e:
        logger.error(f"Could not ask Studio to remove a block Compose created: {type(e).__name__}")
    else:
        return UndoResult(locator=locator, status=UndoStatus.UNDONE)
    detail = str(_("Studio could not remove this block. Try again, or delete it in Studio."))
    return UndoResult(locator=locator, status=UndoStatus.FAILED, detail=detail)


async def _delete_blocks(
    locators: list[str], created: dict[str, BlockChange], course_key: str, client: OpenEdxApiClient
) -> dict[str, UndoResult]:
    """Remove the blocks a reply created from Studio, children before their parents.

    A block already marked undone, or inside a block removed here, is not asked for again. A block
    that now holds anything the reply did not create is kept. Once Studio stops accepting the
    author's token, every block left fails with that reason.

    Args:
        locators: The usage keys to remove, each one a block the reply created.
        created: The blocks the reply created, by usage key.
        course_key: The course the blocks belong to.
        client: The client that acts as the author.

    Returns:
        One result per usage key.
    """
    results: dict[str, UndoResult] = {}
    gone = {locator for locator, change in created.items() if change.undone}
    expired: str | None = None
    for locator in sorted(locators, key=partial(_get_depth, created=created), reverse=True):
        if locator in gone:
            results[locator] = UndoResult(locator=locator, status=UndoStatus.ALREADY_GONE)
        elif expired is not None:
            results[locator] = UndoResult(locator=locator, status=UndoStatus.FAILED, detail=expired)
        else:
            try:
                results[locator] = await _delete_block(client, course_key, locator, created)
            except AuthenticationError as e:
                logger.warning(f"Studio stopped accepting the token of user {client.user_id} during an undo")
                expired = e.message
                results[locator] = UndoResult(locator=locator, status=UndoStatus.FAILED, detail=expired)
        if results[locator].status is not UndoStatus.FAILED:
            gone |= {locator} | _get_blocks_inside(locator, created)
    return results


async def undo_changes(
    request: UndoChangesRequest, site_id: str, user_id: int, session: AsyncSession
) -> UndoChangesResponse:
    """Undo what a reply did in the author's course, and record which changes no longer stand.

    Only a block the named reply lists as created, in the course its conversation is about, is ever
    removed, and only while everything it holds in Studio is something that reply created. Removing
    a block also removes what the reply created inside it, so those changes are marked undone with
    it. A block the reply changed is put back as it was, unless it changed after the reply. Any
    other usage key is answered as not in the change set. What could be undone stays undone when
    another block fails.

    Args:
        request: The reply and the blocks to undo.
        site_id: The id of the Open edX site the caller's Studio session belongs to.
        user_id: The Sparkth user the author signed in as, who must own the conversation.
        session: The database session to read and write through.

    Returns:
        One result per distinct block asked for, and the reply's change set as it is now stored.

    Raises:
        ChangeSetNotFound: The caller has no such reply with a change set, or its conversation is
            held at another site or names no course.
        OpenEdxSiteNotFound: The site is no longer registered or enabled.
        StudioSessionExpired: The session has no cached author token.
        CourseAccessDenied: The author may no longer edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio could not confirm the author's access.
    """
    stored, course_key, studio = await _open_reply(
        request.conversation_id, request.message_id, site_id, user_id, session
    )
    created = _get_blocks(stored, course_key, ChangeAction.CREATED)
    updated = _get_blocks(stored, course_key, ChangeAction.UPDATED)
    locators = list(dict.fromkeys(request.locators))
    async with studio as client:
        deleted = await _delete_blocks([key for key in locators if key in created], created, course_key, client)
        # After the deletions, so a unit's order is put back once the blocks the reply added are gone.
        restored = await _restore_blocks([key for key in locators if key in updated], stored, course_key, client)

    removed = {locator for locator, result in deleted.items() if result.status is not UndoStatus.FAILED}
    undone = removed.union(*(_get_blocks_inside(locator, created) for locator in removed))
    # A changed block that is gone was never put back, so its change is not marked undone.
    undone |= {locator for locator, result in restored.items() if result.status is UndoStatus.UNDONE}
    not_listed = str(_("Compose did not create or change this block in this reply."))
    rejected = UndoStatus.NOT_IN_CHANGE_SET
    found = {**deleted, **restored}
    results = [
        found.get(locator) or UndoResult(locator=locator, status=rejected, detail=not_listed) for locator in locators
    ]
    changes = await mark_changes_undone(request.conversation_id, request.message_id, user_id, undone, session)
    logger.info(f"User {user_id} undid {len(removed)} of {len(locators)} blocks of a reply on site '{site_id}'")
    return UndoChangesResponse(results=results, change_set=changes)


async def get_studio_change_diff(
    conversation_id: UUID, message_id: int, locator: str, site_id: str, user_id: int, session: AsyncSession
) -> ChangeDiffResponse:
    """Return a block a reply changed as it was before the reply and as Studio holds it now.

    Args:
        conversation_id: The conversation the reply belongs to.
        message_id: The id of the reply.
        locator: The usage key of the changed block.
        site_id: The id of the Open edX site the caller's Studio session belongs to.
        user_id: The Sparkth user the author signed in as, who must own the conversation.
        session: The database session to read through.

    Returns:
        The changed fields before and now.

    Raises:
        ChangeSetNotFound: The reply did not change that block, the caller has no such reply, or
            its conversation is held at another site.
        OpenEdxSiteNotFound: The site is no longer registered or enabled.
        StudioSessionExpired: The session has no cached author token.
        CourseAccessDenied: The author may no longer edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio could not confirm the author's access, or answer for the block.
    """
    stored, course_key, studio = await _open_reply(conversation_id, message_id, site_id, user_id, session)
    change = _get_blocks(stored, course_key, ChangeAction.UPDATED).get(locator)
    record = stored.snapshots.get(locator)
    if change is None or not isinstance(record, dict) or not isinstance(record.get("before"), dict):
        await studio.close()
        raise ChangeSetNotFound(_("No change was found for this block in this reply."))
    async with studio as client:
        try:
            return await get_change_diff(client, course_key, change, record)
        except (LMSRequestError, ClientError, TimeoutError, ValueError) as e:
            logger.error(f"Could not read a block Compose changed for its review: {type(e).__name__}")
            raise CourseAccessCheckFailed(_("Studio could not answer for this block. Try again.")) from e
