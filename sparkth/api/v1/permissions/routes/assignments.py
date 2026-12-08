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
from sparkth.core.permissions import grants as grant_engine
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import ROLE_READ, object_id_str_to_int
from sparkth.lib.permissions.scopes import ROLE

router = APIRouter()


@router.get("", response_model=RoleAssignmentListResponse)
async def list_role_assignments(
    query: Annotated[RoleAssignmentListQuery, Query()],
    accessible_ids: set[str] | None = Depends(ROLE_READ.require_for_any_object(ROLE)),
    session: AsyncSession = Depends(get_async_session),
) -> RoleAssignmentListResponse:
    """List the active role assignments of one page of users.

    Role grants come from three sources: granted by a user, by the system or by a group. Each user's grants
    come together: grants by users are listed first, then grants by groups, then grants by the system. Only
    the assignments of roles the caller may read are listed.

    Returns:
        The assignments of the users on the page, and the total number of users. A page past the last one
        is empty and reports a total of zero.
    """
    role_ids = object_id_str_to_int(accessible_ids)
    if query.role_id is not None:
        requested_role_ids = set(query.role_id)
        role_ids = requested_role_ids if role_ids is None else role_ids & requested_role_ids
    scopes = None if query.scope is None else set(query.scope)
    page = await grant_engine.get_role_grants_by_user(
        role_ids, session, scopes=scopes, search=query.search, limit=query.limit, offset=query.offset
    )
    return RoleAssignmentListResponse.model_validate(
        {"assignments": page.grants, "total": page.total}, from_attributes=True
    )
