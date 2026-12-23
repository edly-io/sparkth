"""The permission cache: a user's permission grants, kept for one database session and shared through Redis.

- The session permission cache remembers the permission grants of each user for the life of one database session.
- The shared permission cache keeps an entry of each user's permission grants in Redis, for every session of every
  process.
- An entry holds the permission cache token it was stored under and is used only while that token is still the one
  in Redis. A missing token is replaced by a new one, which matches no stored entry.
- A session that has written permission grants carries the mark and is answered by the database only, with no Redis
  call.
- Before each of its commits, a session that carries the mark stores the write-in-progress value at the key of the
  token, for a few seconds. While the key holds it, a session gets no token, reads the database and stores no entry.
- After each of its commits, a session that carries the mark replaces the permission cache token, whatever the TTL
  setting is. The new token overwrites the write-in-progress value and turns every entry into a miss.
- When the writer stops, or Redis rejects every replacement attempt, while the key holds the write-in-progress value,
  that value expires. The next reader creates a new token, which matches no stored entry.
- The mark is never cleared, not by a savepoint rollback, a rollback or a commit.
- Redis that fails to answer or to store leaves the answer to the database.

An old entry stays usable until it expires only when all three hold for one commit of a session that carries the mark:

- The key lacks the write-in-progress value when the commit ends: refused, expired or overwritten by another session.
- An entry stored under the token then in Redis holds permission grants read before the commit.
- The writer stops before its replacement, or Redis rejects every replacement attempt.
"""

import secrets
from itertools import chain

from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession as BaseAsyncSession
from sqlalchemy.orm import ORMExecuteState
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session

from sparkth.core.cache import CacheService, get_cache_service
from sparkth.core.config import get_settings
from sparkth.core.db import add_after_commit_handler, add_before_commit_handler
from sparkth.core.permissions.constants import (
    PERMISSION_CACHE_TOKEN_CACHE_KEY,
    PERMISSION_CACHE_TOKEN_REPLACE_ATTEMPTS,
    PERMISSION_CACHE_WRITE_IN_PROGRESS_TTL_SECONDS,
    PERMISSION_CACHE_WRITE_IN_PROGRESS_VALUE,
    PERMISSION_GRANTS_WRITTEN_MARK_KEY,
    SESSION_PERMISSION_CACHE_KEY,
    USER_PERMISSION_GRANTS_CACHE_PREFIX,
)
from sparkth.core.permissions.models import GroupMembership, GroupRoleAssignment, RoleAssignment, RolePermission
from sparkth.core.permissions.schemas import PermissionCacheEntry
from sparkth.core.permissions.types import UserPermissionGrants
from sparkth.lib.log import get_logger

logger = get_logger(__name__)

_PERMISSION_GRANT_MODELS = (RoleAssignment, GroupRoleAssignment, GroupMembership, RolePermission)


def _has_pending_permission_grant_write(session: BaseSession) -> bool:
    """Say whether the session holds a row of a permission grant table that it has not flushed.

    A new row, a changed row and a deleted row all count.

    Args:
        session: The database session whose unflushed rows are looked at.

    Returns:
        True when at least one such row is waiting, else False.
    """
    return any(isinstance(obj, _PERMISSION_GRANT_MODELS) for obj in chain(session.new, session.dirty, session.deleted))


async def _create_permission_cache_token(cache: CacheService) -> str | None:
    """Store a new random permission cache token in Redis.

    Args:
        cache: The Redis cache to store the token in.

    Returns:
        The new token, or None when Redis refused to store it.
    """
    token = secrets.token_hex(16)
    if not await cache.set(PERMISSION_CACHE_TOKEN_CACHE_KEY, token):
        return None
    return token


async def _get_or_create_permission_cache_token_or_none(cache: CacheService) -> str | None:
    """Get the permission cache token from Redis, creating one when it is missing.

    There is no token while its key holds the write-in-progress value, and none is created then.

    Args:
        cache: The Redis cache to read the token from and to store a new one in.

    Returns:
        The token, or None when a write is in progress, or when it was missing and Redis did not store a new one.
    """
    token = await cache.get(PERMISSION_CACHE_TOKEN_CACHE_KEY)
    if token == PERMISSION_CACHE_WRITE_IN_PROGRESS_VALUE:
        return None
    if token is None:
        token = await _create_permission_cache_token(cache)

    return token


