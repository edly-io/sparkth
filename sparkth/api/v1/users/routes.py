"""Users API routes: list and look up users, gated by ``user.read`` at the ``user`` scope.
Authored with LLM (Claude) assistance."""

from fastapi import APIRouter, Depends, Query
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.users.schemas import UserSummary
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import USER_READ, get_scope_object_ids, object_id_str_to_int
from sparkth.lib.permissions.scopes import USER, PermissionScopeObject
from sparkth.services.users.service import get_user, list_users

router = APIRouter()


@router.get("", response_model=list[UserSummary])
async def list_user_summaries(
    identifier: str | None = Query(None, max_length=50),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(USER_READ.require_for_any_object(USER)),
    session: AsyncSession = Depends(get_async_session),
) -> list[UserSummary]:
    """List the active users the caller may read, ordered by username.

    Keeps those whose name, username or email contains ``identifier``. An empty ``identifier`` keeps
    everyone the caller may read.
    """
    readable_user_ids = object_id_str_to_int(get_scope_object_ids(accessible_scope_objects))
    users = await list_users(identifier, readable_user_ids, session, limit=limit, offset=offset)
    return [UserSummary.model_validate(user) for user in users]


@router.get(
    "/{user_id}",
    response_model=UserSummary,
    dependencies=[Depends(USER_READ.require_for_object(USER, path_param="user_id"))],
)
async def get_user_summary(user_id: int, session: AsyncSession = Depends(get_async_session)) -> UserSummary:
    """Return one active user the caller may read.

    - Raises UserNotFound when there is no active user with that id.
    """
    return UserSummary.model_validate(await get_user(user_id, session))
