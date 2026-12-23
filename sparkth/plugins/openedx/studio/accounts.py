"""Finds or creates the Sparkth account an Open edX author signs in as.

This module was generated with LLM (Claude) assistance.
"""

from typing import cast

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit import record_event
from sparkth.lib.audit.context import UserActor
from sparkth.lib.audit.events import AuditChange, AuditOutcome, AuditTarget, RegisteredAuditEvent
from sparkth.lib.i18n import _
from sparkth.lib.models import User, utc_now
from sparkth.lib.users import create_passwordless_user
from sparkth.plugins.openedx.constants import EMAIL_MAX_LENGTH
from sparkth.plugins.openedx.exceptions import AuthorEmailAlreadyRegistered, AuthorEmailTooLong
from sparkth.plugins.openedx.models import OpenEdxIdentity
from sparkth.plugins.openedx.studio.access import CourseAccess


def _create_audit_snapshot() -> dict[str, str]:
    return {"method": "openedx"}


async def get_identity_or_none(site_id: str, lms_user_id: int, session: AsyncSession) -> OpenEdxIdentity | None:
    """Return the link between this Open edX account and a Sparkth user, or ``None`` when there is none."""
    result = await session.exec(
        select(OpenEdxIdentity).where(OpenEdxIdentity.site_id == site_id, OpenEdxIdentity.lms_user_id == lms_user_id)
    )
    return result.one_or_none()


async def get_returning_author(identity: OpenEdxIdentity, access: CourseAccess, session: AsyncSession) -> User:
    """Return the Sparkth user ``identity`` links to, noting the author's current username and this visit.

    The caller commits.
    """
    identity.lms_username = access.username
    identity.last_seen_at = utc_now()
    session.add(identity)
    return cast(User, await session.get(User, identity.user_id))


async def create_author_user(access: CourseAccess, site_id: str, session: AsyncSession) -> User:
    """Create the account of an author seen for the first time, linked to their Open edX account.

    The account has no password and a verified email, and takes the author's Open edX username
    unless another user already has it. Its registration is recorded in the audit trail. An
    author is never attached to an account that already exists: the site's word about an email
    is not enough to hand over someone's account. The caller commits.

    Raises:
        AuthorEmailTooLong: the author's email is longer than an account can hold.
        AuthorEmailAlreadyRegistered: a Sparkth account already has the author's email.
    """
    email = access.email.lower()
    if len(email) > EMAIL_MAX_LENGTH:
        raise AuthorEmailTooLong(_("Your email address is too long for a Sparkth account"))
    existing = await session.exec(select(User).where(User.email == email))
    if existing.one_or_none() is not None:
        raise AuthorEmailAlreadyRegistered(_("A Sparkth account already uses your email address"))

    user = await create_passwordless_user(access.name or access.username, access.username, email, session)
    user_id = cast(int, user.id)
    session.add(
        OpenEdxIdentity(site_id=site_id, lms_user_id=access.lms_user_id, user_id=user_id, lms_username=access.username)
    )
    await record_event(
        session,
        RegisteredAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=UserActor(id=str(user_id), label=user.username),
            target=AuditTarget(type="user", id=str(user_id)),
            change=AuditChange(new=_create_audit_snapshot()),
        ),
    )
    return user
