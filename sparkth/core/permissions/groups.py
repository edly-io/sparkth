"""Group CRUD, membership, and group-role-grant management (issue #519).

Module-level async functions mirroring the role engine. The CRUD functions commit
(like ``roles.py``); the membership and assignment functions only flush (like
``assign_role_to_user`` / ``revoke_role``), so their callers own the transaction boundary.
Every change is recorded as a ``group.*`` audit event in that same transaction
(``delete_group`` also records ``role.unassigned`` for the user grants scoped to the group);
an idempotent call that changes nothing records nothing.
Authored with LLM (Claude) assistance.
"""

from sqlalchemy import delete, insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions import get_permission
from sparkth.core.permissions.exceptions import (
    GroupAlreadyExists,
    GroupNotFound,
    PermissionNotGrantableAtScope,
    RoleAssignmentNotFound,
    RoleNotFound,
)
from sparkth.core.permissions.grants import (
    create_grant_audit_snapshot,
    delete_grants_at_object,
    record_active_group_grants_removed,
)
from sparkth.core.permissions.models import Group, GroupMembership, GroupRoleAssignment, Role
from sparkth.core.permissions.roles import get_role_or_raise, get_role_permissions
from sparkth.core.permissions.scopes import GROUP, PermissionScope
from sparkth.core.permissions.types import GroupMembershipWithUser, GroupRoleAssignmentWithGroup
from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    GroupCreatedAuditEvent,
    GroupDeletedAuditEvent,
    GroupMemberAddedAuditEvent,
    GroupMemberRemovedAuditEvent,
    GroupRoleAssignedAuditEvent,
    GroupRoleRevokedAuditEvent,
    GroupUpdatedAuditEvent,
)


def _target(group_id: int | None) -> AuditTarget:
    return AuditTarget(type="group", id=str(group_id))


def _create_audit_snapshot(group: Group) -> dict[str, str | None]:
    return {"name": group.name, "description": group.description}


def _create_member_audit_snapshot(user_id: int) -> dict[str, int]:
    return {"user_id": user_id}


async def create_group(name: str, description: str | None, session: AsyncSession) -> Group:
    """Create and return a group, recording ``group.created``.

    Raises GroupAlreadyExists if the name is already taken. Race-safe: when a concurrent
    create takes the name between the pre-check and the insert, the unique-index
    IntegrityError is translated into GroupAlreadyExists (the name index is the only
    constraint on user_group that can fire here). The membership and assignment functions
    below use a savepoint for the same job because they only flush; the CRUD functions own
    the transaction, so rolling it back is enough.
    """
    if (await session.exec(select(Group).where(Group.name == name))).first() is not None:
        raise GroupAlreadyExists(name)
    group = Group(name=name, description=description)
    session.add(group)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise GroupAlreadyExists(name)
    await record_event(
        session,
        GroupCreatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(group.id),
            change=AuditChange(new=_create_audit_snapshot(group)),
        ),
    )
    await session.commit()
    await session.refresh(group)
    return group


async def list_groups(group_ids: set[int] | None, session: AsyncSession) -> list[Group]:
    """Return the groups named by ``group_ids`` (every group when ``None``), oldest first."""
    statement = select(Group).order_by(col(Group.id))
    if group_ids is not None:
        statement = statement.where(col(Group.id).in_(group_ids))
    return list((await session.exec(statement)).all())


async def get_group(group_id: int, session: AsyncSession, *, for_update: bool = False) -> Group:
    """Return the group with group_id, or raise GroupNotFound.

    ``for_update`` locks the row until the transaction ends (a no-op on SQLite).
    """
    group = await session.get(Group, group_id, with_for_update=for_update)
    if group is None:
        raise GroupNotFound(str(group_id))
    return group


async def get_group_by_name(name: str, session: AsyncSession) -> Group:
    """Return the group named ``name``, or raise GroupNotFound. The CLI resolves names with this."""
    group = (await session.exec(select(Group).where(Group.name == name))).first()
    if group is None:
        raise GroupNotFound(name)
    return group


