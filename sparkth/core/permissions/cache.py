"""The permission cache: a user's grants, kept for one database session and shared through Redis.

- The session permission cache remembers the grants of each user for the life of one database session.
- The shared permission cache keeps an entry of each user's grants in Redis, for every session of every process.
- An entry holds the permission cache token it was stored under and is used only while that token is still the one
  in Redis. A missing token is replaced by a new one, which matches no stored entry.
- A session that has written grants carries the mark and is answered by the database only, with no Redis call.
- A session that has written grants replaces the permission cache token after each of its commits, which turns every
  entry into a miss.
- The mark is never cleared, not by a savepoint rollback, a rollback or a commit.
- Redis that fails to answer or to store leaves the answer to the database.
"""

import secrets
from itertools import chain

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession as BaseAsyncSession
from sqlalchemy.orm import ORMExecuteState
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session

from sparkth.core.cache import CacheService, get_cache_service
from sparkth.core.config import get_settings
from sparkth.core.db import add_after_commit_handler
from sparkth.core.permissions.constants import (
    GRANTS_FIELD,
    GRANTS_WRITTEN_MARK_KEY,
    PERMISSION_CACHE_OWNER,
    PERMISSION_CACHE_TOKEN_KEY,
    SESSION_PERMISSION_CACHE_KEY,
    USER_GRANTS_KEY,
)
from sparkth.core.permissions.models import GroupMembership, GroupRoleAssignment, RoleAssignment, RolePermission
from sparkth.core.permissions.types import UserGrants
from sparkth.lib.log import get_logger

logger = get_logger(__name__)

_GRANT_MODELS = (RoleAssignment, GroupRoleAssignment, GroupMembership, RolePermission)


def _has_pending_grant_write(session: BaseSession) -> bool:
    """Say whether the session holds a row of a grant table that it has not flushed.

    A new row, a changed row and a deleted row all count.

    Args:
        session: The database session whose unflushed rows are looked at.

    Returns:
        True when at least one such row is waiting, else False.
    """
    return any(isinstance(obj, _GRANT_MODELS) for obj in chain(session.new, session.dirty, session.deleted))


def _get_cache_service() -> CacheService:
    """Get the Redis cache the shared permission cache lives in.

    Returns:
        The Redis cache.
    """
    settings = get_settings()
    return get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)


def _get_token_key(cache: CacheService) -> str:
    """Get the Redis key of the permission cache token.

    Args:
        cache: The Redis cache the key is made for.

    Returns:
        The key.
    """
    return cache.make_key(PERMISSION_CACHE_OWNER, PERMISSION_CACHE_TOKEN_KEY)


def _get_entry_key(user_id: int | None, cache: CacheService) -> str:
    """Get the Redis key of a user's entry.

    Args:
        user_id: The user the entry belongs to.
        cache: The Redis cache the key is made for.

    Returns:
        The key.
    """
    return cache.make_key(PERMISSION_CACHE_OWNER, USER_GRANTS_KEY, str(user_id))


async def _create_permission_cache_token(cache: CacheService) -> str | None:
    """Store a new random permission cache token in Redis.

    Args:
        cache: The Redis cache to store the token in.

    Returns:
        The new token, or None when Redis refused to store it.
    """
    token = secrets.token_hex(16)
    if not await cache.set(_get_token_key(cache), token):
        return None
    return token


def _is_scope_pair_json(pair: object) -> bool:
    """Check whether a JSON value is a scope name and an object id or null.

    Args:
        pair: The JSON value to check.

    Returns:
        True when the value is a list of a string and a string or null.
    """
    return (
        isinstance(pair, list)
        and len(pair) == 2
        and isinstance(pair[0], str)
        and (pair[1] is None or isinstance(pair[1], str))
    )


def _get_grants_json(grants: UserGrants) -> dict[str, list[list[str | None]]]:
    """Turn a user's grants into the JSON form an entry stores.

    Args:
        grants: The user's grants.

    Returns:
        The scope pairs of each permission, as lists.
    """
    return {name: [list(pair) for pair in pairs] for name, pairs in grants.scope_pairs_by_permission.items()}


def _get_grants_from_entry_or_none(entry: object, token: str) -> UserGrants | None:
    """Turn a stored entry back into a user's grants.

    Args:
        entry: The value stored under a user's entry key.
        token: The permission cache token the entry must carry.

    Returns:
        The user's grants, or None when the entry is not a dictionary of the expected form or carries another token.
    """
    if not isinstance(entry, dict) or entry.get(PERMISSION_CACHE_TOKEN_KEY) != token:
        return None
    grants_json = entry.get(GRANTS_FIELD)
    if not isinstance(grants_json, dict):
        return None
    if not all(isinstance(pairs, list) and all(map(_is_scope_pair_json, pairs)) for pairs in grants_json.values()):
        return None
    return UserGrants(
        {name: frozenset((scope, object_id) for scope, object_id in pairs) for name, pairs in grants_json.items()}
    )


