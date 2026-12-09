"""Role grants: assigning, revoking and reading a role's assignments, and removing grants scoped to an object.

Reads return only active assignments. Deleting an object removes every user and group grant scoped to it.
A grant at the ``plugin`` scope can be checked against the loaded plugins before it is stored.
Each active grant removed is recorded as a ``role.unassigned`` or ``group.role_revoked`` audit event.
"""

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
    union_all,
)
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from sparkth.core.models.user import User
from sparkth.core.permissions import get_permission
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.enums import GrantSource
from sparkth.core.permissions.exceptions import PermissionNotGrantableAtScope, RoleAssignmentNotFound, RoleNotFound
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
)
from sparkth.core.permissions.scopes import GLOBAL, PLUGIN, USER, PermissionScope
from sparkth.core.permissions.types import (
    GroupRoleGrant,
    RoleAssignmentWithUser,
    RoleGrantsByUserPage,
    UserRoleGrant,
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


def validate_plugin_scope_object(permission_scope: PermissionScope, scope_object_id: str | None) -> None:
    """Raise when a ``plugin`` scope names a plugin that is not loaded.

    A grant at a plugin that is not loaded would reach no plugin. Only the ``plugin`` scope is checked: any
    other scope kind passes with the object id as given, and so does a ``plugin`` scope without an object id.
    """
    if permission_scope is not PLUGIN or scope_object_id is None:
        return
    loaded = [name for name, _ in get_plugin_loader().get_loaded_plugins()]
    if scope_object_id not in loaded:
        raise PluginNotLoaded(scope_object_id)


def create_grant_audit_snapshot(role_name: str, scope_name: str, scope_object_id: str | None) -> dict[str, str | None]:
    """Audit snapshot of a role grant at a scope, shared by user and group assignments.

    Takes the scope's stored name, so a grant whose scope kind is no longer registered can
    still be snapshotted from its own row.
    """
    return {"role": role_name, "scope": scope_name, "scope_object_id": scope_object_id}


async def _get_role_assignment_or_none(
    user_id: int,
    role_id: int,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> RoleAssignment | None:
    """Return the user's active assignment of role_id at the exact scope, or None."""
    statement = (
        select(RoleAssignment)
        .where(
            RoleAssignment.user_id == user_id,
            RoleAssignment.role_id == role_id,
            RoleAssignment.scope == permission_scope.name,
            RoleAssignment.scope_object_id == scope_object_id,
            RoleAssignment.is_deleted == False,
        )
        .limit(1)
    )
    return (await session.exec(statement)).first()


async def _get_role_assignments(
    user_ids: list[int],
    role_id: int,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[RoleAssignment]:
    """Get the active assignments of a role at a scope that any of several users hold.

    Args:
        user_ids: The users to look among.
        role_id: The role that is assigned.
        permission_scope: The scope kind it is assigned at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to read through.

    Returns:
        One assignment for each of the users who holds the role there. The others are left out.
    """
    statement = select(RoleAssignment).where(
        col(RoleAssignment.user_id).in_(user_ids),
        RoleAssignment.role_id == role_id,
        RoleAssignment.scope == permission_scope.name,
        RoleAssignment.scope_object_id == scope_object_id,
        RoleAssignment.is_deleted == False,
    )
    return list((await session.exec(statement)).all())


async def assign_role_to_users(
    user_ids: list[int],
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[RoleAssignment]:
    """Give several users a role at one scope.

    The role and the scope are checked once for all the users. A user who already holds the role there
    keeps the existing assignment. Each new assignment records ``role.assigned`` in the caller's
    transaction.

    Args:
        user_ids: The users who get the role.
        role_name: The name of the role to give.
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
    """
    # Imported here because the roles module imports this one.
    from sparkth.core.permissions.roles import get_role_or_raise, get_role_permissions

    permission_scope.validate_object_id(scope_object_id)
    role = await get_role_or_raise(session, name=role_name)
    if role.id is None:
        raise RoleNotFound(role_name)
    permissions = await get_role_permissions(role.id, session)
    for permission_name in permissions:
        if not get_permission(permission_name).is_grantable_at(permission_scope):
            raise PermissionNotGrantableAtScope(permission_name, permission_scope.name)
    assignments = {
        assignment.user_id: assignment
        for assignment in await _get_role_assignments(user_ids, role.id, permission_scope, scope_object_id, session)
    }
    # A user listed twice gets the role once.
    new_user_ids = [user_id for user_id in dict.fromkeys(user_ids) if user_id not in assignments]
    for assignment in await _create_bulk_role_assignments(
        new_user_ids, role.id, role_name, permission_scope, scope_object_id, session
    ):
        assignments[assignment.user_id] = assignment
    return [assignments[user_id] for user_id in user_ids]


async def assign_role_to_user(
    user_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> RoleAssignment:
    """Give a user a role at a scope.

    A user who already holds the role there keeps the existing assignment. A new assignment records
    ``role.assigned`` in the caller's transaction.

    Args:
        user_id: The user who gets the role.
        role_name: The name of the role to give.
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
    """
    # Imported here because the roles module imports this one.
    from sparkth.core.permissions.roles import get_role_or_raise, get_role_permissions

    permission_scope.validate_object_id(scope_object_id)
    role = await get_role_or_raise(session, name=role_name)
    if role.id is None:
        raise RoleNotFound(role_name)
    permissions = await get_role_permissions(role.id, session)
    for permission_name in permissions:
        if not get_permission(permission_name).is_grantable_at(permission_scope):
            raise PermissionNotGrantableAtScope(permission_name, permission_scope.name)
    return await _get_or_create_role_assignment(user_id, role.id, role_name, permission_scope, scope_object_id, session)


async def _get_or_create_role_assignment(
    user_id: int,
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> RoleAssignment:
    """Get the user's active assignment of a role at a scope, creating it when there is none.

    Args:
        user_id: The user who gets the role.
        role_id: The role to give.
        role_name: The role's name, for the audit record.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        The existing assignment, or the one just created.
    """
    assignment = await _get_role_assignment_or_none(user_id, role_id, permission_scope, scope_object_id, session)
    if assignment is None:
        assignment = await _create_role_assignment(
            user_id, role_id, role_name, permission_scope, scope_object_id, session
        )
    return assignment


async def _create_role_assignment(
    user_id: int,
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> RoleAssignment:
    """Create the user's assignment of a role at a scope and record it in the audit trail.

    If another request creates the same assignment first, that assignment is returned and nothing is recorded.

    Args:
        user_id: The user who gets the role.
        role_id: The role to give.
        role_name: The role's name, for the audit record.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        The assignment just created, or the one the other request created.

    Raises:
        IntegrityError: The assignment could not be stored and no other request created it.
    """
    try:
        # Insert inside a savepoint so a unique-index violation rolls back cleanly without
        # poisoning the surrounding transaction.
        async with session.begin_nested():
            assignment = RoleAssignment(
                user_id=user_id, role_id=role_id, scope=permission_scope.name, scope_object_id=scope_object_id
            )
            session.add(assignment)
            await session.flush()
    except IntegrityError:
        # A concurrent assign_role_to_user inserted the same (user, role, scope) after our check, so
        # the unique index rejected ours. Re-query and return that winner to stay idempotent;
        # if it's somehow still not visible, re-raise.
        winner = await _get_role_assignment_or_none(user_id, role_id, permission_scope, scope_object_id, session)
        if winner is None:
            raise
        return winner
    await record_event(
        session,
        RoleAssignedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=AuditTarget(type="user", id=str(user_id)),
            change=AuditChange(new=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
        ),
    )
    return assignment


async def _create_bulk_role_assignments(
    user_ids: list[int],
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[RoleAssignment]:
    """Create several users' assignments of a role at a scope in one insert, and record each in the audit trail.

    Args:
        user_ids: The users who get the role. None of them holds it at the scope yet.
        role_id: The role to give.
        role_name: The role's name, for the audit record.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        One assignment per user, in the order of ``user_ids``.

    Raises:
        IntegrityError: An assignment could not be stored, such as one a user already holds.
    """
    if not user_ids:
        return []
    rows = [
        {"user_id": user_id, "role_id": role_id, "scope": permission_scope.name, "scope_object_id": scope_object_id}
        for user_id in user_ids
    ]
    # Insert inside a savepoint so a unique-index violation rolls back cleanly without
    # poisoning the surrounding transaction.
    async with session.begin_nested():
        result = await session.exec(insert(RoleAssignment).values(rows).returning(RoleAssignment))
        created = {assignment.user_id: assignment for assignment in result.scalars().all()}
    # The database returns the new rows in no fixed order.
    assignments = [created[user_id] for user_id in user_ids]
    for assignment in assignments:
        await record_event(
            session,
            RoleAssignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="user", id=str(assignment.user_id)),
                change=AuditChange(new=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
            ),
        )
    return assignments


async def assign_default_roles(user_id: int, session: AsyncSession) -> list[RoleAssignment]:
    """Assign the default user role at user_id's own ``user`` scope and the plugin user role at ``global``.

    Called for every new account in the transaction that creates it. Returns both assignments,
    the user role first. Raises RoleNotFound if either role has not been seeded.
    """
    user_role = await assign_role_to_user(user_id, SPARKTH_USER_ROLE, USER, str(user_id), session)
    plugin_role = await assign_role_to_user(user_id, PLUGIN_USER_ROLE, GLOBAL, None, session)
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
                change=AuditChange(old=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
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
    if await session.get(Role, role_id) is None:
        raise RoleNotFound(str(role_id))
    result = await session.exec(
        select(RoleAssignment, User)
        .join(User, col(User.id) == col(RoleAssignment.user_id))
        .where(RoleAssignment.role_id == role_id, RoleAssignment.is_deleted == False, User.is_deleted == False)
        .order_by(col(RoleAssignment.id))
        .limit(limit)
        .offset(offset)
    )
    return [RoleAssignmentWithUser(assignment, user) for assignment, user in result.all()]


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


async def record_active_user_grants_removed(match: ColumnElement[bool], session: AsyncSession) -> None:
    """Record ``role.unassigned`` for each active user assignment satisfying ``match``."""
    user_rows = await session.exec(
        select(RoleAssignment.user_id, Role.name, RoleAssignment.scope, RoleAssignment.scope_object_id)
        .join(Role, col(Role.id) == col(RoleAssignment.role_id))
        .where(match, RoleAssignment.is_deleted == False)
        .order_by(col(RoleAssignment.id))
    )
    for user_id, role_name, scope_name, object_id in user_rows.all():
        await record_event(
            session,
            RoleUnassignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="user", id=str(user_id)),
                change=AuditChange(old=create_grant_audit_snapshot(role_name, scope_name, object_id)),
            ),
        )


async def record_active_group_grants_removed(match: ColumnElement[bool], session: AsyncSession) -> None:
    """Record ``group.role_revoked`` for each active group assignment satisfying ``match``."""
    group_rows = await session.exec(
        select(GroupRoleAssignment.group_id, Role.name, GroupRoleAssignment.scope, GroupRoleAssignment.scope_object_id)
        .join(Role, col(Role.id) == col(GroupRoleAssignment.role_id))
        .where(match, GroupRoleAssignment.is_deleted == False)
        .order_by(col(GroupRoleAssignment.id))
    )
    for group_id, role_name, scope_name, object_id in group_rows.all():
        await record_event(
            session,
            GroupRoleRevokedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=AuditTarget(type="group", id=str(group_id)),
                change=AuditChange(old=create_grant_audit_snapshot(role_name, scope_name, object_id)),
            ),
        )


async def delete_grants_at_object(
    permission_scope: PermissionScope,
    scope_object_id: str,
    session: AsyncSession,
) -> None:
    """Delete every user and group grant scoped to one object, active and revoked.

    Each active grant is recorded first (``role.unassigned`` per user grant, then
    ``group.role_revoked`` per group grant), snapshotted from the row's own scope strings so a
    scope kind that is no longer registered still works; revoked rows record nothing.
    ``scope_object_id`` is matched exactly. Flushes in the caller's transaction, never commits.
    """
    user_match = and_(
        col(RoleAssignment.scope) == permission_scope.name, col(RoleAssignment.scope_object_id) == scope_object_id
    )
    group_match = and_(
        col(GroupRoleAssignment.scope) == permission_scope.name,
        col(GroupRoleAssignment.scope_object_id) == scope_object_id,
    )
    await record_active_user_grants_removed(user_match, session)
    await record_active_group_grants_removed(group_match, session)
    await session.exec(delete(RoleAssignment).where(user_match))
    await session.exec(delete(GroupRoleAssignment).where(group_match))
    await session.flush()


def _select_active_user_grants() -> Select[Any]:
    """Select the active role assignments of users who are not deleted.

    Returns:
        A select with one row per grant.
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


def _is_granted_by_system(permission_grants: Subquery) -> ColumnElement[bool]:
    """Say which permission grants are granted by the system.

    Args:
        permission_grants: The grants to test, joined to their role.

    Returns:
        A condition true for the default user role at the account's own scope and the plugin user role at global.
    """
    is_own_user_role = and_(
        col(Role.name) == SPARKTH_USER_ROLE,
        permission_grants.c.scope == USER.name,
        permission_grants.c.scope_object_id == cast(permission_grants.c.assignee_id, String),
    )
    is_plugin_user_role = and_(col(Role.name) == PLUGIN_USER_ROLE, permission_grants.c.scope == GLOBAL.name)
    return or_(is_own_user_role, is_plugin_user_role)


def _select_active_member_grants() -> Select[Any]:
    """Select the active role assignments of groups, once for each active member who is not deleted.

    Returns:
        A select with one row per member and assignment: the users' grant columns with the member as the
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


def _select_filtered_role_grants(role_ids: set[int] | None, scope: str | None, search: str | None) -> Select[Any]:
    """Select the active role grants of users that match the filters, each with its role's name and its source.

    Args:
        role_ids: The roles whose grants to keep, or ``None`` for every role.
        scope: The scope whose grants to keep, or ``None`` for every scope.
        search: Text the user's name must contain, whatever its case, or ``None`` for every user.

    Returns:
        A select with one row per grant: those given to users, and those of groups for each of their members.
    """
    user_grants = _select_active_user_grants().add_columns(
        col(User.username).label("assignee_username"),
        cast(null(), Integer).label("group_id"),
        cast(null(), String).label("group_name"),
    )
    grants = union_all(user_grants, _select_active_member_grants()).subquery()
    source = case(
        (grants.c.group_id.is_not(None), GrantSource.GRANTED_BY_GROUP.value),
        (_is_granted_by_system(grants), GrantSource.GRANTED_BY_SYSTEM.value),
        else_=GrantSource.GRANTED_BY_USER.value,
    )
    matching: Select[Any] = Select(grants, col(Role.name).label("role_name"), source.label("source")).join(
        Role, col(Role.id) == grants.c.role_id
    )
    if role_ids is not None:
        matching = matching.where(grants.c.role_id.in_(role_ids))
    if scope is not None:
        matching = matching.where(grants.c.scope == scope)
    if search is not None:
        matching = matching.where(grants.c.assignee_name.icontains(search, autoescape=True))
    return matching


def _paginate_role_grants(user_role_grants: Select[Any], limit: int, offset: int) -> Select[Any]:
    """Select every grant of one page of users, in order, with the total number of users.

    Args:
        user_role_grants: The grants to page, each with its source.
        limit: The most users to keep.
        offset: How many users to skip.

    Returns:
        A select of the grants of the users on the page, with ``total`` on every row. Users are ordered by
        their newest grant, newest first, and users who only have system-granted roles come last. Each user's
        grants are ordered: user-granted, then through a group, then system-granted.
    """
    rows = user_role_grants.subquery()
    # ``rows.c`` gives the columns of the grants. For each assignee, work out: whether every grant is
    # system-granted, the date of their newest other grant, and the position of each grant.
    is_granted_by_system = rows.c.source == GrantSource.GRANTED_BY_SYSTEM.value
    source_order = case(
        (rows.c.source == GrantSource.GRANTED_BY_USER.value, 0),
        (rows.c.source == GrantSource.GRANTED_BY_GROUP.value, 1),
        else_=2,
    )
    assignee = rows.c.assignee_id
    rows_with_assignee_details = Select(
        rows,
        func.min(case((is_granted_by_system, 1), else_=0)).over(partition_by=assignee).label("only_system"),
        func.max(case((is_granted_by_system, None), else_=rows.c.assigned_at))
        .over(partition_by=assignee)
        .label("newest_assigned_at"),
        func.row_number()
        .over(partition_by=assignee, order_by=(source_order, rows.c.assigned_at.desc(), rows.c.id.desc()))
        .label("position"),
    ).subquery()
    # Assignees with only system-granted grants last; the others by their newest grant, newest first.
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


def _get_user_or_group_role_grant(row: Row[Any]) -> UserRoleGrant | GroupRoleGrant:
    """Build the user or group role grant that one row describes.

    Args:
        row: One grant, with its group when the user holds the role through one.

    Returns:
        A group role grant when the row names a group, else a user role grant.
    """
    grant: dict[str, Any] = {
        "id": row.id,
        "assignee_id": row.assignee_id,
        "assignee_name": row.assignee_name,
        "assignee_username": row.assignee_username,
        "role_id": row.role_id,
        "role_name": row.role_name,
        "scope": row.scope,
        "scope_object_id": row.scope_object_id,
        "source": GrantSource(row.source),
        "assigned_at": row.assigned_at,
    }
    if row.group_id is None:
        return UserRoleGrant(**grant)
    return GroupRoleGrant(**grant, group_id=row.group_id, group_name=row.group_name)


async def get_role_grants_by_user(
    role_ids: set[int] | None,
    session: AsyncSession,
    *,
    scope: str | None = None,
    search: str | None = None,
    limit: int,
    offset: int,
) -> RoleGrantsByUserPage:
    """Read one page of users with all their active role grants, in one query.

    Args:
        role_ids: The roles whose grants to list, or ``None`` for every role.
        session: The database session to read with.
        scope: The scope whose grants to keep, or ``None`` for every scope.
        search: Text the user's name must contain, whatever its case, or ``None`` for every user.
        limit: The most users to return.
        offset: How many users to skip.

    Returns:
        The grants of the users on the page, and the total number of users.

        Users are ordered by their newest grant, newest first. Users who only have system-granted roles
        come last. Each user's grants are ordered: user-granted, then through a group, then system-granted.
    """
    page = _paginate_role_grants(_select_filtered_role_grants(role_ids, scope, search), limit, offset)
    result = (await session.exec(page)).all()
    return RoleGrantsByUserPage(
        grants=[_get_user_or_group_role_grant(row) for row in result],
        total=result[0].total if result else 0,
    )
