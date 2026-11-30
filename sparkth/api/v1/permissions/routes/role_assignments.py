"""Role-assignment routes (mounted under ``/roles``): list, give and take away a role for users.

Every route addresses one role by ``{role_id}`` and authorizes at the ``role`` scope, so a grant can be
delegated to a single role; a global grant still satisfies it via the scope cascade. Listing needs
``role.read``, giving a role ``role.assign`` and taking it away ``role.revoke``. A request gives the role to
the users it names (``user_ids``) at one scope the caller names, and a holder of ``role.assign`` at a role may
give it at any scope. A request takes the role away by assignment ids (``assignment_ids`` in the
body); only an active assignment of the role in the path is found. Each request names at least one id and
no more than the request limit, and giving and taking away are each all or nothing.
Authored with LLM (Claude) assistance.
"""

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    RoleAssignmentsRevoke,
    UserRoleAssignmentResponse,
    UserRoleAssignmentsCreate,
)
from sparkth.core.models.user import User
from sparkth.core.permissions.grants import get_role_assignment, get_user_assignments_of_role
from sparkth.core.permissions.models import RoleAssignment
from sparkth.core.permissions.roles import get_role
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import (
    ROLE_ASSIGN,
    ROLE_READ,
    ROLE_REVOKE,
    assign_role,
    get_permission_scope,
    revoke_role,
)
from sparkth.lib.permissions.exceptions import InvalidScopeObjectId
from sparkth.lib.permissions.scopes import PLUGIN, ROLE, PermissionScope
from sparkth.lib.plugins import get_plugin_loader
from sparkth.services.users.service import get_user

router = APIRouter()


def _resolve_grant_scope(scope: str, scope_object_id: str | None) -> PermissionScope:
    """Return the registered scope kind named ``scope``.

    Raises when the kind is unknown, and when it is ``plugin`` and ``scope_object_id`` is not the name
    of a loaded plugin. Any other kind accepts the object id as given.
    """
    permission_scope = get_permission_scope(scope)
    if permission_scope is PLUGIN and scope_object_id is not None:
        loaded = [name for name, _ in get_plugin_loader().get_loaded_plugins()]
        if scope_object_id not in loaded:
            raise InvalidScopeObjectId(scope, scope_object_id)
    return permission_scope


def _build_user_assignment_response(
    assignment: RoleAssignment, user: User, role_name: str
) -> UserRoleAssignmentResponse:
    """Assemble the response for a user's role assignment, guarding the persisted-id invariant."""
    if assignment.id is None:
        raise RuntimeError(f"Role assignment has no id: {assignment!r}")
    return UserRoleAssignmentResponse(
        id=assignment.id,
        user_id=assignment.user_id,
        name=user.name,
        username=user.username,
        role_id=assignment.role_id,
        role_name=role_name,
        scope=assignment.scope,
        scope_object_id=assignment.scope_object_id,
        assigned_at=assignment.created_at,
    )


@router.get(
    "/{role_id}/assignments/users",
    response_model=list[UserRoleAssignmentResponse],
    dependencies=[Depends(ROLE_READ.require(ROLE, "role_id"))],
)
async def list_user_role_assignments(
    role_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> list[UserRoleAssignmentResponse]:
    """List a page of the users holding a role, by assignment id. Returns each user's scope and grant time."""
    role = await get_role(role_id, session)
    rows = await get_user_assignments_of_role(role_id, session, limit=limit, offset=offset)
    return [_build_user_assignment_response(assignment, user, role.name) for assignment, user in rows]


@router.post(
    "/{role_id}/assignments/users",
    response_model=list[UserRoleAssignmentResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ROLE_ASSIGN.require(ROLE, "role_id"))],
)
async def assign_role_to_users(
    role_id: int, payload: UserRoleAssignmentsCreate, session: AsyncSession = Depends(get_async_session)
) -> list[UserRoleAssignmentResponse]:
    """Give a role to users at one scope, up to the request limit, all or nothing.

    Every user must exist and not be deleted, else the request answers 404 and changes nothing; an unknown
    or invalid scope answers 422 likewise. A user who already holds the role at that scope is returned
    unchanged, and an id repeated in the request counts once. Returns one assignment per distinct user, in
    request order.
    """
    role = await get_role(role_id, session)
    user_ids = list(dict.fromkeys(payload.user_ids))
    # ponytail: one lookup per user, capped by the request limit; one batched query if that ceiling rises.
    users = [await get_user(user_id, session) for user_id in user_ids]
    permission_scope = _resolve_grant_scope(payload.scope, payload.scope_object_id)
    assignments = [
        await assign_role(user_id, role.name, permission_scope, payload.scope_object_id, session)
        for user_id in user_ids
    ]
    response = [
        _build_user_assignment_response(assignment, user, role.name) for assignment, user in zip(assignments, users)
    ]
    await session.commit()
    return response


@router.delete(
    "/{role_id}/assignments/users",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ROLE_REVOKE.require(ROLE, "role_id"))],
)
async def revoke_user_role_assignments(
    role_id: int, payload: RoleAssignmentsRevoke, session: AsyncSession = Depends(get_async_session)
) -> None:
    """Take a role away from users, given as ``assignment_ids`` in the request body, up to the request limit.

    All or nothing: an id that is unknown, already revoked or of another role answers 404, and an assignment
    whose stored scope is no longer registered, or whose stored scope and object pairing is no longer valid,
    answers 422; either way nothing is revoked. Returns 204 No Content.
    """
    role = await get_role(role_id, session)
    # ponytail: one lookup per id, capped by the request limit; one batched query if that ceiling rises.
    assignments = [await get_role_assignment(i, role_id, session) for i in dict.fromkeys(payload.assignment_ids)]
    # ponytail: a row whose scope kind is no longer registered cannot be revoked here (422, nothing revoked);
    # upgrade to a revoke that works from the row's own strings.
    permission_scopes = [get_permission_scope(assignment.scope) for assignment in assignments]
    for assignment, permission_scope in zip(assignments, permission_scopes):
        await revoke_role(assignment.user_id, role.name, permission_scope, assignment.scope_object_id, session)
    await session.commit()
