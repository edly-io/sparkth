"""Assignment sub-router (mounted at ``/assignments``): the role assignments of users, across roles.

Listing returns, a page of users at a time, the assignments of the roles the caller holds ``role.read`` at
(every role for a global grant), including those a user holds through a group.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    RoleAssignmentListQuery,
    RoleAssignmentListResponse,
)
from sparkth.core.permissions import role_assignments as role_assignment_engine
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import ROLE_READ, get_scope_object_ids, object_id_str_to_int
from sparkth.lib.permissions.scopes import ROLE, PermissionScopeObject

router = APIRouter()


@router.get("", response_model=RoleAssignmentListResponse)
async def list_role_assignments(
    query: Annotated[RoleAssignmentListQuery, Query()],
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(ROLE_READ.require_for_any_object(ROLE)),
    session: AsyncSession = Depends(get_async_session),
) -> RoleAssignmentListResponse:
    """List the active role assignments of one page of users.

    Role assignments come from three sources: made by a user, held through a group, or made by the system. Each user's
    assignments come together: those made by a user first, then those held through a group, then those made by the
    system. Only the assignments of roles the caller may read are listed.

    Returns:
        The assignments of the users on the page, and the total number of users. A page past the last one
        is empty and reports a total of zero.
    """
    role_ids = object_id_str_to_int(get_scope_object_ids(accessible_scope_objects))
    if query.role_id is not None:
        # Keep only the requested roles the caller has access to. None means access to every role.
        role_ids = set(query.role_id) if role_ids is None else role_ids & set(query.role_id)
    page = await role_assignment_engine.get_paginated_user_role_assignments(
        role_ids, query.limit, query.offset, session, query.scope, query.search
    )
    return RoleAssignmentListResponse.model_validate(page, from_attributes=True)
