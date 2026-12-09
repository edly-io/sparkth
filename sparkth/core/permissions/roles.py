"""Role CRUD and role-permission grant management backing the role-management API.

Module-level async functions, consistent with the engine in this package. The
role-management API (``sparkth/api/v1/permissions``) imports them from here directly.
Every change is recorded as a ``role.*`` audit event in the same transaction as the
change itself (``delete_role`` also records ``group.role_revoked`` for the group assignments it
removes); an idempotent call that changes nothing records nothing. A role shipped with Sparkth
cannot be changed or deleted; assigning and revoking it is unaffected. Each role's assignees are
counted for the role-management API: the people who hold it directly and the groups that hold it.
"""

from collections.abc import Sequence

from sqlalchemy import delete, func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions import PERMISSIONS, Permission, get_permission
from sparkth.core.permissions.enums import PermissionRisk
from sparkth.core.permissions.exceptions import (
    PermissionNotGrantableAtScope,
    RoleAlreadyExists,
    RoleIsBuiltin,
    RoleNotFound,
)
from sparkth.core.permissions.grants import (
    delete_grants_at_object,
    get_role_assigned_scope_names,
    record_active_group_grants_removed,
    record_active_user_grants_removed,
)
from sparkth.core.permissions.models import GroupRoleAssignment, Role, RoleAssignment, RolePermission
from sparkth.core.permissions.scopes import PERMISSION_SCOPES, ROLE
from sparkth.core.permissions.types import RoleAssigneeCounts
from sparkth.lib.audit import record_event
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    RoleCreatedAuditEvent,
    RoleDeletedAuditEvent,
    RolePermissionGrantedAuditEvent,
    RolePermissionRevokedAuditEvent,
    RoleUpdatedAuditEvent,
)


def _target(role_id: int | None) -> AuditTarget:
    return AuditTarget(type="role", id=str(role_id))


def _create_audit_snapshot(role: Role) -> dict[str, str | None]:
    return {"name": role.name, "description": role.description}


async def create_role(
    name: str, description: str | None, session: AsyncSession, *, permissions: Sequence[str] = ()
) -> Role:
    """Create and return a role granting ``permissions``, in one transaction.

    Records ``role.created``, then ``role.permission_granted`` for each permission. Raises
    RoleAlreadyExists if the name is already taken, or PermissionNotFound if a permission is not
    registered; either is checked before anything is written.
    """
    if (await session.exec(select(Role).where(Role.name == name))).first() is not None:
        raise RoleAlreadyExists(name)
    permissions_to_grant = sorted(set(permissions))
    for permission in permissions_to_grant:
        get_permission(permission)
    role = Role(name=name, description=description)
    session.add(role)
    await session.flush()
    await record_event(
        session,
        RoleCreatedAuditEvent(
            outcome=AuditOutcome.SUCCESS, target=_target(role.id), change=AuditChange(new=_create_audit_snapshot(role))
        ),
    )
    if role.id is None:
        raise RuntimeError(f"Role has no id after flush: {role!r}")
    await _grant_permissions(role.id, permissions_to_grant, session)
    await session.commit()
    await session.refresh(role)
    return role


async def list_roles(role_ids: set[int] | None, session: AsyncSession) -> list[Role]:
    """Return the roles named by ``role_ids`` (every role when ``None``), oldest first."""
    statement = select(Role).order_by(col(Role.id))
    if role_ids is not None:
        statement = statement.where(col(Role.id).in_(role_ids))
    return list((await session.exec(statement)).all())


async def get_role_by_id(id: int, session: AsyncSession, *, for_update: bool = False) -> Role | None:
    """Get a role by its id.

    Args:
        id: The id of the role.
        session: The database session to read through.
        for_update: Whether to lock the row until the transaction ends. SQLite ignores the lock.

    Returns:
        The role, or None when no role has that id.
    """
    return await session.get(Role, id, with_for_update=for_update)


