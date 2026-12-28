"""The session permission cache: a user's permission grants, remembered for the life of one database session.

- A session that writes permission grants is marked, and a marked session is answered by the database only.
- The mark is never cleared, not by a savepoint rollback, a rollback or a commit.

Authored with LLM (Claude) assistance.
"""

from itertools import chain

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState
from sqlalchemy.orm import Session as BaseSession
from sqlmodel import Session
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.constants import PERMISSION_GRANTS_WRITTEN_MARK_KEY, SESSION_PERMISSION_CACHE_KEY
from sparkth.core.permissions.models import GroupMembership, GroupRoleAssignment, RoleAssignment, RolePermission
from sparkth.core.permissions.types import UserPermissionGrants

# The models of the tables that a user's permission grants are read from. A write to one of them marks the session.
PERMISSION_GRANT_MODELS = (RoleAssignment, GroupRoleAssignment, GroupMembership, RolePermission)


def _has_pending_permission_grant_write(session: BaseSession) -> bool:
    """Say whether the session holds a row of a permission grant table that it has not flushed.

    A new row, a changed row and a deleted row all count.

    Args:
        session: The database session whose unflushed rows are looked at.

    Returns:
        True when at least one such row is waiting, else False.
    """
    return any(isinstance(obj, PERMISSION_GRANT_MODELS) for obj in chain(session.new, session.dirty, session.deleted))


def get_cached_user_permission_grants_or_none(
    user_id: int | None, session: AsyncSession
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


def cache_user_permission_grants(
    user_id: int | None, permission_grants: UserPermissionGrants, session: AsyncSession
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


@event.listens_for(Session, "before_flush")
def _mark_session_on_permission_grant_flush(session: BaseSession, _flush_context: object, _instances: object) -> None:
    """Mark the session when a flush writes a row of a permission grant table.

    The flush passes the last two parameters, and this code does not read them.

    Args:
        session: The session being flushed, which gets the mark.
        _flush_context: The state of the flush.
        _instances: The objects the flush was limited to.
    """
    if _has_pending_permission_grant_write(session):
        session.info[PERMISSION_GRANTS_WRITTEN_MARK_KEY] = True


@event.listens_for(Session, "do_orm_execute")
def _mark_session_on_permission_grant_statement(orm_execute_state: ORMExecuteState) -> None:
    """Mark the session when an insert, update or delete statement targets a permission grant table.

    A statement on a table object, or in raw SQL text, does not mark the session.

    Args:
        orm_execute_state: The statement about to run, and the session that runs it and gets the mark.
    """
    mapper = orm_execute_state.bind_mapper
    is_write = orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete
    if is_write and mapper is not None and issubclass(mapper.class_, PERMISSION_GRANT_MODELS):
        orm_execute_state.session.info[PERMISSION_GRANTS_WRITTEN_MARK_KEY] = True
