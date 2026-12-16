"""Group sub-router (mounted at ``/groups``): CRUD for user groups, their members and their roles.

The roles a group holds can be listed here; giving and taking one away is done from the role's
assignment routes. The endpoints that address one group by ``{group_id}`` (get/update/delete, the
member routes and the roles list) authorize at the ``group`` scope, so a grant can be delegated to a
single group; a global grant still satisfies them via the scope cascade. Listing members or roles needs
``group.read``. Adding members (``POST .../members`` with ``user_ids``) needs ``group.member.add`` and
removing them (``DELETE .../members`` with ``user_ids``) needs ``group.member.remove``; each request names
at least one user and no more than the request limit, and changes every listed user or none. Listing
groups returns the groups the caller holds ``group.read`` at (every group for a global grant); creating a
group stays global.
Authored with LLM (Claude) assistance.
"""

from fastapi import APIRouter, Depends, Query, status
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    GroupCreate,
    GroupMemberResponse,
    GroupMembersChange,
    GroupResponse,
    GroupRoleAssignmentResponse,
    GroupUpdate,
)
from sparkth.core.permissions import groups as group_engine
from sparkth.core.permissions.models import Group
from sparkth.core.permissions.roles import list_roles
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import (
    GROUP_CREATE,
    GROUP_DELETE,
    GROUP_MEMBER_ADD,
    GROUP_MEMBER_REMOVE,
    GROUP_READ,
    GROUP_UPDATE,
    USER_READ,
    get_scope_object_ids,
    object_id_str_to_int,
)
from sparkth.lib.permissions.scopes import GROUP, USER, PermissionScopeObject
from sparkth.services.users.service import get_user

router = APIRouter()


async def get_added_user_ids(payload: GroupMembersChange) -> list[str]:
    """Get the ids of the users a request adds to a group, as they are written in a scope path."""
    return [str(user_id) for user_id in payload.user_ids]


def _create_group_response(group: Group, member_counts: dict[int, int], role_counts: dict[int, int]) -> GroupResponse:
    """Describe a group with how many members and roles it has.

    Args:
        group: The group to describe.
        member_counts: How many members each group has, keyed by group id. A group left out has none.
        role_counts: How many roles each group holds, keyed by group id. A group left out holds none.

    Returns:
        The group as the API returns it.

    Raises:
        RuntimeError: The group has no id, so it was never saved.
    """
    if group.id is None:
        raise RuntimeError(f"Group has no id: {group!r}")
    return GroupResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        member_count=member_counts.get(group.id, 0),
        role_count=role_counts.get(group.id, 0),
    )


@router.get("", response_model=list[GroupResponse])
async def list_groups(
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(GROUP_READ.require_for_any_object(GROUP)),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupResponse]:
    """List the groups the caller may read. Returns the details of each group."""
    readable_group_ids = object_id_str_to_int(get_scope_object_ids(accessible_scope_objects))
    groups = await group_engine.list_groups(readable_group_ids, session)
    group_ids = [group.id for group in groups if group.id is not None]
    member_counts = await group_engine.get_group_member_counts(group_ids, session)
    role_counts = await group_engine.get_group_role_counts(group_ids, session)
    return [_create_group_response(group, member_counts, role_counts) for group in groups]


@router.post(
    "",
    response_model=GroupResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(GROUP_CREATE.require_globally())],
)
async def create_group(payload: GroupCreate, session: AsyncSession = Depends(get_async_session)) -> GroupResponse:
    """Create a group. Returns the details of the created group."""
    group = await group_engine.create_group(payload.name, payload.description, session)
    return _create_group_response(group, {}, {})


@router.get(
    "/{group_id}",
    response_model=GroupResponse,
    dependencies=[Depends(GROUP_READ.require(GROUP, "group_id"))],
)
async def get_group(group_id: int, session: AsyncSession = Depends(get_async_session)) -> GroupResponse:
    """Fetch a group by id. Returns the details of the group."""
    group = await group_engine.get_group(group_id, session)
    member_counts = await group_engine.get_group_member_counts([group_id], session)
    role_counts = await group_engine.get_group_role_counts([group_id], session)
    return _create_group_response(group, member_counts, role_counts)