async def get_role_by_name(name: str, session: AsyncSession, *, for_update: bool = False) -> Role | None:
    """Get a role by its name.

    Args:
        name: The role's name, matched exactly.
        session: The database session to read through.
        for_update: Whether to lock the row until the transaction ends. SQLite ignores the lock.

    Returns:
        The role, or None when no role has that name.
    """
    statement = select(Role).where(Role.name == name)
    if for_update:
        statement = statement.with_for_update()
    return (await session.exec(statement)).one_or_none()


async def get_role_or_raise(
    id: int | None = None, name: str | None = None, *, session: AsyncSession, for_update: bool = False
) -> Role:
    """Get a role by its id or by its name.

    Args:
        id: The id of the role. It is used when both it and the name are given.
        name: The role's name, matched exactly.
        session: The database session to read through.
        for_update: Whether to lock the row until the transaction ends. SQLite ignores the lock.

    Returns:
        The role.

    Raises:
        ValueError: Neither an id nor a name is given.
        RoleNotFound: No role has that id or name.
    """
    if id is not None:
        role = await get_role_by_id(id, session, for_update=for_update)
    elif name is not None:
        role = await get_role_by_name(name, session, for_update=for_update)
    else:
        raise ValueError("No id or name provided for the role")
    if role is None:
        raise RoleNotFound(str(id) if id is not None else str(name))
    return role


async def _get_changeable_role(role_id: int, session: AsyncSession, *, for_update: bool = False) -> Role:
    """Return the role, raising RoleNotFound if it is missing or RoleIsBuiltin if it ships with Sparkth.

    ``for_update`` locks the row until the transaction ends (a no-op on SQLite).
    """
    role = await get_role_or_raise(role_id, session=session, for_update=for_update)
    if role.is_builtin:
        raise RoleIsBuiltin(role.name)
    return role


async def update_role(role_id: int, name: str | None, description: str | None, session: AsyncSession) -> Role:
    """Update a role's name and/or description, record ``role.updated``, and return it.

    A None argument leaves that field unchanged; an update that changes nothing records
    nothing. Raises RoleNotFound if the role is missing, RoleIsBuiltin if it ships with
    Sparkth, or RoleAlreadyExists if name collides with another role.
    """
    role = await _get_changeable_role(role_id, session)
    before = _create_audit_snapshot(role)
    if name is not None and name != role.name:
        if (await session.exec(select(Role).where(Role.name == name))).first() is not None:
            raise RoleAlreadyExists(name)
        role.name = name
    if description is not None:
        role.description = description
    if _create_audit_snapshot(role) == before:
        return role
    role.update_timestamp()
    session.add(role)
    await record_event(
        session,
        RoleUpdatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            target=_target(role.id),
            change=AuditChange(old=before, new=_create_audit_snapshot(role)),
        ),
    )
    await session.commit()
    await session.refresh(role)
    return role


async def _delete_role_dependents(role_id: int, session: AsyncSession) -> None:
    """Delete the role's permission grants and every assignment of it, recording the active ones.

    The role_id foreign keys have no ON DELETE CASCADE, so dependents go before the role itself.
    """
    await record_active_user_grants_removed(col(RoleAssignment.role_id) == role_id, session)
    await record_active_group_grants_removed(col(GroupRoleAssignment.role_id) == role_id, session)
    for model in (RolePermission, RoleAssignment, GroupRoleAssignment):
        await session.exec(delete(model).where(col(model.role_id) == role_id))
    await session.flush()


async def delete_role(role_id: int, session: AsyncSession) -> None:
    """Delete a role together with everything that references it, recording ``role.deleted``.

    Raises RoleNotFound if the role is missing or RoleIsBuiltin if it ships with Sparkth.
    Removes the role's permission grants, every user and group assignment of it (active and
    revoked), and every grant scoped to the role itself (``role:<id>``), in one transaction.
    Each active user assignment records ``role.unassigned`` and each active group assignment
    ``group.role_revoked`` before ``role.deleted``. The role row is locked for the delete so
    concurrent assignments wait for it.
    """
    role = await _get_changeable_role(role_id, session, for_update=True)
    await delete_grants_at_object(ROLE, str(role_id), session)
    await _delete_role_dependents(role_id, session)
    await session.delete(role)
    await record_event(
        session,
        RoleDeletedAuditEvent(
            outcome=AuditOutcome.SUCCESS, target=_target(role_id), change=AuditChange(old=_create_audit_snapshot(role))
        ),
    )
    await session.commit()


