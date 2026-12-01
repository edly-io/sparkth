"""The permission check for a launch whose token carries no Sparkth session.

A preview token names the Sparkth user it was minted for, so it is checked for that user. Every other
token comes from the LMS, whose learners and authors have no Sparkth account, so it is checked for the
built-in LMS account. An answer is kept in the shared cache for a short time, so checking the same launch
again within it, from any worker, reads no permissions.
"""

from typing import cast

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit.context import UserActor, bind_audit_actor
from sparkth.lib.cache import get_cache_service
from sparkth.lib.db import session_scope
from sparkth.lib.log import get_logger
from sparkth.lib.models import User
from sparkth.lib.settings import get_settings
from sparkth.plugins.pxc.activities import activity_names, parse_activity_id
from sparkth.plugins.pxc.constants import (
    PXC_LAUNCH_ANSWER_CACHE_PREFIX,
    PXC_LAUNCH_ANSWER_TTL_SECONDS,
    PXC_LMS_USERNAME,
    PXC_MAX_USER_ID,
    PXC_NOT_PERMITTED_MESSAGE,
    PXC_PREVIEW_COURSE_ID,
    PXC_PREVIEW_USER_PREFIX,
)
from sparkth.plugins.pxc.exceptions import PxcActivityNotPermitted
from sparkth.plugins.pxc.permissions import get_launch_permissions, has_launch_permission, record_launch_denial
from sparkth.plugins.pxc.store import get_activity
from sparkth.plugins.pxc.tokens import LaunchClaims

logger = get_logger(__name__)


def _get_preview_user_id(learner_id: str) -> int | None:
    """Return the Sparkth user id a preview token's learner id names, or None if it names none.

    A learner id names no user when it lacks the preview prefix, is not a decimal number, or is past the
    largest id a user can have.
    """
    digits = learner_id.removeprefix(PXC_PREVIEW_USER_PREFIX)
    if digits == learner_id or not (digits.isascii() and digits.isdecimal()) or len(digits) > len(str(PXC_MAX_USER_ID)):
        return None
    user_id = int(digits)
    return user_id if user_id <= PXC_MAX_USER_ID else None


async def _get_launch_account(session: AsyncSession, claims: LaunchClaims, is_preview: bool) -> User | None:
    """Return the account this token is checked for, or None when there is none or it is soft-deleted.

    A preview token is checked for the user it names, and every other token for the LMS account.
    """
    if is_preview:
        user_id = _get_preview_user_id(claims.user_id)
        account = None if user_id is None else await session.get(User, user_id)
    else:
        # TODO: map each LMS account to its own Sparkth account, one to one, and check that account.
        account = (await session.exec(select(User).where(User.username == PXC_LMS_USERNAME))).first()
    if account is None or account.is_deleted:
        return None
    return account


async def _get_activity_owner_id(session: AsyncSession, activity: str) -> int | None:
    """Return the id of the user who owns the activity, or None for a bundled one.

    Raises:
        PxcActivityNotFound: if the name is not a bundled activity and no generated activity has that id.
    """
    if activity in activity_names():
        return None
    return (await get_activity(session, parse_activity_id(activity))).owner_user_id


async def _check_launch(claims: LaunchClaims, is_preview: bool) -> bool:
    """Whether the token's account may launch the activity at the token's level; a refusal is recorded.

    Raises:
        PxcActivityNotFound: if the token names no activity.
    """
    level = claims.permission
    async with session_scope() as session:
        owner_user_id = await _get_activity_owner_id(session, claims.activity)
        account = await _get_launch_account(session, claims, is_preview)
        permitted = account is not None and await has_launch_permission(
            session, level, owner_user_id, cast(int, account.id)
        )
    if permitted:
        return True
    if account is not None:
        bind_audit_actor(UserActor(str(account.id), account.username))
    logger.warning(
        "PXC launch at level %s of activity %s denied for account %s",
        level.value,
        claims.activity,
        None if account is None else account.id,
    )
    await record_launch_denial(level, owner_user_id)
    return False


async def require_launch_access(claims: LaunchClaims) -> None:
    """Require the token's account to hold a permission that allows the launch, reusing a recent answer.

    A preview token is answered for the user it names, and every other token for the LMS account. A
    refusal is recorded once per answer, not on each reuse.

    Raises:
        PxcActivityNotFound: if the token names no activity; nothing is remembered.
        PxcActivityNotPermitted: if the account holds no permission that allows the launch.
    """
    level = claims.permission
    is_preview = claims.course_id == PXC_PREVIEW_COURSE_ID
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    key = cache.make_key(
        PXC_LAUNCH_ANSWER_CACHE_PREFIX,
        "preview" if is_preview else "lms",
        claims.user_id if is_preview else PXC_LMS_USERNAME,
        level.value,
        claims.activity,
    )
    # ponytail: requests for one key arriving on any worker before its first answer is stored each run the
    # check and each record a denial; share one in-flight answer per key if that matters.
    answer = await cache.get(key)
    if answer is None:
        permitted = await _check_launch(claims, is_preview)
        await cache.set(key, "1" if permitted else "0", PXC_LAUNCH_ANSWER_TTL_SECONDS)
    else:
        permitted = answer == "1"
    if not permitted:
        needed = get_launch_permissions(level)[0]
        raise PxcActivityNotPermitted(PXC_NOT_PERMITTED_MESSAGE.format(needed.name))
