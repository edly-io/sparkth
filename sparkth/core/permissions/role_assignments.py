"""Role assignments: assigning, revoking and reading them, and removing the ones scoped to an object.

Reads return only active assignments. Deleting an object removes every user and group assignment scoped to it.
An assignment at the ``plugin`` scope can be checked against the loaded plugins before it is stored.
Each active assignment removed is recorded as a ``role.unassigned`` or ``group.role_revoked`` audit event.
"""

import typing
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    String,
    Subquery,
    and_,
    case,
    cast,
    delete,
    func,
    insert,
    null,
    or_,
    union,
    union_all,
)
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from sparkth.core.models.user import User
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.enums import RoleAssignmentSource
from sparkth.core.permissions.exceptions import (
    PermissionNotGrantableAtScope,
    RoleAlreadyAssigned,
    RoleAssignmentNotFound,
)
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
)
from sparkth.core.permissions.scopes import GLOBAL, PERMISSION_SCOPES, PLUGIN, USER, PermissionScope
from sparkth.core.permissions.types import (
    GroupRoleAssignmentSummary,
    RoleAssignmentsByUserPage,
    RoleAssignmentWithUser,
    UserRoleAssignmentSummary,
)
from sparkth.core.plugins import get_plugin_loader
from sparkth.core.plugins.exceptions import PluginNotLoaded
from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    GroupRoleRevokedAuditEvent,
    RoleAssignedAuditEvent,
    RoleUnassignedAuditEvent,
)
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


def validate_plugin_scope_object(permission_scope: PermissionScope, scope_object_id: str | None) -> None:
    """Raise when a ``plugin`` scope names a plugin that is not loaded.

    An assignment at a plugin that is not loaded would reach no plugin. Only the ``plugin`` scope is checked: any
    other scope passes with the object id as given, and so does a ``plugin`` scope without an object id.
    """
    if permission_scope is not PLUGIN or scope_object_id is None:
        return
    loaded = [name for name, _ in get_plugin_loader().get_loaded_plugins()]
    if scope_object_id not in loaded:
        raise PluginNotLoaded(scope_object_id)


def create_role_assignment_audit_snapshot(
    assignment: RoleAssignment | GroupRoleAssignment, role_name: str
) -> dict[str, int | str | None]:
    """Create the audit snapshot of a role assignment: a role given at a scope, to a user or to a group.

    Reads the scope's name from the assignment, so an assignment whose scope is no longer registered can
    still be snapshotted.

    Args:
        assignment: The assignment that changed.
        role_name: The name of the assigned role when the assignment changed.

    Returns:
        The snapshot to record as the assignment's value before or after the change.
    """
    return {
        "role_id": assignment.role_id,
        "role": role_name,
        "scope": assignment.scope,
        "scope_object_id": assignment.scope_object_id,
    }