async def _grant_permissions(role_id: int, permissions: list[str], session: AsyncSession) -> None:
    """Grant each of ``permissions`` to the role, recording ``role.permission_granted`` for each.

    Writes in the caller's transaction. The caller checks the permissions are registered and not
    already granted.
    """
    session.add_all(RolePermission(role_id=role_id, permission=permission) for permission in permissions)
    for permission in permissions:
        await record_event(
            session,
            RolePermissionGrantedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(role_id),
                change=AuditChange(new={"permission": permission}),
            ),
        )


async def _revoke_permissions(role_id: int, permissions: list[str], session: AsyncSession) -> None:
    """Revoke each of ``permissions`` from the role, recording ``role.permission_revoked`` for each.

    Writes in the caller's transaction. The caller passes only permissions the role grants.
    """
    if not permissions:
        return
    await session.exec(
        delete(RolePermission).where(
            col(RolePermission.role_id) == role_id, col(RolePermission.permission).in_(permissions)
        )
    )
    for permission in permissions:
        await record_event(
            session,
            RolePermissionRevokedAuditEvent(
                outcome=AuditOutcome.SUCCESS,
                target=_target(role_id),
                change=AuditChange(old={"permission": permission}),
            ),
        )


async def get_role_assignee_counts(role_ids: list[int], session: AsyncSession) -> dict[int, RoleAssigneeCounts]:
    """Return how many people and groups hold each role, every requested role_id present.

    Counts active assignments only, each person or group once however many scopes they hold the role
    at. People who hold a role only through a group count towards its groups, not its people. Runs one
    query for the people and one for the groups, however many roles are asked about.
    """
    if not role_ids:
        return {}
    user_counts = await session.exec(
        select(RoleAssignment.role_id, func.count(func.distinct(RoleAssignment.user_id)))
        .where(col(RoleAssignment.role_id).in_(role_ids), col(RoleAssignment.is_deleted) == False)
        .group_by(col(RoleAssignment.role_id))
    )
    users_by_role = dict(user_counts.all())
    group_counts = await session.exec(
        select(GroupRoleAssignment.role_id, func.count(func.distinct(GroupRoleAssignment.group_id)))
        .where(col(GroupRoleAssignment.role_id).in_(role_ids), col(GroupRoleAssignment.is_deleted) == False)
        .group_by(col(GroupRoleAssignment.role_id))
    )
    groups_by_role = dict(group_counts.all())
    return {
        role_id: RoleAssigneeCounts(users_by_role.get(role_id, 0), groups_by_role.get(role_id, 0))
        for role_id in role_ids
    }


async def _validate_permissions_at_assigned_scopes(
    role_id: int, permissions: list[Permission], session: AsyncSession
) -> None:
    """Check that permissions can be granted at every scope a role is assigned at.

    A scope that is no longer registered is skipped.

    Args:
        role_id: The role the permissions are being added to.
        permissions: The permissions being added.
        session: The database session to read through.

    Raises:
        PermissionNotGrantableAtScope: A permission cannot be granted at one of those scopes.
    """
    if not permissions:
        return
    scope_names = await get_role_assigned_scope_names(role_id, session)
    assigned_scopes = {scope for name in scope_names if (scope := PERMISSION_SCOPES.get(name)) is not None}
    for permission in permissions:
        refused_scopes = assigned_scopes - permission.grantable_scopes
        if refused_scopes:
            raise PermissionNotGrantableAtScope(permission.name, min(scope.name for scope in refused_scopes))


