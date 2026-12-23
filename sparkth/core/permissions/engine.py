"""The read-side permission engine: resolves which grants satisfy a check.

A user's roles are their own active assignments plus the assignments of any group they actively
belong to, both matched against the same scope chain. It answers whether a permission or role is held
at one scope object. It gives the role assignments that cover the objects of a scope, held at the scope
itself or at an ancestor object. It also answers many permission checks at once. The permission checks answer from all
of a user's permission grants. The permission grants are read from the database once for each user on a database
session, and the later permission checks on that session reuse them. A session that has written permission grants, or
holds a permission grant write it has not flushed, reads the database at every permission check. The write operations
(assigning and revoking roles) never cascade and live elsewhere.
"""

from collections.abc import Iterable
from typing import TYPE_CHECKING, NamedTuple

from sqlalchemy import ColumnElement, Subquery, and_, or_
from sqlalchemy.orm import Mapped
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select, SelectOfScalar

from sparkth.core.models.user import User
from sparkth.core.permissions.cache import (
    cache_shared_user_permission_grants,
    cache_user_permission_grants,
    get_cached_user_permission_grants_or_none,
    get_permission_cache_token_or_none,
    get_shared_user_permission_grants_or_none,
)
from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.models import (
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.permissions.scopes import ObjectlessPermissionScope, PermissionScope
from sparkth.core.permissions.scopes.objects import PermissionScopeObject
from sparkth.core.permissions.types import UserPermissionGrants
from sparkth.lib.log import get_logger

if TYPE_CHECKING:
    from sparkth.core.permissions import Permission

logger = get_logger(__name__)


class PermissionCheckQuery(NamedTuple):
    """One check: does the user hold ``permission`` at ``scope``?

    ``scope_path`` names the checked object. Without it, an object-bearing scope asks whether the permission
    is held at any of its objects or at an ancestor, and an objectless scope asks about the scope itself.
    """

    permission: "Permission"
    scope: PermissionScope
    scope_path: str | None


def _scope_clause(
    scope_column: Mapped[str],
    object_id_column: Mapped[str | None],
    scope_chain: list[tuple[str, str | None]],
) -> ColumnElement[bool]:
    """WHERE clause matching an assignment table's (scope, object id) columns against ``scope_chain``,
    the ``(scope name, object id)`` pairs a grant may occupy to satisfy a check.

    The pairs are the checked scope and object, each ancestor object named by the check's scope
    path, and each objectless ancestor.

    Read-side only: a write targets the exact assignment row and must not use this, because writes
    never cascade to ancestor scopes.
    """
    return or_(*(and_(scope_column == name, object_id_column == object_id) for name, object_id in scope_chain))


def _user_role_ids_at_scope(user_id: int | None, scope_chain: list[tuple[str, str | None]]) -> SelectOfScalar[int]:
    """Subquery of role ids the user holds via their own active assignments at any of ``scope_chain``."""
    return select(RoleAssignment.role_id).where(
        col(RoleAssignment.user_id) == user_id,
        col(RoleAssignment.is_deleted) == False,
        _scope_clause(col(RoleAssignment.scope), col(RoleAssignment.scope_object_id), scope_chain),
    )


def _active_membership_group_ids(user_id: int | None) -> SelectOfScalar[int]:
    """Subquery of the ids of the groups the user actively belongs to."""
    return select(GroupMembership.group_id).where(
        col(GroupMembership.user_id) == user_id,
        col(GroupMembership.is_deleted) == False,
    )


def _group_role_ids_at_scope(user_id: int | None, scope_chain: list[tuple[str, str | None]]) -> SelectOfScalar[int]:
    """Subquery of role ids granted at any of ``scope_chain`` to a group the user actively belongs to."""
    return select(GroupRoleAssignment.role_id).where(
        col(GroupRoleAssignment.group_id).in_(_active_membership_group_ids(user_id)),
        col(GroupRoleAssignment.is_deleted) == False,
        _scope_clause(col(GroupRoleAssignment.scope), col(GroupRoleAssignment.scope_object_id), scope_chain),
    )


def _granted_role_ids_clause(
    role_id_column: Mapped[int] | Mapped[int | None],
    user_id: int | None,
    scope_chain: list[tuple[str, str | None]],
) -> ColumnElement[bool]:
    """Whether ``role_id_column`` is a role the user holds at any of ``scope_chain`` — via their own
    assignments or via an assignment to a group they actively belong to."""
    return or_(
        role_id_column.in_(_user_role_ids_at_scope(user_id, scope_chain)),
        role_id_column.in_(_group_role_ids_at_scope(user_id, scope_chain)),
    )


async def can(
    user: User,
    permission: "Permission",
    permission_scope: PermissionScope,
    scope_path: str | None,
    session: AsyncSession,
) -> bool:
    """Say whether a user holds a permission at a permission scope.

    A permission grant at the checked object, or at any ancestor object on the path, authorizes. Without a path, only
    the scope itself and its objectless ancestors do.

    Args:
        user: The user whose permission grants are checked.
        permission: The permission to check.
        permission_scope: The scope the check is made at.
        scope_path: The materialized path of the checked object, or ``None`` for a check that names no object.
        session: The database session to read through.

    Returns:
        True when the user holds the permission at the scope.

    Raises:
        ValueError: The last segment of the scope path names a scope other than the one checked.
    """
    scope_chain = permission_scope.scope_chain(scope_path)
    permission_grants = await _get_user_permission_grants(user.id, session)
    return not permission_grants.get_scope_pairs(permission.name).isdisjoint(scope_chain)


async def has_role(
    user: User,
    role_name: str,
    permission_scope: PermissionScope,
    scope_path: str | None,
    session: AsyncSession,
) -> bool:
    """Return whether user holds an active assignment of role_name at the given permission scope.

    ``scope_path`` is the materialized path of the checked object; a role granted at the object or
    at any ancestor object on the path counts. Raises ``ValueError`` when the path's leaf names
    another scope.
    """
    scope_chain = permission_scope.scope_chain(scope_path)
    statement = (
        select(Role.id)
        .where(
            Role.name == role_name,
            _granted_role_ids_clause(col(Role.id), user.id, scope_chain),
        )
        .limit(1)
    )
    result = await session.exec(statement)
    return result.first() is not None


def _get_role_assignment_permission_grants_query(
    model: type[RoleAssignment] | type[GroupRoleAssignment], owner: ColumnElement[bool]
) -> Select[tuple[str, str, str | None]]:
    """Get the query of the permission grants that the active role assignments of one table give.

    Each row of the query is a permission name, a scope name and an object id. There is one row for each permission
    of a role assignment's role.

    Args:
        model: The table of role assignments to read, those of users or those of groups.
        owner: The condition that picks whose role assignments are read.

    Returns:
        The query.
    """
    return (
        select(col(RolePermission.permission), col(model.scope), col(model.scope_object_id))
        .join(RolePermission, col(RolePermission.role_id) == col(model.role_id))
        .where(owner, col(model.is_deleted) == False)
    )


def _get_user_permission_grants_subquery(user_id: int | None) -> Subquery:
    """Get the subquery of every permission grant a user holds.

    The permission grants come through the user's own active role assignments and those of the groups the user actively
    belongs to.

    Args:
        user_id: The user whose permission grants are selected.

    Returns:
        The subquery. Each row is a permission name, a scope name and an object id, and the object id is None at an
        objectless scope.
    """
    own_grants = _get_role_assignment_permission_grants_query(RoleAssignment, col(RoleAssignment.user_id) == user_id)
    group_grants = _get_role_assignment_permission_grants_query(
        GroupRoleAssignment, col(GroupRoleAssignment.group_id).in_(_active_membership_group_ids(user_id))
    )
    return own_grants.union_all(group_grants).subquery()


async def _get_user_permission_grants_from_database(user_id: int | None, session: AsyncSession) -> UserPermissionGrants:
    """Read every permission grant a user holds from the database.

    The permission grants come through the user's own active role assignments and those of the groups the user actively
    belongs to. This always reads the database.

    Args:
        user_id: The user whose permission grants are read.
        session: The database session to read through.

    Returns:
        The user's permission grants, holding no permission when the user holds nothing.
    """
    # ponytail: the whole set of a user's permission grants is loaded for each user; narrow it if users come to hold
    # thousands of object role assignments.
    permission_grants_subquery = _get_user_permission_grants_subquery(user_id)
    result = await session.exec(
        select(
            permission_grants_subquery.c.permission,
            permission_grants_subquery.c.scope,
            permission_grants_subquery.c.scope_object_id,
        )
    )
    scope_pairs_by_permission: dict[str, set[tuple[str, str | None]]] = {}
    for permission_name, scope, scope_object_id in result.all():
        scope_pairs_by_permission.setdefault(permission_name, set()).add((scope, scope_object_id))
    return UserPermissionGrants({name: frozenset(pairs) for name, pairs in scope_pairs_by_permission.items()})


async def _get_user_permission_grants(user_id: int | None, session: AsyncSession) -> UserPermissionGrants:
    """Get every permission grant a user holds, from the session, the shared permission cache or else the database.

    Permission grants found in the shared permission cache or read from the database are cached on the session, and
    permission grants read from the database are also stored in the shared permission cache. A session that has
    written permission grants, or holds a permission grant write it has not flushed, reads the database at every call.

    Args:
        user_id: The user whose permission grants are wanted.
        session: The database session to read and cache through.

    Returns:
        The user's permission grants.
    """
    permission_grants = await get_cached_user_permission_grants_or_none(user_id, session)
    if permission_grants is not None:
        return permission_grants
    token = await get_permission_cache_token_or_none(session)
    permission_grants = await get_shared_user_permission_grants_or_none(user_id, token)
    if permission_grants is None:
        permission_grants = await _get_user_permission_grants_from_database(user_id, session)
        await cache_shared_user_permission_grants(user_id, permission_grants, token)
    await cache_user_permission_grants(user_id, permission_grants, session)

    return permission_grants


def _reduce_accessible_role_assignments(
    scope_pairs: Iterable[tuple[str, str | None]], chain: list[PermissionScope]
) -> set[PermissionScopeObject] | None:
    """Reduce the scope pairs of one permission to the scope objects whose role assignments cover a scope's objects.

    Each pair is a scope name and an object id at which the user holds the permission, through an own role
    assignment or a group's. The chain is the scope and its ancestor scopes. A pair counts by where it sits on
    the chain:

    - A pair at an objectless scope on the chain, with no object id, covers every object. The scope itself
      counts when it is objectless.
    - A pair at the scope or at an object-bearing ancestor scope, with an object id, gives the scope
      object it is held at.
    - A pair at an object-bearing scope with no object id gives nothing and is dropped.
    - A pair at an objectless scope with an object id is dropped too.
    - A pair at a scope outside the chain is dropped too.
    - A pair whose object id no scope object can have, because it contains a ``/``, is dropped and logged.

    Args:
        scope_pairs: The pairs of scope name and object id at which the user holds the permission.
        chain: The scope whose objects are listed, then its ancestor scopes.

    Returns:
        ``None`` when the permission is held everywhere. An empty set when it is held nowhere. Otherwise
        the scope objects the role assignments are held at.
    """
    objectless_names = {scope.name for scope in chain if isinstance(scope, ObjectlessPermissionScope)}
    object_scopes = {scope.name: scope for scope in chain if scope.name not in objectless_names}
    scope_objects: set[PermissionScopeObject] = set()
    for scope_name, object_id in scope_pairs:
        if scope_name in objectless_names and object_id is None:
            return None
        if scope_name not in object_scopes or object_id is None:
            continue
        try:
            scope_objects.add(PermissionScopeObject(object_scopes[scope_name], object_id))
        except InvalidScopeObjectId:
            logger.warning("Skipped a role assignment at scope %s: %r is not a valid object id", scope_name, object_id)
    return scope_objects


async def get_accessible_scope_role_assignments(
    user: User,
    permission: "Permission",
    permission_scope: PermissionScope,
    session: AsyncSession,
) -> set[PermissionScopeObject] | None:
    """Get the scope objects at which a user holds a permission that covers the objects of a scope.

    A role assignment counts when it is held at the scope itself or at one of its ancestor scopes, because
    a role assignment at an ancestor object covers every object beneath it. The user's own active role
    assignments count, and so do those of the groups the user actively belongs to. A role assignment whose object
    id contains a ``/`` names no object, so it is left out.

    Args:
        user: The user whose role assignments are read.
        permission: The permission the role assignments must carry.
        permission_scope: The scope whose objects are listed.
        session: The database session to read through.

    Returns:
        ``None`` when a role assignment at an objectless scope covers every object. An empty set when the
        permission is held nowhere. Otherwise the scope objects the role assignments are held at.
    """
    chain = [permission_scope, *permission_scope.get_parents()]
    permission_grants = await _get_user_permission_grants(user.id, session)
    return _reduce_accessible_role_assignments(permission_grants.get_scope_pairs(permission.name), chain)


def _check_permission_role_assignments(
    scope_pairs: frozenset[tuple[str, str | None]], permission_scope: PermissionScope, scope_path: str | None
) -> bool:
    """Say whether the role assignments of one permission satisfy a check at a scope.

    What satisfies the check depends on what it names:

    - With a scope path, a role assignment must be on the scope chain of the path.
    - Without a scope path, an object-bearing scope is satisfied by a role assignment at any of its
      objects, at any object of an ancestor scope, or at an objectless ancestor scope.
    - An objectless scope is satisfied by a role assignment at the scope itself or at an objectless ancestor
      scope.

    Args:
        scope_pairs: The pairs of scope name and object id at which the user holds the checked permission.
        permission_scope: The scope the check is made at.
        scope_path: The path of the checked object, or ``None`` for a check that names no object.

    Returns:
        True when the role assignments satisfy the check.
    """
    if scope_path is None and not isinstance(permission_scope, ObjectlessPermissionScope):
        covered = _reduce_accessible_role_assignments(scope_pairs, [permission_scope, *permission_scope.get_parents()])
        return covered is None or bool(covered)
    return not scope_pairs.isdisjoint(permission_scope.scope_chain(scope_path))


async def batched_can(user: User, check_queries: list[PermissionCheckQuery], session: AsyncSession) -> list[bool]:
    """Return, in order, whether user holds each check query's permission at its scope.

    The user's own active role assignments count, and so do those of the groups the user actively belongs to.
    What authorizes a check depends on its scope path:

    - A scope path names one object. A role assignment at that object, or at an ancestor object on the
      path, authorizes.
    - Without a path, an object-bearing scope asks about any object. A role assignment at any of its
      objects, at any object of an ancestor scope, or at an objectless ancestor scope authorizes.

    Args:
        user: The user whose role assignments are checked.
        check_queries: The checks to answer.
        session: The database session to read through.

    Returns:
        One answer for each check query, in the same order.

    Raises:
        ValueError: The last segment of a scope path names a scope other than the one checked.
    """
    if not check_queries:
        return []
    permission_grants = await _get_user_permission_grants(user.id, session)
    return [
        _check_permission_role_assignments(
            permission_grants.get_scope_pairs(check_query.permission.name), check_query.scope, check_query.scope_path
        )
        for check_query in check_queries
    ]