async def assign_role_to_users(
    role_name: str,
    user_ids: list[int],
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[RoleAssignment]:
    """Give several users a role at one scope.

    The role and the scope are checked once for all the users, and the assignments are stored in one
    insert. Each assignment records ``role.assigned`` in the caller's transaction.

    Args:
        role_name: The name of the role to give.
        user_ids: The users who get the role.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        One assignment per user, in the order of ``user_ids``.

    Raises:
        RoleNotFound: No role has that name.
        InvalidScopeObjectId: The scope cannot name the object id it is given.
        PermissionNotFound: A permission of the role is no longer registered.
        PermissionNotGrantableAtScope: A permission of the role cannot be granted at the scope.
        RoleAlreadyAssigned: One of the users already holds the role at the scope. Nothing is stored.
    """
    # Importing here to avoid cyclic import
    from sparkth.core.permissions.roles import get_role_or_raise, get_role_permissions

    permission_scope.validate_object_id(scope_object_id)
    role = await get_role_or_raise(name=role_name, session=session)
    for permission in await get_role_permissions(typing.cast(int, role.id), session):
        if not permission.is_grantable_at(permission_scope):
            raise PermissionNotGrantableAtScope(permission.name, permission_scope.name)
    return await _create_bulk_role_assignments(role, user_ids, permission_scope, scope_object_id, session)


async def assign_role_to_user(
    role_name: str,
    user_id: int,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> RoleAssignment:
    """Give a user a role at a scope.

    The assignment records ``role.assigned`` in the caller's transaction.

    Args:
        role_name: The name of the role to give.
        user_id: The user who gets the role.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        The assignment that links the user to the role at the scope.

    Raises:
        RoleNotFound: No role has that name.
        InvalidScopeObjectId: The scope cannot name the object id it is given.
        PermissionNotFound: A permission of the role is no longer registered.
        PermissionNotGrantableAtScope: A permission of the role cannot be granted at the scope.
        RoleAlreadyAssigned: The user already holds the role at the scope.
    """
    [assignment] = await assign_role_to_users(role_name, [user_id], permission_scope, scope_object_id, session)
    return assignment


async def _create_bulk_role_assignments(
    role: Role,
    user_ids: list[int],
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[RoleAssignment]:
    """Create several users' assignments of a role at a scope in one insert, and record each in the audit trail.

    Args:
        role: The role to give.
        user_ids: The users who get the role.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        One assignment per user, in the order of ``user_ids``.

    Raises:
        RoleAlreadyAssigned: One of the users already holds the role at the scope. Nothing is stored.
    """
    if not user_ids:
        return []
    rows = [
        {"user_id": user_id, "role_id": role.id, "scope": permission_scope.name, "scope_object_id": scope_object_id}
        for user_id in user_ids
    ]
    try:
        # Insert inside a savepoint so a unique-index violation rolls back cleanly without
        # poisoning the surrounding transaction.
        async with session.begin_nested():
            result = await session.exec(insert(RoleAssignment).values(rows).returning(RoleAssignment))
            created = {assignment.user_id: assignment for assignment in result.scalars().all()}
    except IntegrityError as error:
        logger.info("Role %s is already assigned at the %s scope.", role.name, permission_scope.name)
        raise RoleAlreadyAssigned(role.name, permission_scope.name) from error
    # The database returns the new rows in no fixed order.
    assignments = [created[user_id] for user_id in user_ids]
    for assignment in assignments:
        await record_event(
            session,
            RoleAssignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="user", id=str(assignment.user_id)),
                change=AuditChange(new=create_role_assignment_audit_snapshot(assignment, role.name)),
            ),
        )
    return assignments


async def assign_default_roles(user_id: int, session: AsyncSession) -> list[RoleAssignment]:
    """Assign the default user role at user_id's own ``user`` scope and the plugin user role at ``global``.

    Called for every new account in the transaction that creates it. Returns both assignments,
    the user role first. Raises RoleNotFound if either role has not been seeded.
    """
    user_role = await assign_role_to_user(SPARKTH_USER_ROLE, user_id, USER, str(user_id), session)
    plugin_role = await assign_role_to_user(PLUGIN_USER_ROLE, user_id, GLOBAL, None, session)
    return [user_role, plugin_role]


async def revoke_role(
    user_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> int:
    """Soft-delete all active assignments of role_name for user_id at the given permission scope.

    Returns the number of assignments revoked. Revoking an active assignment records
    ``role.unassigned`` in the caller's transaction; a call that finds nothing active (including
    an unknown role name) returns 0 and records nothing. Raises InvalidScopeObjectId if the
    (permission_scope, scope_object_id) pairing is invalid (see PermissionScope.validate_object_id).
    """
    permission_scope.validate_object_id(scope_object_id)
    statement = (
        select(RoleAssignment)
        .join(Role, col(Role.id) == col(RoleAssignment.role_id))
        .where(
            RoleAssignment.user_id == user_id,
            Role.name == role_name,
            RoleAssignment.scope == permission_scope.name,
            RoleAssignment.scope_object_id == scope_object_id,
            RoleAssignment.is_deleted == False,
        )
    )
    assignments = (await session.exec(statement)).all()
    for assignment in assignments:
        # Already tracked by the session (they came from this query), so mutating them marks
        # them dirty — no session.add needed.
        assignment.soft_delete()
    await session.flush()
    if assignments:
        await record_event(
            session,
            RoleUnassignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="user", id=str(user_id)),
                change=AuditChange(old=create_role_assignment_audit_snapshot(assignments[0], role_name)),
            ),
        )
    return len(assignments)


async def get_user_assignments_of_role(
    role_id: int, session: AsyncSession, *, limit: int, offset: int
) -> list[RoleAssignmentWithUser]:
    """Return a page of the role's active user assignments, each with its user, ordered by assignment id.

    Raises when the role does not exist. An assignment whose user account is soft-deleted or no
    longer exists is left out, and paging counts only the rows that remain.
    """
    # Importing here to avoid cyclic import
    from sparkth.core.permissions.roles import get_role_or_raise

    await get_role_or_raise(role_id, session=session)
    result = await session.exec(
        select(RoleAssignment, User)
        .join(User, col(User.id) == col(RoleAssignment.user_id))
        .where(RoleAssignment.role_id == role_id, RoleAssignment.is_deleted == False, User.is_deleted == False)
        .order_by(col(RoleAssignment.id))
        .limit(limit)
        .offset(offset)
    )
    return [RoleAssignmentWithUser(assignment, user) for assignment, user in result.all()]


