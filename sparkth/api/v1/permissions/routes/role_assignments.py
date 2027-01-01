"""Role-assignment routes (mounted under ``/roles``): list, give and take away a role for users and groups.

Every route addresses one role by ``{role_id}`` and authorizes at the ``role`` scope, so a grant can be
delegated to a single role; a global grant still satisfies it via the scope cascade. Listing needs
``role.read``, giving a role ``role.assign`` and taking it away ``role.revoke``. A role is given at a
scope the caller names, and a holder of ``role.assign`` at a role may give it at any scope. A request gives
the role to the users (``user_ids``) or the groups (``group_ids``) it names at one scope, and takes it
away by assignment ids (``assignment_ids`` in the body). Each request names at least one id and no more
than the request limit, and giving and taking away are each all or nothing. Only an active assignment of
the role in the path is found. A user assignment and a group assignment live in separate tables, so an id
is found only on its own path.
Authored with LLM (Claude) assistance.
"""

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    GroupRoleAssignmentResponse,
    GroupRoleAssignmentsCreate,
    RoleAssignmentsRevoke,
    UserRoleAssignmentResponse,
    UserRoleAssignmentsCreate,
)
from sparkth.core.permissions import groups as group_engine
from sparkth.core.permissions import role_assignments as role_assignment_engine
from sparkth.core.permissions.role_assignments import (
    get_role_assignment,
    get_user_assignments_of_role,
    validate_plugin_scope_object,
)
from sparkth.core.permissions.roles import get_role_or_raise
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import (
    ROLE_ASSIGN,
    ROLE_READ,
    ROLE_REVOKE,
    get_permission_scope,
    revoke_role,
)
from sparkth.lib.permissions.scopes import ROLE, PermissionScope
from sparkth.lib.users import get_user

router = APIRouter()


def _get_assignment_permission_scope_or_raise(scope: str, scope_object_id: str | None) -> PermissionScope:
    """Get the registered scope named ``scope``, checking that a ``plugin`` scope names a loaded plugin.

    Any other scope, and a ``plugin`` scope without an object id, accepts the object id as given.

    Args:
        scope: The name of the scope the role is assigned at.
        scope_object_id: The id of the object the role is assigned on, or None when it names no object.

    Returns:
        The registered scope.

    Raises:
        PermissionScopeNotFound: No scope has that name.
        PluginNotLoaded: The scope is ``plugin`` and ``scope_object_id`` names no loaded plugin.
    """
    permission_scope = get_permission_scope(scope)
    validate_plugin_scope_object(permission_scope, scope_object_id)
    return permission_scope


@router.get(
    "/{role_id}/assignments/users",
    response_model=list[UserRoleAssignmentResponse],
    dependencies=[Depends(ROLE_READ.require_for_object(ROLE, path_param="role_id"))],
)
async def list_user_role_assignments(
    role_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> list[UserRoleAssignmentResponse]:
    """List a page of the users holding a role, by assignment id. Returns each user's scope and assignment time."""
    role = await get_role_or_raise(role_id, session=session)
    rows = await get_user_assignments_of_role(role_id, session, limit=limit, offset=offset)
    return [UserRoleAssignmentResponse.from_assignment(assignment, user, role.name) for assignment, user in rows]


@router.post(
    "/{role_id}/assignments/users",
    response_model=list[UserRoleAssignmentResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ROLE_ASSIGN.require_for_object(ROLE, path_param="role_id"))],
)
async def assign_role_to_users(
    role_id: int, payload: UserRoleAssignmentsCreate, session: AsyncSession = Depends(get_async_session)
) -> list[UserRoleAssignmentResponse]:
    """Give a role to users at one scope, up to the request limit, all or nothing.

    Every user must exist and not be deleted, else the request answers 404 and changes nothing; an unknown
    or invalid scope answers 422 likewise. A user who already holds the role at that scope answers 409 and
    changes nothing. An id repeated in the request counts once. Returns one assignment per distinct
    user, in request order.
    """
    role = await get_role_or_raise(role_id, session=session)
    user_ids = list(dict.fromkeys(payload.user_ids))
    # ponytail: one lookup per user, capped by the request limit; one batched query if that ceiling rises.
    users = [await get_user(user_id, session) for user_id in user_ids]
    permission_scope = _get_assignment_permission_scope_or_raise(payload.scope, payload.scope_object_id)
    assignments = await role_assignment_engine.assign_role_to_users(
        role.name, user_ids, permission_scope, payload.scope_object_id, session
    )
    response = [
        UserRoleAssignmentResponse.from_assignment(assignment, user, role.name)
        for assignment, user in zip(assignments, users)
    ]
    await session.commit()
    return response


