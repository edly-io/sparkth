"""The read-side permission engine: resolves which grants satisfy a check.

A user's roles are their own active assignments plus the assignments of any group they actively
belong to, both matched against the same scope chain. It answers whether a permission or role is held
at one scope object, and at which objects of a scope a permission is held. It gives the role
assignments that cover the objects of a scope, held at the scope itself or at an ancestor object. It
also answers many permission checks at once from one read of the user's role assignments. The write
operations (assigning and revoking roles) never cascade and live elsewhere.
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, NamedTuple

from sqlalchemy import ColumnElement, Subquery, and_, or_
from sqlalchemy.orm import Mapped
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select, SelectOfScalar

from sparkth.core.models.user import User
from sparkth.core.permissions.models import (
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.permissions.scopes import ObjectlessPermissionScope, PermissionScope, RoleAssignmentScope

if TYPE_CHECKING:
    from sparkth.core.permissions import Permission


class PermissionCheckQuery(NamedTuple):
    """One check: does the user hold ``permission`` at ``scope``?

    ``scope_path`` names the checked object. Without it, an object-bearing scope asks about any of its
    objects, held there or at an ancestor, and an objectless scope asks about the scope itself.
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
    """Return whether user holds permission at the given permission scope.

    ``scope_path`` is the materialized path of the checked object; a grant at the object or at any
    ancestor object on the path authorizes. Without it, only the scope itself and its objectless
    ancestors do. Raises ``ValueError`` when the path's leaf names another scope.
    """
    scope_chain = permission_scope.scope_chain(scope_path)
    statement = (
        select(RolePermission.permission)
        .where(
            RolePermission.permission == permission.name,
            _granted_role_ids_clause(col(RolePermission.role_id), user.id, scope_chain),
        )
        .limit(1)
    )
    result = await session.exec(statement)
    return result.first() is not None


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


def _select_grants_with_permissions(
    model: type[RoleAssignment] | type[GroupRoleAssignment],
    owner: ColumnElement[bool],
    permission_names: set[str],
    scope_names: set[str],
) -> Select[tuple[str, str, str | None]]:
    """Select the ``(permission, scope, object id)`` of the active ``model`` rows held by ``owner`` whose role grants
    one of ``permission_names`` at one of ``scope_names``."""
    return (
        select(col(RolePermission.permission), col(model.scope), col(model.scope_object_id))
        .join(RolePermission, col(RolePermission.role_id) == col(model.role_id))
        .where(
            owner,
            col(model.is_deleted) == False,
            col(RolePermission.permission).in_(permission_names),
            col(model.scope).in_(scope_names),
        )
    )


def _select_user_grants(user_id: int | None, permission_names: set[str], scope_names: set[str]) -> Subquery:
    """Subquery of the ``(permission, scope, object id)`` grants the user holds of one of ``permission_names`` at one
    of ``scope_names``, through their own active assignments or those of the groups they actively belong to."""
    own_grants = _select_grants_with_permissions(
        RoleAssignment, col(RoleAssignment.user_id) == user_id, permission_names, scope_names
    )
    group_grants = _select_grants_with_permissions(
        GroupRoleAssignment,
        col(GroupRoleAssignment.group_id).in_(_active_membership_group_ids(user_id)),
        permission_names,
        scope_names,
    )
    return own_grants.union_all(group_grants).subquery()


async def get_accessible_scope_object_ids(
    user: User,
    permission: "Permission",
    permission_scope: PermissionScope,
    session: AsyncSession,
) -> set[str] | None:
    """Return the ids of the ``permission_scope`` objects at which ``user`` holds ``permission``.

    The user's own active role assignments count, and so do those of the groups the user actively
    belongs to. Two kinds of scope cannot be listed by ids:

    - An objectless scope has no ids to list.
    - A scope under an ancestor object cannot be listed, because a set of ids cannot name the objects a
      role assignment at the ancestor object covers.

    Args:
        user: The user whose role assignments are read.
        permission: The permission the role assignments must carry.
        permission_scope: The scope whose objects are listed.
        session: The database session to read through.

    Returns:
        ``None`` when a role assignment at an objectless ancestor scope, such as ``global``, covers every
        object. An empty set when the user holds the permission nowhere. Otherwise the ids of the objects
        it is held at.

    Raises:
        ValueError: The scope is objectless, or an ancestor of the scope names an object.
    """
    permission_scope.validate_listable()
    permission_scope.validate_flat()
    role_assignments = await get_accessible_scope_role_assignments(user, permission, permission_scope, session)
    if role_assignments is None:
        return None
    return {role_assignment.scope_object_id for role_assignment in role_assignments}