async def update_group(group_id: int, name: str | None, description: str | None, session: AsyncSession) -> Group:
    """Update a group's name and/or description, record ``group.updated``, and return it.

    A None argument leaves that field unchanged; an update that changes nothing records
    nothing. Raises GroupNotFound if the group is missing, or GroupAlreadyExists if name
    collides with another group (race-safe, like create_group).
    """
    group = await get_group(group_id, session)
    before = _create_audit_snapshot(group)
    if name is not None and name != group.name:
        if (await session.exec(select(Group).where(Group.name == name))).first() is not None:
            raise GroupAlreadyExists(name)
        group.name = name
    if description is not None:
        group.description = description
    if _create_audit_snapshot(group) == before:
        return group
    group.update_timestamp()
    session.add(group)
    try:
        await session.flush()
    except IntegrityError:
        # A concurrent create/rename took the name between the pre-check and the flush;
        # only the name unique index can fire here (translated like create_group).
        await session.rollback()
        if name is None:
            raise
        raise GroupAlreadyExists(name)
    await record_event(
        session,
        GroupUpdatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(group.id),
            change=AuditChange(old=before, new=_create_audit_snapshot(group)),
        ),
    )
    await session.commit()
    await session.refresh(group)
    return group


async def _record_active_memberships_removed(group_id: int, session: AsyncSession) -> None:
    """Record ``group.member_removed`` for each active membership of the group."""
    user_ids = await session.exec(
        select(GroupMembership.user_id)
        .where(GroupMembership.group_id == group_id, GroupMembership.is_deleted == False)
        .order_by(col(GroupMembership.id))
    )
    for user_id in user_ids.all():
        await record_event(
            session,
            GroupMemberRemovedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(group_id),
                change=AuditChange(old=_create_member_audit_snapshot(user_id)),
            ),
        )


async def _delete_group_dependents(group_id: int, session: AsyncSession) -> None:
    """Delete the group's memberships and role assignments, recording the active ones.

    The group_id foreign keys have no ON DELETE CASCADE, so dependents go before the group itself.
    """
    await _record_active_memberships_removed(group_id, session)
    await record_active_group_grants_removed(col(GroupRoleAssignment.group_id) == group_id, session)
    for model in (GroupMembership, GroupRoleAssignment):
        await session.exec(delete(model).where(col(model.group_id) == group_id))
    await session.flush()


async def delete_group(group_id: int, session: AsyncSession) -> None:
    """Delete a group together with everything that references it, recording ``group.deleted``.

    Raises GroupNotFound if the group is missing. In one transaction it removes the group's memberships
    and role assignments (active and revoked) and every grant scoped to the group (``group:<id>``).
    Before ``group.deleted``, each active removed row records its event: ``group.member_removed`` for a
    membership, ``group.role_revoked`` for a group assignment, ``role.unassigned`` for a user grant.
    The group row is locked for the delete so concurrent changes to it wait for it.
    """
    group = await get_group(group_id, session, for_update=True)
    await delete_grants_at_object(GROUP, str(group_id), session)
    await _delete_group_dependents(group_id, session)
    await session.delete(group)
    await record_event(
        session,
        GroupDeletedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(group_id),
            change=AuditChange(old=_create_audit_snapshot(group)),
        ),
    )
    await session.commit()


async def _find_active_membership(user_id: int, group_id: int, session: AsyncSession) -> GroupMembership | None:
    """Return the user's active membership row in the group, or None."""
    statement = (
        select(GroupMembership)
        .where(
            GroupMembership.user_id == user_id,
            GroupMembership.group_id == group_id,
            GroupMembership.is_deleted == False,
        )
        .limit(1)
    )
    return (await session.exec(statement)).first()


async def add_group_member(user_id: int, group_id: int, session: AsyncSession) -> GroupMembership:
    """Return the user's active membership in the group, creating it if absent.

    Idempotent and race-safe under the same savepoint pattern as assign_role_to_user. Raises
    GroupNotFound. Rows are recorded with source="manual"; rule-derived rows will be owned
    by dynamic-membership recompute and are never created here. Creating the membership
    records ``group.member_added``; returning an existing one records nothing.
    """
    await get_group(group_id, session)
    existing = await _find_active_membership(user_id, group_id, session)
    if existing is not None:
        return existing
    try:
        # Insert inside a savepoint so a unique-index violation rolls back cleanly without
        # poisoning the surrounding transaction.
        async with session.begin_nested():
            membership = GroupMembership(user_id=user_id, group_id=group_id)
            session.add(membership)
            await session.flush()
    except IntegrityError:
        # A concurrent add inserted the same (user, group) after our check; return that
        # winner to stay idempotent, re-raise if it's somehow still not visible.
        winner = await _find_active_membership(user_id, group_id, session)
        if winner is None:
            raise
        return winner
    await record_event(
        session,
        GroupMemberAddedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(group_id),
            change=AuditChange(new=_create_member_audit_snapshot(user_id)),
        ),
    )
    return membership