async def get_role_assignment_scopes(role_id: int, session: AsyncSession) -> list[PermissionScope]:
    """Get the scope kinds a role is assigned at, to a user or a group.

    Args:
        role_id: The role whose assignments to read.
        session: The database session to read through.

    Returns:
        The scopes in the order of their names, each once. A revoked assignment is left out, and so is a
        scope that is no longer registered.
    """
    user_scopes = select(RoleAssignment.scope).where(
        RoleAssignment.role_id == role_id, col(RoleAssignment.is_deleted) == False
    )
    group_scopes = select(GroupRoleAssignment.scope).where(
        GroupRoleAssignment.role_id == role_id, col(GroupRoleAssignment.is_deleted) == False
    )
    assigned_scopes = union(user_scopes, group_scopes).subquery()
    scope_names = (await session.exec(select(assigned_scopes.c.scope))).all()
    return [scope for name in sorted(scope_names) if (scope := PERMISSION_SCOPES.get(name)) is not None]


async def get_role_assignment(assignment_id: int, role_id: int, session: AsyncSession) -> RoleAssignment:
    """Return the active user assignment with this id and role, or raise RoleAssignmentNotFound."""
    statement = select(RoleAssignment).where(
        RoleAssignment.id == assignment_id,
        RoleAssignment.role_id == role_id,
        RoleAssignment.is_deleted == False,
    )
    assignment = (await session.exec(statement)).first()
    if assignment is None:
        raise RoleAssignmentNotFound(assignment_id)
    return assignment


async def record_active_user_role_assignments_removed(match: ColumnElement[bool], session: AsyncSession) -> None:
    """Record ``role.unassigned`` for each active user assignment satisfying ``match``."""
    user_rows = await session.exec(
        select(RoleAssignment, Role.name)
        .join(Role, col(Role.id) == col(RoleAssignment.role_id))
        .where(match, RoleAssignment.is_deleted == False)
        .order_by(col(RoleAssignment.id))
    )
    for assignment, role_name in user_rows.all():
        await record_event(
            session,
            RoleUnassignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="user", id=str(assignment.user_id)),
                change=AuditChange(old=create_role_assignment_audit_snapshot(assignment, role_name)),
            ),
        )


async def record_active_group_role_assignments_removed(match: ColumnElement[bool], session: AsyncSession) -> None:
    """Record ``group.role_revoked`` for each active group assignment satisfying ``match``."""
    group_rows = await session.exec(
        select(GroupRoleAssignment, Role.name)
        .join(Role, col(Role.id) == col(GroupRoleAssignment.role_id))
        .where(match, GroupRoleAssignment.is_deleted == False)
        .order_by(col(GroupRoleAssignment.id))
    )
    for assignment, role_name in group_rows.all():
        await record_event(
            session,
            GroupRoleRevokedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="group", id=str(assignment.group_id)),
                change=AuditChange(old=create_role_assignment_audit_snapshot(assignment, role_name)),
            ),
        )


async def delete_role_assignments_at_object(
    permission_scope: PermissionScope,
    scope_object_id: str,
    session: AsyncSession,
) -> None:
    """Delete every user and group assignment scoped to one object, active and revoked.

    Each active assignment is recorded first (``role.unassigned`` per user assignment, then
    ``group.role_revoked`` per group assignment), snapshotted from the row's own scope strings so a
    scope that is no longer registered still works; revoked rows record nothing.
    ``scope_object_id`` is matched exactly. Flushes in the caller's transaction, never commits.
    """
    user_match = and_(
        col(RoleAssignment.scope) == permission_scope.name, col(RoleAssignment.scope_object_id) == scope_object_id
    )
    group_match = and_(
        col(GroupRoleAssignment.scope) == permission_scope.name,
        col(GroupRoleAssignment.scope_object_id) == scope_object_id,
    )
    await record_active_user_role_assignments_removed(user_match, session)
    await record_active_group_role_assignments_removed(group_match, session)
    await session.exec(delete(RoleAssignment).where(user_match))
    await session.exec(delete(GroupRoleAssignment).where(group_match))
    await session.flush()


