"""The session permission cache: a user's grants, remembered for the life of one database session.

- A session that has written grants carries the mark and is answered by the database only.
- The mark is never cleared, not by a savepoint rollback, a rollback or a commit.
"""

from itertools import chain

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession as BaseAsyncSession
from sqlalchemy.orm import ORMExecuteState
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session

from sparkth.core.permissions.constants import GRANTS_WRITTEN_MARK_KEY, SESSION_PERMISSION_CACHE_KEY
from sparkth.core.permissions.models import GroupMembership, GroupRoleAssignment, RoleAssignment, RolePermission
from sparkth.core.permissions.types import UserGrants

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


async def get_cached_user_grants_or_none(user_id: int | None, session: BaseAsyncSession) -> UserGrants | None:
    """Get the grants cached for a user on a session.

    - A session that carries the mark, or holds an unflushed grant write, has nothing cached.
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
    return cached.get(user_id)


async def cache_user_grants(user_id: int | None, grants: UserGrants, session: BaseAsyncSession) -> None:
    """Cache a user's grants on a session.

    A session that carries the mark caches nothing.

    Args:
        user_id: The user the grants belong to.
        grants: The user's grants.
        session: The database session to cache them on.
    """
    if session.info.get(GRANTS_WRITTEN_MARK_KEY):
        return
    session.info.setdefault(SESSION_PERMISSION_CACHE_KEY, {})[user_id] = grants


@event.listens_for(Session, "before_flush")
def _mark_session_on_grant_flush(session: BaseSession, _flush_context: object, _instances: object) -> None:
    """Mark the session when a flush writes a row of a grant table.

    The flush passes the last two parameters, and this code does not read them.

    Args:
        session: The session being flushed, which gets the mark.
        _flush_context: The state of the flush.
        _instances: The objects the flush was limited to.
    """
    if _has_pending_grant_write(session):
        session.info[GRANTS_WRITTEN_MARK_KEY] = True


@event.listens_for(Session, "do_orm_execute")
def _mark_session_on_grant_statement(orm_execute_state: ORMExecuteState) -> None:
    """Mark the session when an insert, update or delete statement targets a grant table.

    Args:
        orm_execute_state: The statement about to run, and the session that runs it and gets the mark.
    """
    mapper = orm_execute_state.bind_mapper
    is_write = orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete
    if is_write and mapper is not None and issubclass(mapper.class_, _GRANT_MODELS):
        orm_execute_state.session.info[GRANTS_WRITTEN_MARK_KEY] = True