async def _get_shared_user_grants_or_none(user_id: int | None, session: BaseAsyncSession) -> UserGrants | None:
    """Get the grants of a user from the shared permission cache and keep them on the session.

    The permission cache token is read from Redis at every call and kept on the session. A missing token is replaced
    by a new one, which matches no entry.

    Args:
        user_id: The user whose grants are wanted.
        session: The database session to keep the grants and the token on.

    Returns:
        The user's grants, or None when no entry of the user carries the current token.
    """
    cache = _get_cache_service()
    token = await cache.get(_get_token_key(cache))
    if token is None:
        token = await _create_permission_cache_token(cache)
        if token is None:
            session.info.pop(PERMISSION_CACHE_TOKEN_KEY, None)
        else:
            session.info[PERMISSION_CACHE_TOKEN_KEY] = token
        return None
    session.info[PERMISSION_CACHE_TOKEN_KEY] = token
    grants = _get_grants_from_entry_or_none(await cache.get_json(_get_entry_key(user_id, cache)), token)
    if grants is not None:
        session.info.setdefault(SESSION_PERMISSION_CACHE_KEY, {})[user_id] = grants
    return grants


async def replace_permission_cache_token() -> None:
    """Store a new permission cache token in Redis, which turns every entry into a miss.

    - Nothing happens when the TTL setting is 0 or less.
    - A Redis that refuses the write or cannot be reached is logged and nothing is raised. Entries stay valid until
      they expire.

    A user's grants are read from the database again once every entry is a miss.
    """
    if get_settings().PERMISSION_CACHE_TTL_SECONDS <= 0:
        return
    try:
        token = await _create_permission_cache_token(_get_cache_service())
    except RedisConnectionError, RedisTimeoutError:
        logger.exception(
            "Permission cache token not replaced: Redis cannot be reached, entries stay valid until they expire"
        )
        return
    if token is None:
        logger.error(
            "Permission cache token not replaced: Redis refused the write, entries stay valid until they expire"
        )


async def get_cached_user_grants_or_none(user_id: int | None, session: BaseAsyncSession) -> UserGrants | None:
    """Get the grants cached for a user, from the session or else from the shared permission cache.

    - A session that carries the mark, or holds an unflushed grant write, has nothing cached.
    - The shared permission cache is read only when its TTL setting is above 0.
    - Grants that hold no permission are a cached answer: the user holds nothing.

    Args:
        user_id: The user whose grants are wanted.
        session: The database session the grants were cached on.

    Returns:
        The user's grants, or None when they are not cached.
    """
    sync_session = session.sync_session
    if sync_session.info.get(GRANTS_WRITTEN_MARK_KEY):
        return None
    if _has_pending_grant_write(sync_session):
        return None
    cached: dict[int | None, UserGrants] = sync_session.info.get(SESSION_PERMISSION_CACHE_KEY, {})
    grants = cached.get(user_id)
    if grants is None and get_settings().PERMISSION_CACHE_TTL_SECONDS > 0:
        grants = await _get_shared_user_grants_or_none(user_id, session)
    return grants


async def cache_user_grants(user_id: int | None, grants: UserGrants, session: BaseAsyncSession) -> None:
    """Cache a user's grants on a session, and in the shared permission cache under the session's token.

    - A session that carries the mark caches nothing.
    - The entry is stored only when the TTL setting is above 0 and the session holds the permission cache token
      its last shared lookup read.

    Args:
        user_id: The user the grants belong to.
        grants: The user's grants.
        session: The database session to cache them on.
    """
    if session.info.get(GRANTS_WRITTEN_MARK_KEY):
        return
    session.info.setdefault(SESSION_PERMISSION_CACHE_KEY, {})[user_id] = grants
    ttl = get_settings().PERMISSION_CACHE_TTL_SECONDS
    token = session.info.get(PERMISSION_CACHE_TOKEN_KEY)
    if ttl > 0 and token is not None:
        cache = _get_cache_service()
        entry = {PERMISSION_CACHE_TOKEN_KEY: token, GRANTS_FIELD: _get_grants_json(grants)}
        await cache.set_json(_get_entry_key(user_id, cache), entry, ttl)


@event.listens_for(Session, "before_flush")
def _mark_session_on_grant_flush(session: BaseSession, _flush_context: object, _instances: object) -> None:
    """Mark the session when a flush writes a row of a grant table, and replace the token after its commits.

    The flush passes the last two parameters, and this code does not read them.

    Args:
        session: The session being flushed, which gets the mark.
        _flush_context: The state of the flush.
        _instances: The objects the flush was limited to.
    """
    if _has_pending_grant_write(session):
        session.info[GRANTS_WRITTEN_MARK_KEY] = True
        add_after_commit_handler(replace_permission_cache_token, session)


@event.listens_for(Session, "do_orm_execute")
def _mark_session_on_grant_statement(orm_execute_state: ORMExecuteState) -> None:
    """Mark the session when an insert, update or delete targets a grant table, and replace the token after its commits.

    Args:
        orm_execute_state: The statement about to run, and the session that runs it and gets the mark.
    """
    mapper = orm_execute_state.bind_mapper
    is_write = orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete
    if is_write and mapper is not None and issubclass(mapper.class_, _GRANT_MODELS):
        orm_execute_state.session.info[GRANTS_WRITTEN_MARK_KEY] = True
        add_after_commit_handler(replace_permission_cache_token, orm_execute_state.session)
