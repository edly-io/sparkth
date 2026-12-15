"""Says whether a Studio author may still use Compose in a course, asking Studio again when the answer is old.

This module was generated with LLM (Claude) assistance.
"""

from sparkth.lib.db import session_scope
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.openedx.exceptions import CourseAccessCheckFailed
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.studio.access import CourseAccess, ensure_compose_allowed, get_course_access
from sparkth.plugins.openedx.studio.accounts import get_identity_or_none
from sparkth.plugins.openedx.studio.cache import (
    get_author_token_or_none,
    get_cached_course_access_or_none,
    store_course_access,
)
from sparkth.plugins.openedx.studio.client import get_session_expired_error

logger = get_logger(__name__)


async def get_verified_course_access(course_key: str, site: OpenEdxSite, user_id: int) -> CourseAccess:
    """Return Studio's answer that lets ``user_id`` use Compose in ``course_key``.

    A cached answer is reused. Without one, Studio is asked again with the author's cached token
    and the answer is cached. Only an answer that allows Compose is ever cached or returned. No
    database session is held while Studio is asked.

    Args:
        course_key: The course to check.
        site: The Open edX site the author's session belongs to.
        user_id: The Sparkth user the author signed in as.

    Returns:
        The access answer, with the course's settings.

    Raises:
        StudioSessionExpired: No answer is cached and the session has no author token to ask with.
        CourseAccessDenied: The author may not edit the course, or Studio does not know it.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio cannot be reached, or answers for another user.
    """
    cached = await get_cached_course_access_or_none(user_id, site.id, course_key)
    if cached is not None:
        ensure_compose_allowed(cached)
        return cached

    token = await get_author_token_or_none(user_id, site.id)
    if token is None:
        raise get_session_expired_error()
    access = await get_course_access(site, course_key, token)
    async with session_scope() as session:
        identity = await get_identity_or_none(site.id, access.lms_user_id, session)
    if identity is None or identity.user_id != user_id:
        logger.error(f"Open edX site '{site.id}' answered the course access check for another user")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course"))
    ensure_compose_allowed(access)
    await store_course_access(access, user_id, site.id)
    return access