def _get_user_role_assignments() -> Select[Any]:
    """Get the query of the active role assignments of users who are not deleted.

    Returns:
        A select with one row per assignment.
    """
    return (
        Select(
            col(RoleAssignment.id),
            col(RoleAssignment.user_id).label("assignee_id"),
            col(User.name).label("assignee_name"),
            col(RoleAssignment.role_id),
            col(RoleAssignment.scope),
            col(RoleAssignment.scope_object_id),
            col(RoleAssignment.created_at).label("assigned_at"),
        )
        .join(User, col(User.id) == col(RoleAssignment.user_id))
        .where(col(RoleAssignment.is_deleted) == False, col(User.is_deleted) == False)
    )


def _is_assigned_by_system(role_assignments: Subquery) -> ColumnElement[bool]:
    """Say which role assignments the system made.

    Args:
        role_assignments: The assignments to test, joined to their role.

    Returns:
        A condition true for the default user role at the account's own scope and the plugin user role at global.
    """
    is_own_user_role = and_(
        col(Role.name) == SPARKTH_USER_ROLE,
        role_assignments.c.scope == USER.name,
        role_assignments.c.scope_object_id == cast(role_assignments.c.assignee_id, String),
    )
    is_plugin_user_role = and_(col(Role.name) == PLUGIN_USER_ROLE, role_assignments.c.scope == GLOBAL.name)
    return or_(is_own_user_role, is_plugin_user_role)


def _get_group_role_assignments() -> Select[Any]:
    """Get the query of the active role assignments of groups, once for each active member who is not deleted.

    Returns:
        A select with one row per member and assignment: the users' assignment columns with the member as the
        assignee, then the member's username and the group's id and name. A member holds the role since
        they joined the group or since the group was given it, whichever came later.
    """
    joined_at = col(GroupMembership.created_at)
    group_assigned_at = col(GroupRoleAssignment.created_at)
    return (
        Select(
            col(GroupRoleAssignment.id),
            col(GroupMembership.user_id),
            col(User.name),
            col(GroupRoleAssignment.role_id),
            col(GroupRoleAssignment.scope),
            col(GroupRoleAssignment.scope_object_id),
            case((joined_at > group_assigned_at, joined_at), else_=group_assigned_at),
            col(User.username),
            col(GroupRoleAssignment.group_id),
            col(Group.name),
        )
        .join(GroupMembership, col(GroupMembership.group_id) == col(GroupRoleAssignment.group_id))
        .join(Group, col(Group.id) == col(GroupRoleAssignment.group_id))
        .join(User, col(User.id) == col(GroupMembership.user_id))
        .where(
            col(GroupRoleAssignment.is_deleted) == False,
            col(GroupMembership.is_deleted) == False,
            col(User.is_deleted) == False,
        )
    )


def _get_filtered_role_assignments(
    role_ids: set[int] | None, scopes: list[str] | None, search: str | None
) -> Select[Any]:
    """Get the query of the active role assignments of users that match the filters, each with its role name and source.

    A filter given as ``None`` is not applied.

    Args:
        role_ids: The roles to filter the assignments by.
        scopes: The scopes to filter the assignments by.
        search: The words to filter the users by. A name must contain all of them, whatever their case.

    Returns:
        A select with one row per assignment: those given to users, and those of groups for each of their members.
    """
    user_assignments = _get_user_role_assignments().add_columns(
        col(User.username).label("assignee_username"),
        cast(null(), Integer).label("group_id"),
        cast(null(), String).label("group_name"),
    )
    assignments = union_all(user_assignments, _get_group_role_assignments()).subquery()
    source = case(
        (assignments.c.group_id.is_not(None), RoleAssignmentSource.ASSIGNED_BY_GROUP.value),
        (_is_assigned_by_system(assignments), RoleAssignmentSource.ASSIGNED_BY_SYSTEM.value),
        else_=RoleAssignmentSource.ASSIGNED_BY_USER.value,
    )
    filtered_assignments: Select[Any] = Select(
        assignments, col(Role.name).label("role_name"), source.label("source")
    ).join(Role, col(Role.id) == assignments.c.role_id)
    if role_ids is not None:
        filtered_assignments = filtered_assignments.where(assignments.c.role_id.in_(role_ids))
    if scopes is not None:
        filtered_assignments = filtered_assignments.where(assignments.c.scope.in_(scopes))
    if search is not None:
        for word in search.split():
            filtered_assignments = filtered_assignments.where(
                assignments.c.assignee_name.icontains(word, autoescape=True)
            )
    return filtered_assignments


