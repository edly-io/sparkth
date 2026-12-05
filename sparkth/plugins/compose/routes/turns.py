from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from sparkth.lib.auth import get_current_user
from sparkth.lib.i18n import _
from sparkth.lib.models import User
from sparkth.plugins.compose.routes.utils.live_turns import request_stop

router = APIRouter(prefix="/turns")


@router.post("/{turn_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_turn(turn_id: UUID, current_user: User = Depends(get_current_user)) -> None:
    """Ask a streaming turn to stop. 404 covers both an unknown turn and another user's."""
    if not request_stop(str(turn_id), cast(int, current_user.id)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=_("No generation is running for this turn."),
        )