def _get_permission_grants_from_entry_or_none(
    entry: object, token: str, user_id: int | None
) -> UserPermissionGrants | None:
    """Get a user's permission grants from the value stored under their entry key.

    Args:
        entry: The value read from Redis, None when there is none.
        token: The permission cache token the entry must carry.
        user_id: The user the entry belongs to, named in the log.

    Returns:
        The user's permission grants, or None when there is no entry, it is not in the expected form, or it carries
        another token.
    """
    if entry is None:
        return None
    try:
        stored = PermissionCacheEntry.model_validate(entry)
    except ValidationError as exc:
        # The stored values stay out of the log: they hold the permission cache token.
        errors = exc.errors(include_url=False, include_input=False)
        logger.warning("Shared permission cache entry of user %s is not in the expected form: %s", user_id, errors)
        return None
    if stored.permission_cache_token != token:
        return None
    return UserPermissionGrants(stored.permission_grants)


async def get_permission_cache_token_or_none(session: BaseAsyncSession) -> str | None:
    """Get the permission cache token a session uses the shared permission cache with.

    - The token is read from Redis at every call. A missing token is created, and a new token matches no entry.
    - There is no token when the TTL setting is 0 or less, when the session carries the mark or holds an unflushed
      permission grant write, or when Redis has no token and does not store a new one.
    - There is no token while its key holds the write-in-progress value, and none is created then.

    Args:
        session: The database session that wants to use the shared permission cache.

    Returns:
        The token, or None when the session does not use the shared permission cache.
    """
    settings = get_settings()
    sync_session = session.sync_session
    if (
        settings.PERMISSION_CACHE_TTL_SECONDS <= 0
        or sync_session.info.get(PERMISSION_GRANTS_WRITTEN_MARK_KEY)
        or _has_pending_permission_grant_write(sync_session)
    ):
        return None
    return await _get_or_create_permission_cache_token_or_none(
        get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    )


async def get_shared_user_permission_grants_or_none(
    user_id: int | None, permission_cache_token: str | None
) -> UserPermissionGrants | None:
    """Get a user's permission grants from the shared permission cache.

    Args:
        user_id: The user whose permission grants are wanted.
        permission_cache_token: The token the user's entry must carry, None when the shared permission cache is not
            in use.

    Returns:
        The user's permission grants, or None when there is no token or the user has no entry in the expected form
        under it.
    """
    if permission_cache_token is None:
        return None
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    entry = await cache.get_json(cache.make_key(USER_PERMISSION_GRANTS_CACHE_PREFIX, str(user_id)))
    return _get_permission_grants_from_entry_or_none(entry, permission_cache_token, user_id)


async def cache_shared_user_permission_grants(
    user_id: int | None, permission_grants: UserPermissionGrants, permission_cache_token: str | None
) -> None:
    """Store a user's permission grants in the shared permission cache under a permission cache token.

    Nothing is stored when there is no token or when the TTL setting is 0 or less.

    Args:
        user_id: The user the permission grants belong to.
        permission_grants: The user's permission grants.
        permission_cache_token: The token read before the permission grants were read from the database, None when the
            shared permission cache is not in use.
    """
    settings = get_settings()
    if permission_cache_token is None or settings.PERMISSION_CACHE_TTL_SECONDS <= 0:
        return
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    entry = PermissionCacheEntry(
        permission_cache_token=permission_cache_token, permission_grants=permission_grants.scope_pairs_by_permission
    )
    await cache.set_json(
        cache.make_key(USER_PERMISSION_GRANTS_CACHE_PREFIX, str(user_id)),
        entry.model_dump(mode="json"),
        settings.PERMISSION_CACHE_TTL_SECONDS,
    )


