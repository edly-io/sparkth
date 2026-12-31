from datetime import datetime, timezone
from typing import cast

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.analytics import AnalyticsEventBuffer
from sparkth.lib.auth import get_current_user
from sparkth.lib.db import get_async_session
from sparkth.lib.models import User
from sparkth.lib.permissions.scopes import USER
from sparkth.plugins.compose.analytics import ComposeDocumentAttached, ComposeDocumentDetached, as_utc
from sparkth.plugins.compose.models import Conversation
from sparkth.plugins.compose.permissions import CONVERSATION, CONVERSATION_READ, CONVERSATION_WRITE
from sparkth.plugins.compose.routes.dependencies import get_conversation, get_conversation_owner_id
from sparkth.plugins.compose.schemas import (
    AttachedDocumentResponse,
    ConversationAttachmentCreate,
    ConversationAttachmentResponse,
    UploadedFileResponse,
)
from sparkth.plugins.compose.service import ComposeService, get_compose_service
from sparkth.plugins.compose.uploaded_files import get_uploaded_files, remove_uploaded_file

router = APIRouter()


@router.get(
    "/conversations/{conversation_id}/attachments",
    response_model=list[AttachedDocumentResponse],
    dependencies=[Depends(CONVERSATION_READ.require_for_object(CONVERSATION, dependency=get_conversation))],
)
async def list_conversation_attachments(
    conversation: Conversation = Depends(get_conversation),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> list[AttachedDocumentResponse]:
    attachments = await service.list_conversation_attachments(
        session,
        conversation_id=cast(int, conversation.id),
    )
    # Only the usable half is listed, which is what this endpoint has always returned.
    return [
        AttachedDocumentResponse(
            id=cast(int, document.id),
            name=document.name,
            size=None,
            source=document.source,
        )
        for document in attachments.ready
    ]


@router.get(
    "/conversations/{conversation_id}/uploaded-files",
    response_model=list[UploadedFileResponse],
    dependencies=[Depends(CONVERSATION_READ.require_for_object(CONVERSATION, dependency=get_conversation))],
)
async def list_conversation_uploaded_files(
    conversation: Conversation = Depends(get_conversation),
) -> list[UploadedFileResponse]:
    uploaded_files = await get_uploaded_files(conversation.uuid)
    return [UploadedFileResponse(name=file.name, size=file.size) for file in uploaded_files]


@router.delete(
    "/conversations/{conversation_id}/uploaded-files/{file_name}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(CONVERSATION_WRITE.require_for_object(CONVERSATION, dependency=get_conversation))],
)
async def remove_conversation_uploaded_file(
    file_name: str,
    conversation: Conversation = Depends(get_conversation),
) -> None:
    await remove_uploaded_file(conversation.uuid, file_name)


@router.post(
    "/conversations/{conversation_id}/attachments",
    status_code=status.HTTP_201_CREATED,
    response_model=ConversationAttachmentResponse,
    dependencies=[Depends(CONVERSATION_WRITE.require_for_object(USER, dependency=get_conversation_owner_id))],
)
async def attach_document_to_conversation(
    body: ConversationAttachmentCreate,
    background_tasks: BackgroundTasks,
    conversation: Conversation = Depends(get_conversation),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> ConversationAttachmentResponse:
    document = await service.require_owned_document(session, body.document_id, conversation.user_id)
    attachment, was_created = await service.attach_document(
        session,
        conversation_id=cast(int, conversation.id),
        document_id=cast(int, document.id),
    )
    if was_created:
        # Attaching is upsert-safe, so a repeat returns the existing row and is not an action.
        event_buffer = AnalyticsEventBuffer()
        event_buffer.add(
            ComposeDocumentAttached(
                actor_id=str(current_user.id),
                conversation_id=str(conversation.uuid),
                document_id=cast(int, document.id),
                source="explicit",
            )
        )
        background_tasks.add_task(event_buffer.flush)
    return ConversationAttachmentResponse(
        id=cast(int, attachment.id),
        conversation_id=attachment.conversation_id,
        document_id=attachment.document_id,
        attached_at=attachment.attached_at,
    )


@router.delete(
    "/conversations/{conversation_id}/attachments/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(CONVERSATION_WRITE.require_for_object(CONVERSATION, dependency=get_conversation))],
)
async def detach_document_from_conversation(
    document_id: int,
    background_tasks: BackgroundTasks,
    conversation: Conversation = Depends(get_conversation),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
    service: ComposeService = Depends(get_compose_service),
) -> None:
    await service.require_owned_document(session, document_id, conversation.user_id)
    attached_at = await service.detach_document(
        session,
        conversation_id=cast(int, conversation.id),
        document_id=document_id,
    )
    if attached_at is not None:
        removed_at = datetime.now(timezone.utc)
        event_buffer = AnalyticsEventBuffer()
        event_buffer.add(
            ComposeDocumentDetached(
                actor_id=str(current_user.id),
                conversation_id=str(conversation.uuid),
                document_id=document_id,
                seconds_attached=max(int((removed_at - as_utc(attached_at)).total_seconds()), 0),
            )
        )
        background_tasks.add_task(event_buffer.flush)
