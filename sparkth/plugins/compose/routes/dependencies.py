from dataclasses import dataclass
from uuid import UUID

from fastapi import BackgroundTasks, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import get_current_user, get_current_user_id
from sparkth.lib.db import get_async_session
from sparkth.lib.llm import LLMConfigService, get_llm_service
from sparkth.lib.models import User
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.plugins import get_disabled_plugins
from sparkth.plugins.compose.config import ComposeSettings, get_compose_settings
from sparkth.plugins.compose.constants import COMPOSE_PLUGIN_NAME
from sparkth.plugins.compose.models import Conversation
from sparkth.plugins.compose.schemas import ChatCompletionRequest
from sparkth.plugins.compose.service import ComposeService, get_compose_service

# Gates every authoring route on the caller being allowed to use Compose.
require_compose_use = PLUGIN_USE.require_for_object(PLUGIN, COMPOSE_PLUGIN_NAME)


@dataclass
class TurnDependencies:
    """What a turn needs besides its request, resolved once per request.

    Attributes:
        background_tasks: The queue for work that runs after the response.
        current_user: The user sending the turn.
        session: The database session of the request.
        service: The conversation store.
        llm_service: The resolver of the caller's AI key.
        config: The Compose settings.
        disabled_plugins: The names of the plugins switched off for the caller.
    """

    background_tasks: BackgroundTasks
    current_user: User = Depends(get_current_user)
    session: AsyncSession = Depends(get_async_session)
    service: ComposeService = Depends(get_compose_service)
    llm_service: LLMConfigService = Depends(get_llm_service)
    config: ComposeSettings = Depends(get_compose_settings)
    disabled_plugins: set[str] = Depends(get_disabled_plugins)


async def get_conversation(
    conversation_id: UUID,
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> Conversation:
    """Resolve a conversation UUID to its model, whoever owns it.

    Raises ConversationNotFound when no conversation has that UUID, which the registry renders as
    a 404.
    """
    return await service.get_conversation(session, conversation_id)


async def get_conversation_owner_id(conversation: Conversation = Depends(get_conversation)) -> int:
    """Return the id of the user who owns the conversation named in the path.

    Raises the not-found error for an unknown UUID, before any permission is checked.
    """
    return conversation.user_id


async def get_turn_conversation(
    request: ChatCompletionRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> Conversation:
    """Return the conversation a turn is checked at.

    A turn that names a conversation gets the stored one, whoever owns it. A first message gets an unsaved
    stand-in owned by the caller: only its path is checked, it is never stored, and the turn creates its
    own conversation.

    Takes the turn's body under the route's own parameter name and type, so the request still has one
    flat body. Raises ConversationNotFound when the named conversation does not exist, which the
    registry renders as a 404.
    """
    if request.conversation_id is not None:
        return await service.get_conversation(session, request.conversation_id)
    # Empty provider and model: the stand-in is never saved.
    return Conversation(user_id=user_id, provider="", model="")
