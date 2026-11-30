"""Assignment sub-router (mounted at ``/assignments``): the role assignments of users and groups, across roles.

Listing returns the assignments of the roles the caller holds ``role.read`` at (every role for a global grant).
"""

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.constants import (
    DEFAULT_ASSIGNMENT_PAGE_SIZE,
    MAX_ASSIGNMENT_PAGE_SIZE,
    MAX_ASSIGNMENT_SEARCH_LENGTH,
    MAX_SCOPE_KIND_LENGTH,
)
from sparkth.api.v1.permissions.schemas import RoleAssignmentListResponse, RoleAssignmentResponse
from sparkth.core.permissions import grants as grant_engine
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import ROLE_READ, object_id_str_to_int
from sparkth.lib.permissions.scopes import ROLE

router = APIRouter()


@router.get("", response_model=RoleAssignmentListResponse)
async def list_role_assignments(
    role_id: int | None = Query(None, ge=1, description="Keep the assignments of this role."),
    scope: str | None = Query(
        None, max_length=MAX_SCOPE_KIND_LENGTH, description="Keep the assignments at this scope kind."
    ),
    search: str | None = Query(
        None,
        min_length=1,
        max_length=MAX_ASSIGNMENT_SEARCH_LENGTH,
        description="Keep the assignees whose name contains this text.",
    ),
    limit: int = Query(DEFAULT_ASSIGNMENT_PAGE_SIZE, ge=1, le=MAX_ASSIGNMENT_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    accessible_ids: set[str] | None = Depends(ROLE_READ.require_for_any_object(ROLE)),
    session: AsyncSession = Depends(get_async_session),
) -> RoleAssignmentListResponse:
    """List a page of the active role assignments of users and groups, newest first.

    Only the assignments of roles the caller may read are listed and counted, so asking for a role
    the caller may not read lists nothing. The filters narrow both the page and the total.

    Returns:
        The page of assignments, and the total across all pages. A page past the last one is empty
        and reports a total of zero.
    """
    role_ids = object_id_str_to_int(accessible_ids)
    if role_id is not None:
        role_ids = {role_id} if role_ids is None else role_ids & {role_id}
    page = await grant_engine.get_role_grant_page(
        role_ids, session, scope=scope, search=search, limit=limit, offset=offset
    )
    return RoleAssignmentListResponse(
        assignments=[RoleAssignmentResponse.model_validate(grant, from_attributes=True) for grant in page.grants],
        total=page.total,
    )
