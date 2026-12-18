"""Bearer-token authentication: the token-reading helpers and the current-user dependency.

The single canonical home for ``get_current_user``: every caller (routes, the permission
gate, plugins, and the test harness) imports it from here. It is deliberately not
re-exported from ``sparkth.api.v1.auth`` — one object keeps FastAPI dependency overrides working.

``get_current_user`` is a FastAPI dependency, so it is only available to code that runs
*inside* a route. Code that must identify the caller earlier — ``PluginAccessMiddleware``
runs before routing, so no dependency has resolved yet — composes the same two helpers this
module builds the dependency from, :func:`decode_token_username` and
:func:`get_user_by_username`, rather than decoding tokens or querying users of its own. One
implementation of "who is this request from" keeps the security gate from drifting away from
the dependency as tokens or user lookup change.

:func:`current_user_id` is the trusted caller identity for tool handlers. It is bound beside the
audit actor on every request that resolves ``get_current_user``, and is unavailable on
``/ai/mcp``, which authenticates no one.

:func:`get_token_claim_or_none` reads one claim of the request's verified token. A plugin that
issues tokens with a claim of its own learns from it what kind of session the request belongs to.
It is bound on the same requests as the caller's id.
"""

from collections.abc import Mapping
from contextvars import ContextVar
from typing import Any, cast

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core import security
from sparkth.core.models.user import User
from sparkth.lib.audit.context import UserActor, bind_audit_actor
from sparkth.lib.db import get_async_session
from sparkth.lib.exceptions.auth import NoAuthenticatedUser
from sparkth.lib.i18n import _, bind_locale
from sparkth.lib.language import is_supported_language
from sparkth.lib.log import get_logger

logger = get_logger(__name__)

security_scheme = HTTPBearer()

# The authenticated caller's id, bound per request by get_current_user.
_current_user_id: ContextVar[int | None] = ContextVar("current_user_id", default=None)

# The claims of the request's verified token, bound per request by get_current_user.
_token_claims: ContextVar[Mapping[str, Any] | None] = ContextVar("token_claims", default=None)


def get_token_claims_or_none(token: str) -> dict[str, Any] | None:
    """Return the claims of a bearer token, or ``None`` when the token cannot be trusted.

    ``None`` covers a token that is malformed, signed with the wrong key or expired. Never raises.

    Args:
        token: The raw JWT from the ``Authorization`` header, without the ``Bearer`` prefix.

    Returns:
        The token's claims once its signature and expiry are verified, otherwise ``None``.
    """
    try:
        return security.decode_access_token(token)
    except jwt.InvalidTokenError as e:
        # Debug, not warning: expired tokens are routine (every session eventually reaches
        # this path), so logging louder would bury real failures in noise.
        logger.debug(f"Rejected an unreadable access token: {e}")
        return None


def decode_token_username(token: str) -> str | None:
    """Return the username a bearer token identifies, or ``None`` if it identifies nobody.

    ``None`` covers every way a token can fail to name a user — malformed, signed with the
    wrong key, expired, or carrying no ``sub`` claim — because callers treat them alike:
    an unreadable token is an unauthenticated request. Callers decide what that means;
    this helper never raises.

    Args:
        token: The raw JWT from the ``Authorization`` header, without the ``Bearer`` prefix.
    """
    payload = get_token_claims_or_none(token)
    if payload is None:
        return None

    username = payload.get("sub")
    if not isinstance(username, str) or not username:
        return None
    return username


async def get_user_by_username(username: str, session: AsyncSession) -> User | None:
    """Return the user with this username, or ``None`` when no user has it."""
    result = await session.exec(select(User).where(User.username == username))
    return result.one_or_none()


def bind_request_user(user: User) -> None:
    """Apply everything a resolved caller implies for the rest of the request.

    Installs the user's interface locale, binds them as the audit actor, so every audit event
    the request records is attributed to them, and binds their id for ``current_user_id``.
    Called from both exits of ``get_current_user``. The plugin gate binds the locale on its
    own, because its 403 never reaches a route.
    """
    bind_interface_locale(user)
    bind_audit_actor(UserActor(id=str(user.id), label=user.username))
    bind_current_user_id(cast(int, user.id))


def bind_current_user_id(user_id: int) -> None:
    """Bind ``user_id`` as the caller ``current_user_id`` returns for the rest of this context.

    Set inside the request's own context. Tasks the request spawns copy it, and the value
    never leaks into the next request. Called by ``bind_request_user``, and by tests that act
    for a user outside a request.
    """
    _current_user_id.set(user_id)


