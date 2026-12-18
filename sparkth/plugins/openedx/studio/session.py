"""Opens a Studio session: turns an author's JWT from a trusted Open edX site into a Sparkth token.

This module was generated with LLM (Claude) assistance.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from sqlalchemy.exc import IntegrityError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit import record_event_now
from sparkth.lib.audit.context import UserActor
from sparkth.lib.audit.events import AuditOutcome, LoginAuditEvent
from sparkth.lib.auth import get_token_claim_or_none
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.lib.models import User, utc_now
from sparkth.lib.security import create_access_token
from sparkth.lib.settings import get_settings
from sparkth.plugins.openedx.exceptions import (
    AuthorEmailAlreadyRegistered,
    AuthorEmailNotVerified,
    CourseAccessCheckFailed,
    InvalidAuthorToken,
    StudioSessionStoreUnavailable,
)
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.sites import get_enabled_site
from sparkth.plugins.openedx.studio.access import CourseAccess, ensure_compose_allowed, get_course_access
from sparkth.plugins.openedx.studio.accounts import create_author_user, get_identity_or_none, get_returning_author
from sparkth.plugins.openedx.studio.cache import (
    get_author_token_or_none,
    get_author_token_ttl,
    store_author_token,
    store_course_access,
)
from sparkth.plugins.openedx.studio.schemas import StudioSessionRequest
from sparkth.plugins.openedx.studio.tokens import AuthorClaims, get_author_claims

logger = get_logger(__name__)

# The claim of a Sparkth token that names the Open edX site a Studio session belongs to.
STUDIO_SITE_CLAIM = "oe_site"


def get_studio_site_id_or_none() -> str | None:
    """Return the id of the Open edX site whose Studio session the running request belongs to.

    Returns:
        The site id the request's Sparkth token carries, or ``None`` when the request is not a
        Studio session.
    """
    return get_token_claim_or_none(STUDIO_SITE_CLAIM)


@dataclass(frozen=True)
class StudioSession:
    """A Studio session that was just opened or refreshed.

    Attributes:
        access_token: The Sparkth token the session's later requests carry.
        expires_at: When that token stops being valid.
        user: The Sparkth user the session acts as.
        site_id: The Open edX site the session belongs to.
        registered: Whether this call created the user's account.
        started: Whether this call started the session, as opposed to refreshing a live one.
    """

    access_token: str
    expires_at: datetime
    user: User
    site_id: str
    registered: bool
    started: bool


def _check_access(access: CourseAccess, claims: AuthorClaims, site: OpenEdxSite) -> None:
    """Refuse an access answer that does not let this author use Compose in the course.

    Raises:
        CourseAccessCheckFailed: Studio answered for another user than the token names.
        CourseAccessDenied: the author may not edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
    """
    if access.lms_user_id != claims.lms_user_id:
        logger.error(f"Open edX site '{site.id}' answered the course access check for another user")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course"))
    ensure_compose_allowed(access)


async def _sign_in_author(access: CourseAccess, site_id: str, session: AsyncSession) -> tuple[User, bool]:
    """Return the Sparkth user this author signs in as and whether this call created the account, committed.

    An author seen before keeps the linked account, and a new author gets a new one. When two
    first sessions of one author race, the one that loses signs in to the account the other created.

    Raises:
        AuthorEmailTooLong: a new author's email is longer than an account can hold.
        AuthorEmailAlreadyRegistered: a new author's email already belongs to a Sparkth account.
    """
    identity = await get_identity_or_none(site_id, access.lms_user_id, session)
    if identity is None:
        try:
            user = await create_author_user(access, site_id, session)
            await session.commit()
            return user, True
        except IntegrityError:
            await session.rollback()
            logger.warning(f"A first Studio session for Open edX site '{site_id}' lost a race to create its account")
            identity = await get_identity_or_none(site_id, access.lms_user_id, session)
            if identity is None:
                raise AuthorEmailAlreadyRegistered(_("A Sparkth account already uses your email address")) from None

    user = await get_returning_author(identity, access, session)
    await session.commit()
    return user, False


async def _store_session(token: str, access: CourseAccess, user_id: int, site_id: str, ttl: int) -> bool:
    """Cache the author's token and access answer, and return whether no session was live before.

    Raises:
        StudioSessionStoreUnavailable: the cache did not store the token, so the session could not be used.
    """
    started = await get_author_token_or_none(user_id, site_id) is None
    if not await store_author_token(token, user_id, site_id, ttl):
        raise StudioSessionStoreUnavailable(_("Compose is not available right now. Try again in a moment."))
    await store_course_access(access, user_id, site_id)
    return started


async def create_studio_session(request: StudioSessionRequest, session: AsyncSession) -> StudioSession:
    """Open a Studio session for the author whose token ``request`` carries, or refresh their live one.

    Verifies the token against the registered site, asks Studio whether the author may edit the
    course, finds or creates the author's Sparkth account, caches the token and the access answer,
    and issues a Sparkth token that expires no later than the author's token. A session that
    starts, as opposed to one that is refreshed, is recorded as a login in the audit trail.

    Raises:
        OpenEdxSiteNotFound: no enabled site has the id.
        InvalidAuthorToken: the site did not sign the token, or it expires within the safety margin.
        AuthorEmailNotVerified: the site has not verified the author's email.
        CourseAccessDenied: the author may not edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
        CourseAccessCheckFailed: Studio could not be asked, or gave an answer that cannot be used.
        AuthorEmailTooLong: a new author's email is longer than an account can hold.
        AuthorEmailAlreadyRegistered: a new author's email already belongs to a Sparkth account.
        StudioSessionStoreUnavailable: the cache did not store the author's token.
    """
    site = await get_enabled_site(request.site_id, session)
    # Read now: a rollback while signing the author in would expire the loaded site.
    site_id = site.id
    claims = get_author_claims(request.token, site)
    ttl = get_author_token_ttl(claims.expires_at)
    if ttl <= 0:
        raise InvalidAuthorToken(_("The Studio token is about to expire"))
    if not claims.email_verified:
        raise AuthorEmailNotVerified(_("Verify your email on your Open edX site before using Compose"))

    access = await get_course_access(site, request.course_key, request.token)
    _check_access(access, claims, site)

    user, registered = await _sign_in_author(access, site_id, session)
    await session.refresh(user)
    user_id = cast(int, user.id)

    started = await _store_session(request.token, access, user_id, site_id, ttl)
    if started:
        await record_event_now(
            LoginAuditEvent(outcome=AuditOutcome.SUCCESS, actor=UserActor(id=str(user_id), label=user.username))
        )

    lifetime = min(timedelta(seconds=ttl), timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES))
    access_token = create_access_token({"sub": user.username, STUDIO_SITE_CLAIM: site_id}, lifetime)
    return StudioSession(access_token, utc_now() + lifetime, user, site_id, registered, started)
