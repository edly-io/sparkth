"""REST routes of the Open edX plugin.

This module was generated with LLM (Claude) assistance.
"""

from typing import cast

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.analytics import LoginMethod, emit_event
from sparkth.lib.db import get_async_session
from sparkth.lib.i18n import _
from sparkth.lib.models import utc_now
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.exceptions import StudioSessionsDisabled
from sparkth.plugins.openedx.studio.schemas import StudioSessionRequest, StudioSessionResponse, StudioSessionUser
from sparkth.plugins.openedx.studio.session import create_studio_session

router = APIRouter()


def require_studio_sessions_enabled() -> None:
    """Let the request through only while Studio sessions are switched on.

    Raises:
        StudioSessionsDisabled: Studio sessions are switched off.
    """
    if not get_openedx_settings().studio_sessions_enabled:
        raise StudioSessionsDisabled(_("Studio sessions are switched off"))


@router.post(
    "/studio/session",
    response_model=StudioSessionResponse,
    dependencies=[Depends(require_studio_sessions_enabled)],
)
async def create_session(
    body: StudioSessionRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_async_session),
) -> StudioSessionResponse:
    """Open a Studio session for the author whose JWT the body carries, or refresh their live one.

    Called by Studio without a Sparkth token: the author's JWT, signed by a registered Open edX
    site, is the credential. The reply carries a Sparkth token that expires no later than that JWT.
    Emits ``user.registered`` when the call creates the account and ``user.logged_in`` when it
    starts a session, both after the reply is sent.

    - Raises StudioSessionsDisabled while Studio sessions are switched off.
    - Raises OpenEdxSiteNotFound for a site that is not registered or is disabled.
    - Raises InvalidAuthorToken for a JWT the site did not sign, or one about to expire.
    - Raises AuthorEmailNotVerified when the site has not verified the author's email.
    - Raises AuthorEmailAlreadyRegistered when a new author's email already belongs to an account.
    - Raises CourseAccessDenied when the author may not edit the course.
    - Raises ComposeDisabledForCourse when Compose is switched off for the course.
    - Raises CourseAccessCheckFailed when Studio cannot confirm the author's access.
    - Raises AuthorEmailTooLong when a new author's email is longer than an account can hold.
    - Raises StudioSessionStoreUnavailable when the cache cannot keep the session.
    """
    studio_session = await create_studio_session(body, session)
    user = studio_session.user
    user_id = str(user.id)

    if studio_session.registered:
        background_tasks.add_task(
            emit_event,
            "user.registered",
            1,
            {"method": LoginMethod.OPENEDX},
            actor_id=user_id,
            occurred_at=user.created_at,
        )
    if studio_session.started:
        background_tasks.add_task(
            emit_event,
            "user.logged_in",
            1,
            {"method": LoginMethod.OPENEDX},
            actor_id=user_id,
            occurred_at=utc_now(),
        )

    return StudioSessionResponse(
        access_token=studio_session.access_token,
        expires_at=studio_session.expires_at,
        user=StudioSessionUser(id=cast(int, user.id), username=user.username, name=user.name),
        site_id=studio_session.site_id,
    )