@router.delete(
    "/{role_id}/assignments/users",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ROLE_REVOKE.require_for_object(ROLE, path_param="role_id"))],
)
async def revoke_user_role_assignments(
    role_id: int, payload: RoleAssignmentsRevoke, session: AsyncSession = Depends(get_async_session)
) -> None:
    """Take a role away from users, given as ``assignment_ids`` in the request body, up to the request limit.

    All or nothing: an id that is unknown, already revoked or of another role answers 404, and an assignment
    whose stored scope is no longer registered, or whose stored scope and object pairing is no longer valid,
    answers 422; either way nothing is revoked. Returns 204 No Content.
    """
    role = await get_role_or_raise(role_id, session=session)
    # ponytail: one lookup per id, capped by the request limit; one batched query if that ceiling rises.
    assignments = [await get_role_assignment(i, role_id, session) for i in dict.fromkeys(payload.assignment_ids)]
    # ponytail: a row whose scope kind is no longer registered, or whose stored pairing is no longer valid,
    # cannot be revoked here (422, nothing revoked); upgrade to a revoke that works from the row's own strings.
    permission_scopes = [get_permission_scope(assignment.scope) for assignment in assignments]
    for assignment, permission_scope in zip(assignments, permission_scopes):
        await revoke_role(assignment.user_id, role.name, permission_scope, assignment.scope_object_id, session)
    await session.commit()


@router.get(
    "/{role_id}/assignments/groups",
    response_model=list[GroupRoleAssignmentResponse],
    dependencies=[Depends(ROLE_READ.require_for_object(ROLE, path_param="role_id"))],
)
async def list_group_role_assignments(
    role_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupRoleAssignmentResponse]:
    """List a page of the groups holding a role, by assignment id. Returns each group's scope and assignment time."""
    role = await get_role_or_raise(role_id, session=session)
    rows = await group_engine.get_group_assignments_of_role(role_id, session, limit=limit, offset=offset)
    return [GroupRoleAssignmentResponse.from_assignment(assignment, group, role.name) for assignment, group in rows]


@router.post(
    "/{role_id}/assignments/groups",
    response_model=list[GroupRoleAssignmentResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ROLE_ASSIGN.require_for_object(ROLE, path_param="role_id"))],
)
async def assign_role_to_groups(
    role_id: int, payload: GroupRoleAssignmentsCreate, session: AsyncSession = Depends(get_async_session)
) -> list[GroupRoleAssignmentResponse]:
    """Give a role to groups at one scope, up to the request limit, all or nothing.

    Every group must exist, else the request answers 404 and changes nothing; an unknown or invalid scope
    answers 422 likewise. A group that already holds the role at that scope answers 409 and changes nothing.
    An id repeated in the request counts once. Returns one assignment per distinct group, in request
    order.
    """
    role = await get_role_or_raise(role_id, session=session)
    group_ids = list(dict.fromkeys(payload.group_ids))
    # ponytail: one lookup per group, capped by the request limit; one batched query if that ceiling rises.
    groups = [await group_engine.get_group(group_id, session) for group_id in group_ids]
    permission_scope = _get_assignment_permission_scope_or_raise(payload.scope, payload.scope_object_id)
    assignments = await group_engine.assign_role_to_groups(
        role.name, group_ids, permission_scope, payload.scope_object_id, session
    )
    response = [
        GroupRoleAssignmentResponse.from_assignment(assignment, group, role.name)
        for assignment, group in zip(assignments, groups)
    ]
    await session.commit()
    return response


@router.delete(
    "/{role_id}/assignments/groups",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ROLE_REVOKE.require_for_object(ROLE, path_param="role_id"))],
)
async def revoke_group_role_assignments(
    role_id: int, payload: RoleAssignmentsRevoke, session: AsyncSession = Depends(get_async_session)
) -> None:
    """Take a role away from groups, given as ``assignment_ids`` in the request body, up to the request limit.

    All or nothing: an id that is unknown, already revoked or of another role answers 404, and an assignment
    whose stored scope kind is no longer registered answers 422; either way nothing is revoked. Returns 204
    No Content.
    """
    role = await get_role_or_raise(role_id, session=session)
    # ponytail: one lookup per id, capped by the request limit; one batched query if that ceiling rises.
    assignments = [
        await group_engine.get_group_role_assignment(i, role_id, session) for i in dict.fromkeys(payload.assignment_ids)
    ]
    # ponytail: a row whose scope kind is no longer registered cannot be revoked here (422, nothing revoked);
    # upgrade to a revoke that works from the row's own strings.
    permission_scopes = [get_permission_scope(assignment.scope) for assignment in assignments]
    for assignment, permission_scope in zip(assignments, permission_scopes):
        await group_engine.revoke_role_from_group(
            assignment.group_id, role.name, permission_scope, assignment.scope_object_id, session
        )
    await session.commit()