async def replace_permission_cache_token() -> bool:
    """Store a new permission cache token in Redis, which turns every entry into a miss.

    - The token is replaced whatever the TTL setting is.
    - A write that Redis refuses is tried again at once, up to a fixed number of attempts.
    - When Redis refuses every attempt, that is logged once, nothing is raised and what the key holds stays as it is.
    - A token left at the key keeps its entries valid until they expire. A write-in-progress value left there expires.

    A user's permission grants are read from the database again once every entry is a miss.

    Returns:
        True when Redis stored a new token, False when it refused every attempt.
    """
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    for _ in range(PERMISSION_CACHE_TOKEN_REPLACE_ATTEMPTS):
        if await _create_permission_cache_token(cache) is not None:
            return True
    logger.error("Permission cache token not replaced: Redis did not store it, entries stay valid until they expire")
    return False


async def create_permission_cache_write_in_progress_value() -> bool:
    """Store the write-in-progress value at the key of the permission cache token, for a few seconds.

    The write is tried once, and a Redis error is never raised.

    Returns:
        True when Redis stored the value, else False.
    """
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    return await cache.set(
        PERMISSION_CACHE_TOKEN_CACHE_KEY,
        PERMISSION_CACHE_WRITE_IN_PROGRESS_VALUE,
        PERMISSION_CACHE_WRITE_IN_PROGRESS_TTL_SECONDS,
    )


async def get_cached_user_permission_grants_or_none(
    user_id: int | None, session: BaseAsyncSession
) -> UserPermissionGrants | None:
    """Get the permission grants cached for a user on a session.

    - A session that carries the mark, or holds an unflushed permission grant write, has nothing cached.
    - Permission grants that hold no permission are a cached answer: the user holds nothing.

    Args:
        user_id: The user whose permission grants are wanted.
        session: The database session the permission grants were cached on.

    Returns:
        The user's permission grants, or None when they are not cached.
    """
    sync_session = session.sync_session
    if sync_session.info.get(PERMISSION_GRANTS_WRITTEN_MARK_KEY):
        return None
    if _has_pending_permission_grant_write(sync_session):
        return None
    cached: dict[int | None, UserPermissionGrants] = sync_session.info.get(SESSION_PERMISSION_CACHE_KEY, {})
    return cached.get(user_id)


async def cache_user_permission_grants(
    user_id: int | None, permission_grants: UserPermissionGrants, session: BaseAsyncSession
) -> None:
    """Cache a user's permission grants on a session.

    A session that carries the mark caches nothing.

    Args:
        user_id: The user the permission grants belong to.
        permission_grants: The user's permission grants.
        session: The database session to cache them on.
    """
    if session.info.get(PERMISSION_GRANTS_WRITTEN_MARK_KEY):
        return
    session.info.setdefault(SESSION_PERMISSION_CACHE_KEY, {})[user_id] = permission_grants


def _mark_session_as_permission_grant_writer(session: BaseSession) -> None:
    """Mark a session as one that has written permission grants and register its commit handlers.

    - Before each of its commits, the session stores the write-in-progress value at the key of the token.
    - After each of its commits, the session replaces the token.

    Args:
        session: The session that has written permission grants, which gets the mark.
    """
    session.info[PERMISSION_GRANTS_WRITTEN_MARK_KEY] = True
    add_before_commit_handler(create_permission_cache_write_in_progress_value, session)
    add_after_commit_handler(replace_permission_cache_token, session)


@event.listens_for(Session, "before_flush")
def _mark_session_on_permission_grant_flush(session: BaseSession, _flush_context: object, _instances: object) -> None:
    """Mark a session whose flush writes permission grants and register its commit handlers.

    The flush passes the last two parameters, and this code does not read them.

    Args:
        session: The session being flushed, which gets the mark.
        _flush_context: The state of the flush.
        _instances: The objects the flush was limited to.
    """
    if _has_pending_permission_grant_write(session):
        _mark_session_as_permission_grant_writer(session)


@event.listens_for(Session, "do_orm_execute")
def _mark_session_on_permission_grant_statement(orm_execute_state: ORMExecuteState) -> None:
    """Mark a session whose statement writes permission grants and register its commit handlers.

    Args:
        orm_execute_state: The statement about to run, and the session that runs it and gets the mark.
    """
    mapper = orm_execute_state.bind_mapper
    is_write = orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete
    if is_write and mapper is not None and issubclass(mapper.class_, _PERMISSION_GRANT_MODELS):
        _mark_session_as_permission_grant_writer(orm_execute_state.session)
