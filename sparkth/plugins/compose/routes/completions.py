from typing import Any

from fastapi import APIRouter, Depends

from sparkth.plugins.compose.models import Conversation
from sparkth.plugins.compose.permissions import CONVERSATION, CONVERSATION_WRITE
from sparkth.plugins.compose.routes.dependencies import TurnDependencies, get_turn_conversation
from sparkth.plugins.compose.routes.utils.stream_schema import get_stream_status_schema
from sparkth.plugins.compose.routes.utils.turn import run_turn
from sparkth.plugins.compose.schemas import ChatCompletionRequest, ChatCompletionResponse

router = APIRouter()


# The handler returns ChatCompletionResponse (stream=false) or an SSE
# StreamingResponse (stream=true); response_model alone cannot express that
# union, so the 200 response declares both content types explicitly. The event
# stream's schema covers its status events only, not the reply's text, the final event or errors;
# the frontend's status types are generated from it.
@router.post(
    "/completions",
    response_model=None,
    responses={
        200: {
            "model": ChatCompletionResponse,
            "content": {"text/event-stream": {"schema": get_stream_status_schema()}},
        }
    },
    dependencies=[Depends(CONVERSATION_WRITE.require_for_object(CONVERSATION, get_turn_conversation))],
)
async def compose_completion(
    request: ChatCompletionRequest,
    turn_conversation: Conversation = Depends(get_turn_conversation),
    dependencies: TurnDependencies = Depends(),
) -> Any:
    return await run_turn(request, request.conversation_id, turn_conversation.user_id, dependencies)
