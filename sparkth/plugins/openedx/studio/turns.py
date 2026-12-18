"""Tells Compose what a Studio session lets one turn do.

This module was generated with LLM (Claude) assistance.
"""

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.i18n import _
from sparkth.plugins.compose.lib.studio import SiteAIKey, StudioTurnContext, StudioTurnGrant
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.exceptions import StudioSessionsDisabled
from sparkth.plugins.openedx.sites import get_enabled_site
from sparkth.plugins.openedx.studio.cache import get_author_token_or_none
from sparkth.plugins.openedx.studio.client import get_session_expired_error
from sparkth.plugins.openedx.studio.course_access import get_verified_course_access


async def authorize_studio_turn(
    site_id: str, context: StudioTurnContext | None, user_id: int, session: AsyncSession
) -> StudioTurnGrant:
    """Check a turn sent in a Studio session and return what the session grants it.

    Studio sessions must still be switched on, the site still enabled, and the session must still
    hold the author's token. A turn that names a course is checked against Studio's access answer
    for that course, asked again when the cached one has expired.

    Args:
        site_id: The id of the Open edX site the session belongs to.
        context: Where in a course the author is, or ``None`` for a turn that names no course.
        user_id: The Sparkth user the author signed in as.
        session: The database session the site is read through.

    Returns:
        The site's AI key, if it has one, and whether the turn may attach documents.

    Raises:
        StudioSessionsDisabled: Studio sessions were switched off after the session opened.
        OpenEdxSiteNotFound: The site is no longer registered or enabled.
        StudioSessionExpired: The session has no cached author token.
        CourseAccessDenied: The author may not edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio could not confirm the author's access.
    """
    if not get_openedx_settings().studio_sessions_enabled:
        raise StudioSessionsDisabled(_("Studio sessions are switched off"))
    site = await get_enabled_site(site_id, session)
    if await get_author_token_or_none(user_id, site_id) is None:
        raise get_session_expired_error()

    allows_documents = True
    if context is not None:
        access = await get_verified_course_access(context.course_key, site, user_id)
        allows_documents = access.settings.allow_documents

    ai_key = None
    if site.llm_config_id is not None and site.service_user_id is not None:
        ai_key = SiteAIKey(site.llm_config_id, site.service_user_id)
    return StudioTurnGrant(site_id, ai_key, allows_documents)