async def set_role_permissions(role_id: int, permissions: list[str], session: AsyncSession) -> Role:
    """Make a role grant exactly the listed permissions, in one transaction.

    Grants what the role lacks and revokes what is not listed. Each change records
    ``role.permission_granted`` or ``role.permission_revoked``. A call that changes nothing records nothing.

    Every permission being added is checked before anything changes. A permission the role already holds
    may stay listed even if it is no longer registered. The role row is locked, so concurrent saves apply
    one after the other.

    Args:
        role_id: The role to change.
        permissions: The names of the permissions the role should grant.
        session: The database session to write through.

    Returns:
        The role.

    Raises:
        RoleNotFound: The role does not exist.
        RoleIsBuiltin: The role ships with Sparkth.
        PermissionNotFound: An added permission is not registered.
        PermissionNotGrantableAtScope: An added permission cannot be granted at a scope the role is assigned at.
    """
    role = await _get_changeable_role(role_id, session, for_update=True)
    requested_permissions = set(permissions)
    current_permissions = set(await get_role_permission_names(role_id, session))
    permissions_to_grant = sorted(requested_permissions - current_permissions)
    permissions_to_revoke = sorted(current_permissions - requested_permissions)
    if not permissions_to_grant and not permissions_to_revoke:
        return role
    await _validate_permissions_at_assigned_scopes(
        role_id, [get_permission(permission) for permission in permissions_to_grant], session
    )
    await _grant_permissions(role_id, permissions_to_grant, session)
    await _revoke_permissions(role_id, permissions_to_revoke, session)
    await session.commit()
    return role


async def get_role_permission_names(role_id: int, session: AsyncSession) -> list[str]:
    """Get the names of the permissions a role holds.

    Args:
        role_id: The role whose permissions to list.
        session: The database session to read through.

    Returns:
        The permission names. A name that is no longer registered is included.
    """
    result = await session.exec(select(RolePermission.permission).where(RolePermission.role_id == role_id))
    return list(result.all())


async def get_role_permissions(role_id: int, session: AsyncSession) -> list[Permission]:
    """Get the permissions a role holds.

    Args:
        role_id: The role whose permissions to list.
        session: The database session to read through.

    Returns:
        The permissions.

    Raises:
        PermissionNotFound: A permission of the role is no longer registered.
    """
    return [get_permission(name) for name in await get_role_permission_names(role_id, session)]


async def get_registered_role_permissions(role_id: int, session: AsyncSession) -> list[str]:
    """Return the permission strings the role grants that are still registered.

    Raises RoleNotFound if there is no such role.
    """
    await get_role_or_raise(role_id, session=session)
    registered = set(available_permissions())
    return [permission for permission in await get_role_permission_names(role_id, session) if permission in registered]


async def get_permissions_for_roles(role_ids: list[int], session: AsyncSession) -> dict[int, list[str]]:
    """Return a {role_id: [permission, ...]} map for the given roles, fetched in a single query.

    Every requested role_id is present in the result (roles with no grants map to an empty list).
    Batches what would otherwise be one query per role into one SELECT.
    """
    permissions_by_role: dict[int, list[str]] = {role_id: [] for role_id in role_ids}
    if not role_ids:
        return permissions_by_role
    result = await session.exec(
        select(RolePermission.role_id, RolePermission.permission).where(col(RolePermission.role_id).in_(role_ids))
    )
    for role_id, permission in result.all():
        permissions_by_role[role_id].append(permission)
    return permissions_by_role


def get_role_risks(permission_names: list[str]) -> list[PermissionRisk]:
    """Return the risks of holding a role: those of every permission it holds, each once, in the risks' order.

    A permission the registry no longer declares adds none.
    """
    held = {
        risk
        for name in permission_names
        if (permission := PERMISSIONS.get(name)) is not None
        for risk in permission.risks
    }
    return [risk for risk in PermissionRisk if risk in held]


def available_permissions() -> list[str]:
    """Return every registered permission string — the vocabulary assignable to roles."""
    return [permission.name for permission in PERMISSIONS.iter_values()]