def _paginate_role_assignments(role_assignments: Select[Any], limit: int, offset: int) -> Select[Any]:
    """Paginate the role assignments to one page of users, in order, with the total number of users.

    Args:
        role_assignments: The assignments to page, each with its source.
        limit: The most users to keep.
        offset: How many users to skip.

    Returns:
        A select of the assignments of the users on the page, with ``total`` on every row. Users are ordered by their
        newest assignment, newest first, and users who only have assignments made by the system come last. Each user's
        assignments are ordered: made by a user, then held through a group, then made by the system.
    """
    rows = role_assignments.subquery()
    # ``rows.c`` gives the columns of the assignments. For each assignee, work out: whether the system made every
    # assignment, the date of their newest other assignment, and the position of each assignment.
    is_assigned_by_system = rows.c.source == RoleAssignmentSource.ASSIGNED_BY_SYSTEM.value
    source_order = case(
        (rows.c.source == RoleAssignmentSource.ASSIGNED_BY_USER.value, 0),
        (rows.c.source == RoleAssignmentSource.ASSIGNED_BY_GROUP.value, 1),
        else_=2,
    )
    assignee = rows.c.assignee_id
    rows_with_assignee_details = Select(
        rows,
        func.min(case((is_assigned_by_system, 1), else_=0)).over(partition_by=assignee).label("only_system"),
        func.max(case((is_assigned_by_system, None), else_=rows.c.assigned_at))
        .over(partition_by=assignee)
        .label("newest_assigned_at"),
        func.row_number()
        .over(partition_by=assignee, order_by=(source_order, rows.c.assigned_at.desc(), rows.c.id.desc()))
        .label("position"),
    ).subquery()
    # Assignees with only assignments made by the system last; the others by their newest assignment, newest first.
    assignee_sort_order = (
        rows_with_assignee_details.c.only_system,
        rows_with_assignee_details.c.newest_assigned_at.desc(),
        rows_with_assignee_details.c.assignee_id.desc(),
    )
    ranked = Select(
        rows_with_assignee_details,
        func.dense_rank().over(order_by=assignee_sort_order).label("assignee_rank"),
        func.sum(case((rows_with_assignee_details.c.position == 1, 1), else_=0)).over().label("total"),
    ).subquery()
    return (
        Select(ranked)
        .where(ranked.c.assignee_rank > offset, ranked.c.assignee_rank <= offset + limit)
        .order_by(ranked.c.assignee_rank, ranked.c.position)
    )


def _get_user_or_group_role_assignment_summary(row: Row[Any]) -> UserRoleAssignmentSummary | GroupRoleAssignmentSummary:
    """Get the user or group role assignment summary that one row describes.

    Args:
        row: One assignment, with its group when the user holds the role through one.

    Returns:
        A group role assignment summary when the row names a group, else a user role assignment summary.
    """
    summary_fields: dict[str, Any] = {
        "id": row.id,
        "assignee_id": row.assignee_id,
        "assignee_name": row.assignee_name,
        "assignee_username": row.assignee_username,
        "role_id": row.role_id,
        "role_name": row.role_name,
        "scope": row.scope,
        "scope_object_id": row.scope_object_id,
        "source": RoleAssignmentSource(row.source),
        "assigned_at": row.assigned_at,
    }
    if row.group_id is None:
        return UserRoleAssignmentSummary(**summary_fields)
    return GroupRoleAssignmentSummary(**summary_fields, group_id=row.group_id, group_name=row.group_name)


async def get_paginated_user_role_assignments(
    role_ids: set[int] | None,
    limit: int,
    offset: int,
    session: AsyncSession,
    # The optional filters come last, so they can have a default.
    scopes: list[str] | None = None,
    search: str | None = None,
) -> RoleAssignmentsByUserPage:
    """Get one page of users with all their active role assignments, in one query.

    A filter given as ``None`` is not applied.

    Args:
        role_ids: The roles to filter the assignments by.
        limit: The most users to return.
        offset: How many users to skip.
        session: The database session to read with.
        scopes: The scopes to filter the assignments by.
        search: The words to filter the users by. A name must contain all of them, whatever their case.

    Returns:
        The assignment summaries of the users on the page, and the total number of users.

        Users are ordered by their newest assignment, newest first. Users who only have assignments made by the system
        come last. Each user's assignments are ordered: made by a user, then held through a group, then made by the
        system.
    """
    filtered_assignments = _get_filtered_role_assignments(role_ids, scopes, search)
    page = _paginate_role_assignments(filtered_assignments, limit, offset)
    result = (await session.exec(page)).all()
    assignments = [_get_user_or_group_role_assignment_summary(row) for row in result]
    total = result[0].total if result else 0
    return RoleAssignmentsByUserPage(assignments, total)