async def remove_group_member(user_id: int, group_id: int, session: AsyncSession) -> None:
    """Soft-delete the user's active memberships in the group (a no-op when there are none).

    Removing an active membership records ``group.member_removed``; a no-op records nothing.
    """
    statement = select(GroupMembership).where(
        GroupMembership.user_id == user_id,
        GroupMembership.group_id == group_id,
        GroupMembership.is_deleted == False,
    )
    memberships = (await session.exec(statement)).all()
    for membership in memberships:
        membership.soft_delete()
    await session.flush()
    if memberships:
        await record_event(
            session,
            GroupMemberRemovedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(group_id),
                change=AuditChange(old=_create_member_audit_snapshot(user_id)),
            ),
        )


async def get_group_members(
    group_id: int, session: AsyncSession, *, limit: int, offset: int
) -> list[GroupMembershipWithUser]:
    """Return a page of the group's active memberships, each with its user, oldest first. Raises GroupNotFound.

    A membership whose user account is soft-deleted or no longer exists is left out, and paging
    counts only the rows that remain.
    """
    await get_group(group_id, session)
    result = await session.exec(
        select(GroupMembership, User)
        .join(User, col(User.id) == col(GroupMembership.user_id))
        .where(
            GroupMembership.group_id == group_id,
            GroupMembership.is_deleted == False,
            User.is_deleted == False,
        )
        .order_by(col(GroupMembership.created_at), col(GroupMembership.id))
        .limit(limit)
        .offset(offset)
    )
    return [GroupMembershipWithUser(membership, user) for membership, user in result.all()]


