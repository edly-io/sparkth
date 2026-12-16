"""REST routes of the Open edX plugin.

This module was generated with LLM (Claude) assistance.
"""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.analytics import LoginMethod, emit_event
from sparkth.lib.auth import get_current_user_id
from sparkth.lib.db import get_async_session
from sparkth.lib.i18n import _
from sparkth.lib.models import utc_now
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.plugins.compose.lib.studio import BLOCK_KEY_PATTERN
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.exceptions import StudioSessionRequired, StudioSessionsDisabled
from sparkth.plugins.openedx.studio.schemas import (
    ChangeDiffResponse,
    StudioSessionRequest,
    StudioSessionResponse,
    StudioSessionUser,
    UndoChangesRequest,
    UndoChangesResponse,
)
from sparkth.plugins.openedx.studio.session import create_studio_session, get_studio_site_id_or_none
from sparkth.plugins.openedx.studio.undo import get_studio_change_diff, undo_changes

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


@router.post(
    "/studio/changes/undo",
    response_model=UndoChangesResponse,
    dependencies=[
        # The caller is a signed-in Sparkth user, so the route is gated like every other plugin route.
        Depends(PLUGIN_USE.require_for_object(PLUGIN, OPENEDX_PLUGIN_NAME)),
        Depends(require_studio_sessions_enabled),
    ],
)
async def undo_studio_changes(
    body: UndoChangesRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
) -> UndoChangesResponse:
    """Remove blocks a Compose reply created from the author's course, from a Studio session.

    Only blocks the reply lists as created are removed, children before their parents. Each block
    asked for gets its own result, so some may be removed while others are not, and the reply's
    stored change set records which changes are undone.

    - Raises StudioSessionsDisabled while Studio sessions are switched off.
    - Raises StudioSessionRequired when the request does not come from a Studio session.
    - Raises ChangeSetNotFound when the caller has no such reply, or its conversation is held at another site.
    - Raises OpenEdxSiteNotFound for a site that is no longer registered or enabled.
    - Raises StudioSessionExpired when the session no longer holds the author's token.
    - Raises CourseAccessDenied when the author may no longer edit the course.
    - Raises ComposeDisabledForCourse when Compose is switched off for the course.
    - Raises CourseAccessCheckFailed when Studio cannot confirm the author's access.
    """
    site_id = get_studio_site_id_or_none()
    if site_id is None:
        raise StudioSessionRequired(_("Changes can only be undone from Open edX Studio."))
    return await undo_changes(body, site_id, user_id, session)


@router.get(
    "/studio/changes/diff",
    response_model=ChangeDiffResponse,
    dependencies=[
        Depends(PLUGIN_USE.require_for_object(PLUGIN, OPENEDX_PLUGIN_NAME)),
        Depends(require_studio_sessions_enabled),
    ],
)
async def get_studio_change_review(
    conversation_id: UUID,
    message_id: Annotated[int, Query(gt=0)],
    locator: Annotated[str, Query(pattern=BLOCK_KEY_PATTERN, max_length=255)],
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
) -> ChangeDiffResponse:
    """Show a block a Compose reply changed as it was before the reply and as it is now, from a Studio session.

    Only the fields the reply changed are shown, besides the block's title.

    - Raises StudioSessionsDisabled while Studio sessions are switched off.
    - Raises StudioSessionRequired when the request does not come from a Studio session.
    - Raises ChangeSetNotFound when the reply did not change that block, or is not the caller's reply at this site.
    - Raises OpenEdxSiteNotFound for a site that is no longer registered or enabled.
    - Raises StudioSessionExpired when the session no longer holds the author's token.
    - Raises CourseAccessDenied when the author may no longer edit the course.
    - Raises ComposeDisabledForCourse when Compose is switched off for the course.
    - Raises CourseAccessCheckFailed when Studio cannot confirm the author's access or answer for the block.
    """
    site_id = get_studio_site_id_or_none()
    if site_id is None:
        raise StudioSessionRequired(_("Changes can only be reviewed from Open edX Studio."))
    return await get_studio_change_diff(conversation_id, message_id, locator, site_id, user_id, session)