@router.patch(
    "/{group_id}",
    response_model=GroupResponse,
    dependencies=[Depends(GROUP_UPDATE.require(GROUP, "group_id"))],
)
async def update_group(
    group_id: int, payload: GroupUpdate, session: AsyncSession = Depends(get_async_session)
) -> GroupResponse:
    """Update a group's name and/or description. Returns the details of the updated group."""
    group = await group_engine.update_group(group_id, payload.name, payload.description, session)
    member_counts = await group_engine.get_group_member_counts([group_id], session)
    role_counts = await group_engine.get_group_role_counts([group_id], session)
    return _create_group_response(group, member_counts, role_counts)


@router.delete(
    "/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(GROUP_DELETE.require(GROUP, "group_id"))],
)
async def delete_group(group_id: int, session: AsyncSession = Depends(get_async_session)) -> None:
    """Delete a group with its memberships, role assignments and scoped grants. Returns 204 No Content."""
    await group_engine.delete_group(group_id, session)


@router.get(
    "/{group_id}/members",
    response_model=list[GroupMemberResponse],
    dependencies=[Depends(GROUP_READ.require(GROUP, "group_id"))],
)
async def list_group_members(
    group_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupMemberResponse]:
    """List a page of a group's active members, oldest first.

    Returns each member's id, name, username and join time.
    """
    members = await group_engine.get_group_members(group_id, session, limit=limit, offset=offset)
    return [GroupMemberResponse.from_membership(membership, user) for membership, user in members]


@router.post(
    "/{group_id}/members",
    response_model=list[GroupMemberResponse],
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(GROUP_MEMBER_ADD.require(GROUP, "group_id")),
        Depends(USER_READ.require_for_objects(USER, get_added_user_ids)),
    ],
)
async def add_group_members(
    group_id: int, payload: GroupMembersChange, session: AsyncSession = Depends(get_async_session)
) -> list[GroupMemberResponse]:
    """Add users to a group in one request, up to the request limit, all or nothing.

    A user who is already a member is returned unchanged, and an id repeated in the request counts once.
    Returns one member per distinct user, in request order.

    - Refuses, changing nothing, when the caller lacks ``user.read`` at one of the users.
    - Raises UserNotFound, changing nothing, when a user does not exist or is deleted.
    - Raises GroupNotFound when the group does not exist.
    """
    user_ids = list(dict.fromkeys(payload.user_ids))
    # ponytail: one lookup per user, capped by the request limit; one batched query if that ceiling rises.
    users = [await get_user(user_id, session) for user_id in user_ids]
    memberships = [await group_engine.add_group_member(user_id, group_id, session) for user_id in user_ids]
    response = [GroupMemberResponse.from_membership(membership, user) for membership, user in zip(memberships, users)]
    await session.commit()
    return response


@router.delete(
    "/{group_id}/members",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(GROUP_MEMBER_REMOVE.require(GROUP, "group_id"))],
)
async def remove_group_members(
    group_id: int, payload: GroupMembersChange, session: AsyncSession = Depends(get_async_session)
) -> None:
    """Take users, given as ``user_ids`` in the request body, out of a group, up to the request limit.

    A user who is not a member is skipped. Returns 204 No Content, or 404 for an unknown group.
    """
    await group_engine.get_group(group_id, session)
    # ponytail: one removal query per user, capped by the request limit; one batched update if that ceiling rises.
    for user_id in dict.fromkeys(payload.user_ids):
        await group_engine.remove_group_member(user_id, group_id, session)
    await session.commit()


@router.get(
    "/{group_id}/roles",
    response_model=list[GroupRoleAssignmentResponse],
    dependencies=[Depends(GROUP_READ.require(GROUP, "group_id"))],
)
async def list_group_roles(
    group_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupRoleAssignmentResponse]:
    """List a page of the roles a group holds, oldest first.

    Returns each assignment's role, scope and grant time.
    """
    group = await group_engine.get_group(group_id, session)
    assignments = await group_engine.get_group_roles(group_id, session, limit=limit, offset=offset)
    roles = await list_roles({assignment.role_id for assignment in assignments}, session)
    role_names = {role.id: role.name for role in roles}
    return [
        GroupRoleAssignmentResponse.from_assignment(assignment, group, role_names[assignment.role_id])
        for assignment in assignments
    ]
