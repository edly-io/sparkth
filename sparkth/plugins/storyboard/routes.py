"""Routes of the storyboard plugin."""

from fastapi import APIRouter, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import get_current_user_id
from sparkth.lib.db import get_async_session
from sparkth.plugins.storyboard.schemas import AttachStoryboardsRequest, AttachStoryboardsResponse
from sparkth.plugins.storyboard.service import attach_storyboard_links

router = APIRouter()


@router.post("/documents")
async def attach_storyboards(
    request: AttachStoryboardsRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
) -> AttachStoryboardsResponse:
    """Attach the storyboards that the pasted links point to, reporting an error per link."""
    return await attach_storyboard_links(user_id, request.links, session)