async def _get_group_assignment_or_none(
    group_id: int,
    role_id: int,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> GroupRoleAssignment | None:
    """Return the group's active assignment of role_id at the exact scope, or None."""
    statement = (
        select(GroupRoleAssignment)
        .where(
            GroupRoleAssignment.group_id == group_id,
            GroupRoleAssignment.role_id == role_id,
            GroupRoleAssignment.scope == permission_scope.name,
            GroupRoleAssignment.scope_object_id == scope_object_id,
            GroupRoleAssignment.is_deleted == False,
        )
        .limit(1)
    )
    return (await session.exec(statement)).first()


async def _get_group_assignments(
    group_ids: list[int],
    role_id: int,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[GroupRoleAssignment]:
    """Get the active assignments of a role at a scope that any of several groups hold.

    Args:
        group_ids: The groups to look among.
        role_id: The role that is assigned.
        permission_scope: The scope kind it is assigned at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to read through.

    Returns:
        One assignment for each of the groups that holds the role there. The others are left out.
    """
    statement = select(GroupRoleAssignment).where(
        col(GroupRoleAssignment.group_id).in_(group_ids),
        GroupRoleAssignment.role_id == role_id,
        GroupRoleAssignment.scope == permission_scope.name,
        GroupRoleAssignment.scope_object_id == scope_object_id,
        GroupRoleAssignment.is_deleted == False,
    )
    return list((await session.exec(statement)).all())


async def assign_role_to_groups(
    group_ids: list[int],
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[GroupRoleAssignment]:
    """Give several groups a role at one scope.

    The groups, the role and the scope are checked once, before any assignment is stored. A group that
    already holds the role there keeps the existing assignment. Each new assignment records
    ``group.role_assigned``.

    Args:
        group_ids: The groups that get the role.
        role_name: The name of the role to give.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        One assignment per group, in the order of ``group_ids``.

    Raises:
        GroupNotFound: One of the groups does not exist.
        RoleNotFound: No role has that name.
        InvalidScopeObjectId: The scope cannot name the object id it is given.
        PermissionNotFound: A permission of the role is no longer registered.
        PermissionNotGrantableAtScope: A permission of the role cannot be granted at the scope.
    """
    permission_scope.validate_object_id(scope_object_id)
    for group_id in group_ids:
        await get_group(group_id, session)
    role = await get_role_or_raise(session, name=role_name)
    if role.id is None:
        raise RoleNotFound(role_name)
    permissions = await get_role_permissions(role.id, session)
    for permission_name in permissions:
        if not get_permission(permission_name).is_grantable_at(permission_scope):
            raise PermissionNotGrantableAtScope(permission_name, permission_scope.name)
    assignments = {
        assignment.group_id: assignment
        for assignment in await _get_group_assignments(group_ids, role.id, permission_scope, scope_object_id, session)
    }
    # A group listed twice gets the role once.
    new_group_ids = [group_id for group_id in dict.fromkeys(group_ids) if group_id not in assignments]
    for assignment in await _create_bulk_group_role_assignments(
        new_group_ids, role.id, role_name, permission_scope, scope_object_id, session
    ):
        assignments[assignment.group_id] = assignment
    return [assignments[group_id] for group_id in group_ids]


async def assign_role_to_group(
    group_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> GroupRoleAssignment:
    """Give a group a role at a scope.

    A group that already holds the role there keeps the existing assignment. A new assignment records
    ``group.role_assigned``.

    Args:
        group_id: The group that gets the role.
        role_name: The name of the role to give.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        The assignment that links the group to the role at the scope.

    Raises:
        GroupNotFound: The group does not exist.
        RoleNotFound: No role has that name.
        InvalidScopeObjectId: The scope cannot name the object id it is given.
        PermissionNotFound: A permission of the role is no longer registered.
        PermissionNotGrantableAtScope: A permission of the role cannot be granted at the scope.
    """
    permission_scope.validate_object_id(scope_object_id)
    await get_group(group_id, session)
    role = await get_role_or_raise(session, name=role_name)
    if role.id is None:
        raise RoleNotFound(role_name)
    permissions = await get_role_permissions(role.id, session)
    for permission_name in permissions:
        if not get_permission(permission_name).is_grantable_at(permission_scope):
            raise PermissionNotGrantableAtScope(permission_name, permission_scope.name)
    return await _get_or_create_group_role_assignment(
        group_id, role.id, role_name, permission_scope, scope_object_id, session
    )


async def _get_or_create_group_role_assignment(
    group_id: int,
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> GroupRoleAssignment:
    """Get the group's active assignment of a role at a scope, creating it when there is none.

    Args:
        group_id: The group that gets the role.
        role_id: The role to give.
        role_name: The role's name, for the audit record.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        The existing assignment, or the one just created.
    """
    assignment = await _get_group_assignment_or_none(group_id, role_id, permission_scope, scope_object_id, session)
    if assignment is None:
        assignment = await _create_group_role_assignment(
            group_id, role_id, role_name, permission_scope, scope_object_id, session
        )
    return assignment


async def _create_group_role_assignment(
    group_id: int,
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> GroupRoleAssignment:
    """Create the group's assignment of a role at a scope and record it in the audit trail.

    If another request creates the same assignment first, that assignment is returned and nothing is recorded.

    Args:
        group_id: The group that gets the role.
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
            assignment = GroupRoleAssignment(
                group_id=group_id, role_id=role_id, scope=permission_scope.name, scope_object_id=scope_object_id
            )
            session.add(assignment)
            await session.flush()
    except IntegrityError:
        # A concurrent assign inserted the same (group, role, scope) after our check; return
        # that winner to stay idempotent, re-raise if it's somehow still not visible.
        winner = await _get_group_assignment_or_none(group_id, role_id, permission_scope, scope_object_id, session)
        if winner is None:
            raise
        return winner
    await record_event(
        session,
        GroupRoleAssignedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(group_id),
            change=AuditChange(new=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
        ),
    )
    return assignment


async def _create_bulk_group_role_assignments(
    group_ids: list[int],
    role_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> list[GroupRoleAssignment]:
    """Create several groups' assignments of a role at a scope in one insert, and record each in the audit trail.

    Args:
        group_ids: The groups that get the role. None of them holds it at the scope yet.
        role_id: The role to give.
        role_name: The role's name, for the audit record.
        permission_scope: The scope kind to give it at.
        scope_object_id: The object the scope names, or None for a scope that names none.
        session: The database session to write through.

    Returns:
        One assignment per group, in the order of ``group_ids``.

    Raises:
        IntegrityError: An assignment could not be stored, such as one a group already holds.
    """
    if not group_ids:
        return []
    rows = [
        {"group_id": group_id, "role_id": role_id, "scope": permission_scope.name, "scope_object_id": scope_object_id}
        for group_id in group_ids
    ]
    # Insert inside a savepoint so a unique-index violation rolls back cleanly without
    # poisoning the surrounding transaction.
    async with session.begin_nested():
        result = await session.exec(insert(GroupRoleAssignment).values(rows).returning(GroupRoleAssignment))
        created = {assignment.group_id: assignment for assignment in result.scalars().all()}
    # The database returns the new rows in no fixed order.
    assignments = [created[group_id] for group_id in group_ids]
    for assignment in assignments:
        await record_event(
            session,
            GroupRoleAssignedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(assignment.group_id),
                change=AuditChange(new=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
            ),
        )
    return assignments


async def revoke_role_from_group(
    group_id: int,
    role_name: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None,
    session: AsyncSession,
) -> None:
    """Soft-delete all active assignments of role_name to the group at the exact scope.

    Revoking an active assignment records ``group.role_revoked``; a no-op records nothing.
    """
    statement = (
        select(GroupRoleAssignment)
        .join(Role, col(Role.id) == col(GroupRoleAssignment.role_id))
        .where(
            GroupRoleAssignment.group_id == group_id,
            Role.name == role_name,
            GroupRoleAssignment.scope == permission_scope.name,
            GroupRoleAssignment.scope_object_id == scope_object_id,
            GroupRoleAssignment.is_deleted == False,
        )
    )
    assignments = (await session.exec(statement)).all()
    for assignment in assignments:
        # Already tracked by the session (they came from this query), so mutating them marks
        # them dirty, no session.add needed.
        assignment.soft_delete()
    await session.flush()
    if assignments:
        await record_event(
            session,
            GroupRoleRevokedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(group_id),
                change=AuditChange(old=create_grant_audit_snapshot(role_name, permission_scope.name, scope_object_id)),
            ),
        )


async def get_group_roles(
    group_id: int, session: AsyncSession, *, limit: int, offset: int
) -> list[GroupRoleAssignment]:
    """Return a page of the group's active role assignments, oldest first. Raises GroupNotFound."""
    await get_group(group_id, session)
    result = await session.exec(
        select(GroupRoleAssignment)
        .where(
            GroupRoleAssignment.group_id == group_id,
            GroupRoleAssignment.is_deleted == False,
        )
        .order_by(col(GroupRoleAssignment.id))
        .limit(limit)
        .offset(offset)
    )
    return list(result.all())


async def get_group_assignments_of_role(
    role_id: int, session: AsyncSession, *, limit: int, offset: int
) -> list[GroupRoleAssignmentWithGroup]:
    """Return a page of the role's active group assignments, each with its group, ordered by assignment id.

    Raises when the role does not exist.
    """
    await get_role_or_raise(session, role_id=role_id)
    result = await session.exec(
        select(GroupRoleAssignment, Group)
        .join(Group, col(Group.id) == col(GroupRoleAssignment.group_id))
        .where(GroupRoleAssignment.role_id == role_id, GroupRoleAssignment.is_deleted == False)
        .order_by(col(GroupRoleAssignment.id))
        .limit(limit)
        .offset(offset)
    )
    return [GroupRoleAssignmentWithGroup(assignment, group) for assignment, group in result.all()]


async def get_group_role_assignment(assignment_id: int, role_id: int, session: AsyncSession) -> GroupRoleAssignment:
    """Return the active group assignment with this id and role, or raise RoleAssignmentNotFound."""
    statement = select(GroupRoleAssignment).where(
        GroupRoleAssignment.id == assignment_id,
        GroupRoleAssignment.role_id == role_id,
        GroupRoleAssignment.is_deleted == False,
    )
    assignment = (await session.exec(statement)).first()
    if assignment is None:
        raise RoleAssignmentNotFound(assignment_id)
    return assignment
