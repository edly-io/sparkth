"""Assignment sub-router (mounted at ``/assignments``): the role assignments of users and groups, across roles.

Listing returns the assignments of the roles the caller holds ``role.read`` at (every role for a global grant).
"""

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.constants import DEFAULT_ASSIGNMENT_PAGE_SIZE, MAX_ASSIGNMENT_PAGE_SIZE
from sparkth.api.v1.permissions.schemas import RoleAssignmentListResponse, RoleAssignmentResponse
from sparkth.core.permissions import grants as grant_engine
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import ROLE_READ, object_id_str_to_int
from sparkth.lib.permissions.scopes import ROLE

router = APIRouter()


@router.get("", response_model=RoleAssignmentListResponse)
async def list_role_assignments(
    limit: int = Query(DEFAULT_ASSIGNMENT_PAGE_SIZE, ge=1, le=MAX_ASSIGNMENT_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    accessible_ids: set[str] | None = Depends(ROLE_READ.require_for_any_object(ROLE)),
    session: AsyncSession = Depends(get_async_session),
) -> RoleAssignmentListResponse:
    """List a page of the active role assignments of users and groups, newest first.

    Only the assignments of roles the caller may read are listed and counted.

    Returns:
        The page of assignments, and the total across all pages. A page past the last one is empty
        and reports a total of zero.
    """
    page = await grant_engine.get_role_grant_page(
        object_id_str_to_int(accessible_ids), session, limit=limit, offset=offset
    )
    return RoleAssignmentListResponse(
        assignments=[RoleAssignmentResponse.model_validate(grant, from_attributes=True) for grant in page.grants],
        total=page.total,
    )
