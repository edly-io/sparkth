"""Opens the Open edX client of a Studio session's tool, after checking what the tool is about to do.

This module was generated with LLM (Claude) assistance.
"""

from sparkth.lib.db import session_scope
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.lib.enums import StudioSurface
from sparkth.plugins.compose.lib.studio import StudioTurn, get_studio_turn_or_none, is_block_in_course
from sparkth.plugins.openedx.client import OpenEdxApiClient
from sparkth.plugins.openedx.exceptions import (
    ComposeDisabledForCourse,
    CourseAccessCheckFailed,
    CourseAccessDenied,
    OpenEdxSiteNotFound,
    StudioToolRefused,
)
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.sites import get_enabled_site
from sparkth.plugins.openedx.studio.cache import get_author_token_or_none
from sparkth.plugins.openedx.studio.client import StudioAuthorClient, get_session_expired_error
from sparkth.plugins.openedx.studio.course_access import get_verified_course_access
from sparkth.plugins.openedx.studio.edits import get_parent_or_none
from sparkth.plugins.openedx.studio.policy import CourseAction, CourseCall, get_write_refusal_or_none

logger = get_logger(__name__)

# What an agent reads, and passes on to the author, when a Studio session refuses its tool call.
SITE_UNAVAILABLE = "Compose is not available for this Open edX site. Nothing was created or changed."
NO_COURSE_IN_SCOPE = (
    "No course is open for this message, so Compose cannot read or change any course. Ask the "
    "author to send the message from a course page in Studio."
)
ANOTHER_COURSE = (
    "In Studio, Compose works only in the course that is open in Studio, {course}. It cannot read "
    "or change any other course."
)
BLOCK_OF_ANOTHER_COURSE = (
    "The block {locator} does not belong to the course that is open in Studio, {course}. Compose "
    "works only in that course."
)
ACTIVITIES_OFF = (
    "Activities are switched off for this course in its Compose settings, so none was added. A "
    "course administrator can switch them on in Studio."
)


async def _get_parent_to_check_or_none(call: CourseCall, turn: StudioTurn, client: OpenEdxApiClient) -> str | None:
    """Return the parent of the block a call changes, when the page's rule depends on it.

    On a unit page a block that existed before the turn may change only when it sits in the open
    unit, so its parent is looked up, once per turn. Any other call needs no parent.

    Raises:
        LMSRequestError: Studio refuses to answer for the block.
    """
    locator = call.locator
    unit = turn.context.block_key
    if (
        call.action is not CourseAction.UPDATE
        or turn.context.surface is not StudioSurface.UNIT
        or locator is None
        or locator == unit
        or locator in turn.get_created_locators()
    ):
        return None
    record = turn.snapshots.get(locator)
    if record is not None:
        parent = record.get("parent")
        return parent if isinstance(parent, str) else None
    return await get_parent_or_none(client, call.course_id, locator)


async def authorize_course_call(call: CourseCall, site: OpenEdxSite, user_id: int, client: OpenEdxApiClient) -> None:
    """Refuse a tool's call that a Studio session may not make.

    The call must name the course the turn was sent from, and only blocks of that course. The
    author must still be allowed to use Compose there. The course's settings and the page the
    turn was sent from then decide what may be written.

    Args:
        call: What the tool is about to do.
        site: The Open edX site the session belongs to.
        user_id: The Sparkth user the author signed in as.
        client: The client that acts as the author, to look up what the page's rule needs.

    Raises:
        StudioToolRefused: The call is refused. The message says why, for the agent to pass on.
        StudioSessionExpired: The author's access must be checked again and the session has no token.
        LMSRequestError: Studio refuses to say where the changed block sits.
    """
    turn = get_studio_turn_or_none()
    if turn is None:
        raise StudioToolRefused(NO_COURSE_IN_SCOPE)
    course_key = turn.context.course_key
    if call.course_id != course_key:
        logger.warning(f"Refused a tool call of user {user_id} outside the course in scope on site '{site.id}'")
        raise StudioToolRefused(ANOTHER_COURSE.format(course=course_key))
    if call.locator is not None and not is_block_in_course(call.locator, course_key):
        logger.warning(f"Refused a tool call of user {user_id} on a block outside the course on site '{site.id}'")
        raise StudioToolRefused(BLOCK_OF_ANOTHER_COURSE.format(locator=call.locator, course=course_key))

    try:
        access = await get_verified_course_access(course_key, site, user_id)
    except (CourseAccessDenied, ComposeDisabledForCourse, CourseAccessCheckFailed) as e:
        logger.warning(f"Refused a tool call of user {user_id} on site '{site.id}': {type(e).__name__}")
        raise StudioToolRefused(f"{e}. Nothing was created or changed.") from e

    if call.is_activity and not access.settings.allow_activities:
        raise StudioToolRefused(ACTIVITIES_OFF)
    refusal = get_write_refusal_or_none(call, turn, await _get_parent_to_check_or_none(call, turn, client))
    if refusal is not None:
        logger.info(f"Refused a {call.action} by user {user_id} on site '{site.id}': not allowed from this page")
        raise StudioToolRefused(refusal)


async def open_studio_client(site_id: str, user_id: int, call: CourseCall | None) -> StudioAuthorClient:
    """Build the client of a Studio session's tool, which acts as the author with their cached token.

    Args:
        site_id: The id of the Open edX site the session belongs to.
        user_id: The Sparkth user the author signed in as.
        call: What the tool is about to do in a course, checked first, or ``None`` for a tool that
            works in no course.

    Returns:
        The client. The caller closes it.

    Raises:
        StudioToolRefused: The site is no longer enabled, or the call is refused.
        StudioSessionExpired: The session has no cached author token.
        LMSRequestError: Studio refuses to say where a changed block sits.
    """
    try:
        # Closed before Studio is asked anything, so no database connection waits on the network.
        async with session_scope() as session:
            site = await get_enabled_site(site_id, session)
    except OpenEdxSiteNotFound as e:
        logger.warning(f"A Studio session of user {user_id} names Open edX site '{site_id}', which is not enabled")
        raise StudioToolRefused(SITE_UNAVAILABLE) from e
    token = await get_author_token_or_none(user_id, site_id)
    if token is None:
        raise get_session_expired_error()
    client = StudioAuthorClient(site_id, site.lms_url, site.studio_url, token, user_id)
    is_authorized = False
    try:
        if call is not None:
            await authorize_course_call(call, site, user_id, client)
        is_authorized = True
    finally:
        if not is_authorized:
            await client.close()
    return client