def bind_token_claims(claims: Mapping[str, Any]) -> None:
    """Bind ``claims`` as the claims of the request's verified token for the rest of this context.

    Bound on every request that resolves its caller, and by tests that act for a session outside
    a request. Tasks the request spawns copy the binding.

    Args:
        claims: The verified token's claims, or an empty mapping when the request carries none.
    """
    _token_claims.set(claims)


def get_token_claim_or_none(name: str) -> str | None:
    """Return a text claim of the token the running request was authenticated with.

    The claim comes from a token Sparkth signed, never from the request's body or a tool argument,
    so neither a client nor a model can set it. It reaches the tools a chat turn runs on the
    turn's detached task.

    Args:
        name: The claim to read.

    Returns:
        The claim's value, or ``None`` when no token is bound, the token has no such claim, or the
        claim is not a non-empty string.
    """
    claims = _token_claims.get()
    value = claims.get(name) if claims is not None else None
    return value if isinstance(value, str) and value else None


def current_user_id() -> int:
    """Return the id of the user authenticated for the running request.

    For tool handlers that act for a user. The id comes from the request's token, never from
    a tool argument, so a model cannot name another user. It is independent of the audit
    context, so authorization never depends on auditing.

    Bound on every REST request that resolves ``get_current_user``, including chat turns and
    the tools they run on the turn's detached task. Never bound on ``/ai/mcp``, which
    authenticates no caller.

    Raises:
        NoAuthenticatedUser: nothing is bound, for example on ``/ai/mcp`` or in a background
            job outside any request.
    """
    user_id = _current_user_id.get()
    if user_id is None:
        raise NoAuthenticatedUser("No authenticated user is bound to this request")
    return user_id


def bind_interface_locale(user: User) -> None:
    """Install ``user``'s stored language as the request's interface locale.

    Called from both of ``get_current_user``'s exits, and from ``PluginAccessMiddleware``.
    The cached path matters as much as the full lookup: the gate populates
    ``request.state.user`` on every authenticated plugin route, so binding only on the lookup
    path would leave the stored preference unapplied on all of them. The gate calls this
    itself as well, because the 403 it renders never reaches a route for the dependency to
    run — by then it has decoded the token and loaded the user, so the preference is known.

    The membership check is what keeps a language withdrawn from the allowlist from being
    honoured. ``resolve_language`` is deliberately not used — its fallback would overwrite
    a negotiated ``Accept-Language`` with ``DEFAULT_LANGUAGE``, which is worse than
    leaving the header in charge.
    """
    if user.language and is_supported_language(user.language):
        bind_locale(user.language)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    session: AsyncSession = Depends(get_async_session),
) -> User:
    """Resolve the authenticated user, rejecting the request when the token names no one.

    Reuses the user ``PluginAccessMiddleware`` left on ``request.state`` when it has already
    resolved this request's caller, rather than decoding the same token and re-reading the
    same row. Only that gate writes the attribute, and only from this request's own token,
    so the answer is the one this dependency would have computed. Requests it never
    identified — core routes, which it does not gate — fall through to the full lookup.

    The reused instance is detached: the gate's session has closed by the time the route
    runs. That is safe because ``User`` maps only columns, which stay readable on a detached
    instance; a test in ``tests/core/plugins/test_middleware.py`` pins that, since adding a
    relationship to ``User`` is what would make this unsafe.

    A resolved user's stored language replaces the locale the middleware negotiated from
    ``Accept-Language``, so translated copy follows what the user chose rather than what
    their browser advertises, on both exits below — the cached one and the full lookup.
    An unset or unsupported stored value leaves the negotiated locale in place.

    Both exits also bind the token's claims, so code that runs later in the request can read one.
    """
    claims = get_token_claims_or_none(credentials.credentials)
    bind_token_claims(claims or {})

    cached_user = getattr(request.state, "user", None)
    if isinstance(cached_user, User):
        bind_request_user(cached_user)
        return cached_user

    username = claims.get("sub") if claims is not None else None
    if not isinstance(username, str) or not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_("Could not validate credentials"),
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await get_user_by_username(username, session)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_("User not found"),
            headers={"WWW-Authenticate": "Bearer"},
        )

    bind_request_user(user)

    return user


async def get_current_user_id(current_user: User = Depends(get_current_user)) -> int:
    """Return the authenticated caller's id, for a route or a permission gate that needs only the id."""
    return cast(int, current_user.id)
