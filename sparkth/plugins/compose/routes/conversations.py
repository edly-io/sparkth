from typing import cast

from fastapi import APIRouter, Depends, Query
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.db import get_async_session
from sparkth.lib.log import get_logger
from sparkth.lib.permissions import get_listed_owner_id
from sparkth.lib.permissions.scopes import USER
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.permissions import CONVERSATION, CONVERSATION_READ
from sparkth.plugins.compose.routes.dependencies import get_conversation as get_conversation_record
from sparkth.plugins.compose.routes.utils import parse_metadata_flag, parse_metadata_list, parse_metadata_value
from sparkth.plugins.compose.schemas import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationResponse,
    MessageResponse,
)
from sparkth.plugins.compose.service import ComposeService, get_compose_service

logger = get_logger(__name__)

router = APIRouter()


def _message_response(msg: Message) -> MessageResponse:
    """Build the response for a stored message, parsing its role and metadata into typed fields."""
    return MessageResponse.model_validate(
        {
            "id": msg.id,
            "role": msg.role,
            "content": msg.content,
            "tokens_used": msg.tokens_used,
            "cost": msg.cost,
            "created_at": msg.created_at,
            "message_type": msg.message_type,
            "attachment_name": msg.attachment_name,
            "attachment_size": msg.attachment_size,
            "rag_sections": parse_metadata_list(msg.model_metadata, "rag_sections"),
            "tool_calls": parse_metadata_list(msg.model_metadata, "tool_calls"),
            "upload_notices": parse_metadata_list(msg.model_metadata, "upload_notices"),
            "plan": parse_metadata_value(msg.model_metadata, "plan_snapshot"),
            "is_error": msg.is_error,
            "stopped": parse_metadata_flag(msg.model_metadata, "stopped"),
        }
    )


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    dependencies=[Depends(CONVERSATION_READ.require_for_object(USER, get_listed_owner_id))],
)
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    owner_id: int = Depends(get_listed_owner_id),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> ConversationListResponse:
    conversations, total = await service.list_conversations(
        session=session,
        user_id=owner_id,
        limit=limit,
        offset=offset,
    )

    conv_ids = [conv.id for conv in conversations]

    count_stmt = (
        select(Message.conversation_id, func.count(col(Message.id)).label("message_count"))
        .where(col(Message.conversation_id).in_(conv_ids))
        .group_by(col(Message.conversation_id))
    )
    count_result = await session.exec(count_stmt)
    message_counts = {row[0]: row[1] for row in count_result.all()}

    conversation_responses = [
        ConversationResponse(
            id=conv.uuid,
            provider=conv.provider,
            model=conv.model,
            title=conv.title,
            total_tokens_used=conv.total_tokens_used,
            total_cost=conv.total_cost,
            message_count=message_counts.get(cast(int, conv.id), 0),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )
        for conv in conversations
    ]

    return ConversationListResponse(
        conversations=conversation_responses,
        total=total,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    dependencies=[Depends(CONVERSATION_READ.require_for_object(CONVERSATION, get_conversation_record))],
)
async def get_conversation(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    conversation: Conversation = Depends(get_conversation_record),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> ConversationDetailResponse:
    messages = await service.get_conversation_messages(
        session=session,
        conversation_id=cast(int, conversation.id),
        limit=limit,
        offset=offset,
        exclude_errors=False,
    )

    message_responses = [_message_response(msg) for msg in messages]

    return ConversationDetailResponse(
        id=conversation.uuid,
        provider=conversation.provider,
        model=conversation.model,
        title=conversation.title,
        total_tokens_used=conversation.total_tokens_used,
        total_cost=conversation.total_cost,
        message_count=len(message_responses),
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=message_responses,
    )


@router.get(
    "/conversations/{conversation_id}/last-message",
    response_model=MessageResponse | None,
    dependencies=[Depends(CONVERSATION_READ.require_for_object(CONVERSATION, get_conversation_record))],
)
async def get_last_conversation_message(
    conversation: Conversation = Depends(get_conversation_record),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> MessageResponse | None:
    msg = await service.get_last_conversation_message(
        session=session,
        conversation_id=cast(int, conversation.id),
    )
    if msg is None:
        return None

    return _message_response(msg)
