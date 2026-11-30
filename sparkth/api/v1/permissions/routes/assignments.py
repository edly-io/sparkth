"""Assignment sub-router (mounted at ``/assignments``): the role assignments of users and groups, across roles.

Listing returns the assignments of the roles the caller holds ``role.read`` at (every role for a global grant).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.schemas import (
    RoleAssignmentListQuery,
    RoleAssignmentListResponse,
    RoleAssignmentResponse,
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
    """List a page of the active role assignments of users and groups.

    Those a user gave come first, then those the system gave, each newest first. Only the assignments
    of roles the caller may read are listed and counted, so asking for a role the caller may not read
    lists nothing. The filters narrow both the page and the total.

    Returns:
        The page of assignments, and the total across all pages. A page past the last one is empty
        and reports a total of zero.
    """
    role_ids = object_id_str_to_int(accessible_ids)
    if query.role_id is not None:
        role_ids = {query.role_id} if role_ids is None else role_ids & {query.role_id}
    page = await grant_engine.get_role_grant_page(
        role_ids, session, scope=query.scope, search=query.search, limit=query.limit, offset=query.offset
    )
    return RoleAssignmentListResponse(
        assignments=[RoleAssignmentResponse.model_validate(grant, from_attributes=True) for grant in page.grants],
        total=page.total,
    )