def _reduce_accessible_role_assignments(
    role_assignment_rows: Iterable[tuple[str, str | None]], permission_scope: PermissionScope
) -> set[RoleAssignmentScope] | None:
    """Reduce a user's role assignment rows to the scope objects whose role assignments cover a scope's objects.

    Each row is a scope name and an object id. The chain is the scope and its ancestor scopes. A row counts
    by where it sits on the chain:

    - A row at an objectless scope on the chain, with no object id, covers every object. The scope itself
      counts when it is objectless.
    - A row at the scope or at an object-bearing ancestor scope, with an object id, gives the scope
      object it is held at.
    - A row at an object-bearing scope with no object id gives nothing and is dropped.
    - A row at an objectless scope with an object id is dropped too.
    - A row at a scope outside the chain is dropped too.

    Args:
        role_assignment_rows: The rows of the role assignments the user holds, each a scope name and an
            object id.
        permission_scope: The scope whose objects are listed.

    Returns:
        ``None`` when the permission is held everywhere. An empty set when it is held nowhere. Otherwise
        the scope objects the role assignments are held at.
    """
    chain = [permission_scope, *permission_scope.get_parents()]
    objectless_names = {scope.name for scope in chain if isinstance(scope, ObjectlessPermissionScope)}
    object_names = {scope.name for scope in chain} - objectless_names
    role_assignments: set[RoleAssignmentScope] = set()
    for scope_name, object_id in role_assignment_rows:
        if scope_name in objectless_names and object_id is None:
            return None
        if scope_name in object_names and object_id is not None:
            role_assignments.add(RoleAssignmentScope(scope_name, object_id))
    return role_assignments


async def get_accessible_scope_role_assignments(
    user: User,
    permission: "Permission",
    permission_scope: PermissionScope,
    session: AsyncSession,
) -> set[RoleAssignmentScope] | None:
    """Get the scope objects at which a user holds a permission that covers the objects of a scope.

    A role assignment counts when it is held at the scope itself or at one of its ancestor scopes, because
    a role assignment at an ancestor object covers every object beneath it. The user's own active role
    assignments count, and so do those of the groups the user actively belongs to. They are read in one
    query.

    Args:
        user: The user whose role assignments are read.
        permission: The permission the role assignments must carry.
        permission_scope: The scope whose objects are listed.
        session: The database session to read through.

    Returns:
        ``None`` when a role assignment at an objectless scope covers every object. An empty set when the
        permission is held nowhere. Otherwise the scope objects the role assignments are held at.
    """
    scope_names = {permission_scope.name, *(parent.name for parent in permission_scope.get_parents())}
    role_assignments = _select_user_grants(user.id, {permission.name}, scope_names)
    result = await session.exec(select(role_assignments.c.scope, role_assignments.c.scope_object_id))
    return _reduce_accessible_role_assignments(result.all(), permission_scope)


def _check_permission_grant(
    grants: set[tuple[str, str | None]], permission_scope: PermissionScope, scope_path: str | None
) -> bool:
    """Say whether the role assignments of one permission satisfy a check at a scope.

    What satisfies the check depends on what it names:

    - With a scope path, a role assignment must be on the scope chain of the path.
    - Without a scope path, an object-bearing scope is satisfied by a role assignment at any of its
      objects, at any object of an ancestor scope, or at an objectless ancestor scope.
    - An objectless scope is satisfied by a role assignment at the scope itself or at an ancestor scope.

    Args:
        grants: The pairs of scope name and object id at which the user holds the checked permission.
        permission_scope: The scope the check is made at.
        scope_path: The path of the checked object, or ``None`` for a check that names no object.

    Returns:
        True when the role assignments satisfy the check.
    """
    if scope_path is None and not isinstance(permission_scope, ObjectlessPermissionScope):
        covered = _reduce_accessible_role_assignments(grants, permission_scope)
        return covered is None or bool(covered)
    return not grants.isdisjoint(permission_scope.scope_chain(scope_path))


async def batched_can(user: User, check_queries: list[PermissionCheckQuery], session: AsyncSession) -> list[bool]:
    """Return, in order, whether user holds each check query's permission at its scope, in one read.

    The user's own active role assignments count, and so do those of the groups the user actively belongs
    to. What authorizes a check depends on its scope path:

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
    permission_names = {check_query.permission.name for check_query in check_queries}
    scope_names = {
        name for check_query in check_queries for name, _ in check_query.scope.scope_chain(check_query.scope_path)
    }
    scope_names.update(
        parent.name
        for check_query in check_queries
        if check_query.scope_path is None
        for parent in check_query.scope.get_parents()
    )
    # ponytail: a check fetches every role assignment of its permission at the scopes it names; narrow the
    # filter to the checked objects if users come to hold thousands of object role assignments.
    grants = _select_user_grants(user.id, permission_names, scope_names)
    result = await session.exec(select(grants.c.permission, grants.c.scope, grants.c.scope_object_id))
    grants_by_permission: defaultdict[str, set[tuple[str, str | None]]] = defaultdict(set)
    for permission_name, scope, scope_object_id in result.all():
        grants_by_permission[permission_name].add((scope, scope_object_id))
    return [
        _check_permission_grant(
            grants_by_permission[check_query.permission.name], check_query.scope, check_query.scope_path
        )
        for check_query in check_queries
    ]
