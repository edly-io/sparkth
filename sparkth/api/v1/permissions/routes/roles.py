"""Role sub-router (mounted at ``/roles``): role CRUD and managing a role's permission grants.

Roles are created and edited here by end users with the ``role.*`` permissions; a role shipped with
Sparkth cannot be changed or deleted, so those endpoints refuse it with 409. The endpoints that
address one role by ``{role_id}`` (get/update/delete and its permission grants) authorize at the
``role`` scope, so a grant can be delegated to a single role; a
global grant still satisfies them via the scope cascade. Listing returns the roles the caller holds
``role.read`` at (every role for a global grant); creating a role stays global. Permissions and
scopes themselves are NOT manageable through this API — they are declared in code (platform
defaults or plugin hooks); this API only assigns the already-registered permissions to roles. Every
role response says whether every account is given the role, how many people and groups hold it, and the
risks of its permissions.
"""

from fastapi import APIRouter, Depends, status
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    RoleCreate,
    RolePermissionsSet,
    RoleResponse,
    RoleUpdate,
)
from sparkth.core.permissions import roles as role_engine
from sparkth.core.permissions.models import Role
from sparkth.core.permissions.types import RoleAssigneeCounts
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import (
    ROLE_CREATE,
    ROLE_DELETE,
    ROLE_READ,
    ROLE_UPDATE,
    get_scope_object_ids,
    object_id_str_to_int,
)
from sparkth.lib.permissions.scopes import GLOBAL, ROLE, PermissionScopeObject

router = APIRouter()


def _role_id(role: Role) -> int:
    """Return the role's primary key, raising if it is unset.

    A persisted/refreshed role always has an id; a real guard (not a bare ``assert``, which
    ``python -O`` strips) is what keeps the invariant enforced in optimized builds.
    """
    if role.id is None:
        raise RuntimeError(f"Role has no id: {role!r}")
    return role.id


def _build_role_response(role: Role, permissions: list[str], assignees: RoleAssigneeCounts) -> RoleResponse:
    """Assemble a RoleResponse from a role and its already-fetched permission grants and assignee counts."""
    return RoleResponse(
        id=_role_id(role),
        name=role.name,
        description=role.description,
        permissions=permissions,
        is_builtin=role.is_builtin,
        is_default=role.is_default,
        user_count=assignees.user_count,
        group_count=assignees.group_count,
        risks=role_engine.get_role_risks(permissions),
    )


async def _role_to_response(role: Role, session: AsyncSession) -> RoleResponse:
    """Build a RoleResponse for one persisted role, fetching its permission grants and assignee counts."""
    role_id = _role_id(role)
    permissions = await role_engine.get_role_permission_names(role_id, session)
    assignees = await role_engine.get_role_assignee_counts([role_id], session)
    return _build_role_response(role, permissions, assignees[role_id])


@router.get("", response_model=list[RoleResponse])
async def list_roles(
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(ROLE_READ.require_for_any_object(ROLE)),
    session: AsyncSession = Depends(get_async_session),
) -> list[RoleResponse]:
    """List the roles the caller may read.

    Returns a list of RoleResponse (id, name, description, permissions, is_builtin, is_default,
    user_count, group_count, risks).

    Grants and assignee counts are fetched for every listed role in batched queries.
    """
    readable_role_ids = object_id_str_to_int(get_scope_object_ids(accessible_scope_objects))
    listed_roles = await role_engine.list_roles(readable_role_ids, session)
    role_ids = [_role_id(role) for role in listed_roles]
    permissions_by_role = await role_engine.get_permissions_for_roles(role_ids, session)
    assignees_by_role = await role_engine.get_role_assignee_counts(role_ids, session)
    return [
        _build_role_response(role, permissions_by_role.get(_role_id(role), []), assignees_by_role[_role_id(role)])
        for role in listed_roles
    ]


@router.post(
    "",
    response_model=RoleResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(ROLE_CREATE.require(GLOBAL)), Depends(ROLE_UPDATE.require(GLOBAL))],
)
async def create_role(payload: RoleCreate, session: AsyncSession = Depends(get_async_session)) -> RoleResponse:
    """Create a role, granting it its permissions in the same transaction.

    The permissions are the ones listed, or those of the role named by ``duplicate_of``. A listed
    permission that is not registered is refused with 422 and nothing is created; a duplicated
    role's permission that is no longer registered is left out. A missing role to duplicate is
    refused with 404. Needs ``role.update`` at global as well as ``role.create``, since the new role
    can be given permissions. Returns the created RoleResponse, which nobody holds yet.
    """
    permissions = payload.permissions
    if payload.duplicate_of is not None:
        permissions = await role_engine.get_registered_role_permissions(payload.duplicate_of, session)
    role = await role_engine.create_role(payload.name, payload.description, session, permissions=permissions)
    return await _role_to_response(role, session)


@router.get(
    "/{role_id}",
    response_model=RoleResponse,
    dependencies=[Depends(ROLE_READ.require_for_object(ROLE, path_param="role_id"))],
)
async def get_role(role_id: int, session: AsyncSession = Depends(get_async_session)) -> RoleResponse:
    """Fetch a role by id. Returns its RoleResponse, with its permissions and how many people and groups hold it."""
    role = await role_engine.get_role_or_raise(role_id, session=session)
    return await _role_to_response(role, session)


@router.patch(
    "/{role_id}",
    response_model=RoleResponse,
    dependencies=[Depends(ROLE_UPDATE.require_for_object(ROLE, path_param="role_id"))],
)
async def update_role(
    role_id: int, payload: RoleUpdate, session: AsyncSession = Depends(get_async_session)
) -> RoleResponse:
    """Update a role's name and/or description. Refused with 409 for a role shipped with Sparkth.

    Returns the updated RoleResponse.
    """
    role = await role_engine.update_role(role_id, payload.name, payload.description, session)
    return await _role_to_response(role, session)


@router.delete(
    "/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ROLE_DELETE.require_for_object(ROLE, path_param="role_id"))],
)
async def delete_role(role_id: int, session: AsyncSession = Depends(get_async_session)) -> None:
    """Delete a role and its assignments. Refused with 409 for a role shipped with Sparkth. Returns 204."""
    await role_engine.delete_role(role_id, session)


@router.put(
    "/{role_id}/permissions",
    response_model=RoleResponse,
    dependencies=[Depends(ROLE_UPDATE.require_for_object(ROLE, path_param="role_id"))],
)
async def update_role_permissions(
    role_id: int, payload: RolePermissionsSet, session: AsyncSession = Depends(get_async_session)
) -> RoleResponse:
    """Make the role grant exactly the listed permissions, in one transaction.

    Grants what is missing and revokes what is not listed. Refused, changing nothing, with:

    - RoleIsBuiltin when the role ships with Sparkth.
    - PermissionNotFound when a permission being added is not registered.
    - PermissionNotGrantableAtScope when a permission being added cannot be granted at a scope the role
      is assigned at.

    Returns the updated RoleResponse.
    """
    role = await role_engine.update_role_permissions(role_id, payload.permissions, session)
    return await _role_to_response(role, session)
