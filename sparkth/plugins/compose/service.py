import json
from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.analytics import as_utc, emit_documents_detached
from sparkth.plugins.compose.exceptions import ConversationNotFound, DocumentNotFound, StudioContextRefused
from sparkth.plugins.compose.messages import text_of
from sparkth.plugins.compose.models import Conversation, ConversationAttachment, Message
from sparkth.plugins.compose.schemas import ChatMessage
from sparkth.plugins.compose.types import AttachOutcome, ConversationDocuments, StudioPlacement

logger = get_logger(__name__)


def _place_in_studio(conversation: Conversation, placement: StudioPlacement) -> None:
    """Record on ``conversation`` where in Studio its latest turn was sent from.

    A conversation stays with the site and the course it was first held at. The page, the open
    block and the selection follow each turn that names a course.

    Args:
        conversation: The conversation the turn goes into.
        placement: The site of the turn's Studio session, and the course and page the turn names.

    Raises:
        StudioContextRefused: The conversation is held at another site, or is about another course.
    """
    if conversation.studio_site_id not in (None, placement.site_id):
        raise StudioContextRefused(_("This conversation belongs to another Open edX site."))
    conversation.studio_site_id = placement.site_id
    context = placement.context
    if context is None:
        return
    if conversation.studio_course_key not in (None, context.course_key):
        raise StudioContextRefused(
            _("This conversation is about another course. Start a new conversation for this course.")
        )
    conversation.studio_course_key = context.course_key
    conversation.studio_context = context.model_dump(mode="json", exclude={"site_id", "course_key"})


class ComposeService:
    async def create_conversation(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        llm_config_id: int | None,
        provider: str,
        model: str,
        title: str | None = None,
        studio: StudioPlacement | None = None,
    ) -> Conversation:
        """Create a conversation owned by ``user_id`` and commit it.

        Args:
            session: The database session to write through.
            user_id: The id of the user who owns the conversation.
            llm_config_id: The id of the AI key the conversation runs on, if any.
            provider: The AI provider that answers.
            model: The model that answers.
            title: The conversation's first title, if any.
            studio: Where in Open edX Studio the conversation is held, or ``None`` when it is not held there.

        Returns:
            The stored conversation.
        """
        conversation = Conversation(
            user_id=user_id,
            llm_config_id=llm_config_id,
            provider=provider,
            model=model,
            title=title,
        )
        if studio is not None:
            _place_in_studio(conversation, studio)

        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)

        logger.info("Created conversation %s for user %s", conversation.id, user_id)
        return conversation

    async def get_or_create_conversation(
        self,
        session: AsyncSession,
        *,
        conversation_uuid: UUID | None,
        user_id: int,
        llm_config_id: int | None,
        provider: str,
        model: str,
        title: str | None = None,
        studio: StudioPlacement | None = None,
    ) -> tuple[Conversation, bool]:
        """Resolve the conversation a request names, or start one owned by ``user_id`` when it names none.

        ``user_id`` and ``title`` are used only when starting one. A named conversation is resolved
        whoever owns it: whether the caller may write to it is decided before this is called.
        With ``studio``, the conversation records where in Open edX Studio the turn was sent from.

        Returns:
            The conversation, and whether this call started it. Callers that do first-turn work —
            scheduling title generation, say — read the flag rather than re-deriving the rule from
            the uuid, which would put the same decision in two places.

        Raises:
            ConversationNotFound: no conversation has the uuid. Never resolved by starting a fresh
                one, which would strand the conversation the client meant to continue.
            StudioContextRefused: the named conversation is held at another site, or is about
                another course, than ``studio`` names.
        """
        if conversation_uuid is None:
            conversation = await self.create_conversation(
                session,
                user_id=user_id,
                llm_config_id=llm_config_id,
                provider=provider,
                model=model,
                title=title,
                studio=studio,
            )
            return conversation, True

        existing = await self.get_conversation(session, conversation_uuid)
        if studio is not None:
            _place_in_studio(existing, studio)
            session.add(existing)
            await session.commit()
        return existing, False

    async def get_conversation_by_uuid(self, session: AsyncSession, uuid: UUID) -> Conversation | None:
        """Return the conversation with this uuid whoever owns it, or ``None`` when there is none."""
        result = await session.exec(select(Conversation).where(Conversation.uuid == uuid))
        return result.first()

    async def get_conversation(self, session: AsyncSession, conversation_uuid: UUID) -> Conversation:
        """Return the conversation with this uuid, whoever owns it.

        Raises:
            ConversationNotFound: no conversation has this uuid.
        """
        conversation = await self.get_conversation_by_uuid(session, conversation_uuid)
        if conversation is None:
            logger.warning("Conversation %s not found", conversation_uuid)
            raise ConversationNotFound(_("Conversation not found"))
        return conversation

    async def list_conversations(
        self,
        session: AsyncSession,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
        course_key: str | None = None,
        site_id: str | None = None,
    ) -> tuple[list[Conversation], int]:
        """List a user's conversations, newest first.

        Args:
            session: The database session to read through.
            user_id: The id of the user who owns the conversations.
            limit: The most conversations to return.
            offset: How many conversations to skip.
            course_key: Keep only the conversations about this Open edX course.
            site_id: With ``course_key``, keep only the conversations held at this Open edX site.
                A course key is unique only within its site.

        Returns:
            The page of conversations, and how many conversations match in all.
        """
        filters = [col(Conversation.user_id) == user_id]
        if course_key is not None:
            filters.append(col(Conversation.studio_course_key) == course_key)
            if site_id is not None:
                filters.append(col(Conversation.studio_site_id) == site_id)
        count_statement = select(func.count(col(Conversation.id))).where(*filters)
        total = (await session.exec(count_statement)).one()

        statement = (
            select(Conversation)
            .where(*filters)
            .order_by(col(Conversation.created_at).desc())
            .offset(offset)
            .limit(limit)
        )
        result = await session.exec(statement)
        conversations = list(result.all())

        return conversations, total

    async def add_message(
        self,
        session: AsyncSession,
        conversation_id: int,
        role: str,
        content: str,
        tokens_used: int | None = None,
        cost: float | None = None,
        metadata: dict[str, Any] | None = None,
        is_error: bool = False,
        change_set: list[dict[str, Any]] | None = None,
        change_snapshots: dict[str, Any] | None = None,
    ) -> Message:
        """Store a message in a conversation and commit it.

        Args:
            session: The database session to write through.
            conversation_id: The row id of the conversation.
            role: Who wrote the message.
            content: The message's text.
            tokens_used: The tokens the message cost, added to the conversation's total.
            cost: What the message cost, added to the conversation's total.
            metadata: What the reply keeps besides its text, such as its tool calls and its plan.
            is_error: Whether the message is an error shown to the author.
            change_set: Every course block the turn changed, for a turn sent from an Open edX
                Studio page; ``None`` for any other turn.
            change_snapshots: What the plugin that made those changes keeps about them, never sent to a
                client; ``None`` when it keeps nothing.

        Returns:
            The stored message.
        """
        metadata_json = json.dumps(metadata) if metadata else None

        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            tokens_used=tokens_used,
            cost=cost,
            model_metadata=metadata_json,
            is_error=is_error,
            change_set=change_set,
            change_snapshots=change_snapshots,
        )

        session.add(message)

        if tokens_used or cost:
            statement = select(Conversation).where(Conversation.id == conversation_id)
            result = await session.exec(statement)
            conversation = result.first()

            if conversation:
                if tokens_used:
                    conversation.total_tokens_used += tokens_used
                if cost:
                    conversation.total_cost += cost
                session.add(conversation)

        await session.commit()
        await session.refresh(message)

        return message

    async def get_conversation_messages(
        self,
        session: AsyncSession,
        conversation_id: int,
        limit: int | None = None,
        offset: int | None = None,
        exclude_errors: bool = True,
    ) -> list[Message]:
        """
        Return conversation messages, optionally excluding error messages.
        """
        statement = (
            select(Message).where(Message.conversation_id == conversation_id).order_by(col(Message.created_at).asc())
        )

        if exclude_errors:
            statement = statement.where(Message.is_error == False)  # noqa: E712

        if limit is not None:
            statement = statement.limit(limit)

        if offset is not None:
            statement = statement.offset(offset)

        result = await session.exec(statement)
        return list(result.all())

    async def get_last_conversation_message(
        self,
        session: AsyncSession,
        conversation_id: int,
    ) -> Message | None:
        """Return the most recently created message for a conversation, or None."""
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(col(Message.created_at).desc())
            .limit(1)
        )
        result = await session.exec(statement)
        return result.first()

    async def update_conversation_title(
        self,
        session: AsyncSession,
        conversation_id: int,
        user_id: int,
        title: str,
    ) -> None:
        statement = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
        result = await session.exec(statement)
        conversation = result.first()
        if conversation:
            conversation.title = title
            session.add(conversation)
            await session.commit()
        else:
            logger.warning("Conversation %s not found for title update", conversation_id)

    async def attach_document(
        self,
        session: AsyncSession,
        conversation_id: int,
        document_id: int,
    ) -> tuple[ConversationAttachment, bool]:
        """Attach a document to a conversation (upsert-safe).

        Returns:
            The attachment, and whether this call created it. A caller that records
            attaching as an action needs the flag: this method is upsert-safe, so a
            repeat returns the existing row and nothing happened.
        """
        # Check if already exists
        stmt = select(ConversationAttachment).where(
            ConversationAttachment.conversation_id == conversation_id,
            ConversationAttachment.document_id == document_id,
        )
        result = await session.exec(stmt)
        existing = result.first()
        if existing is not None:
            logger.info(
                "Document %s already attached to conversation %s",
                document_id,
                conversation_id,
            )
            return existing, False

        # Try to insert new
        attachment = ConversationAttachment(
            conversation_id=conversation_id,
            document_id=document_id,
        )
        session.add(attachment)
        try:
            await session.flush()
            await session.commit()
            await session.refresh(attachment)
            logger.info(
                "Document %s attached to conversation %s",
                document_id,
                conversation_id,
            )
            return attachment, True
        except IntegrityError:
            # Race condition — another process inserted between our check and insert
            await session.rollback()
            # Query again to get the existing row
            result = await session.exec(stmt)
            existing = result.first()
            if existing is None:
                logger.error(
                    "IntegrityError but row not found after rollback for conversation_id=%s, document_id=%s",
                    conversation_id,
                    document_id,
                )
                raise
            # Another request won the race, so this call did not create it.
            return existing, False

    async def detach_document(
        self,
        session: AsyncSession,
        conversation_id: int,
        document_id: int,
    ) -> datetime | None:
        """Detach a document from a conversation.

        Returns:
            When the removed attachment was attached, or ``None`` if there was nothing to
            remove. The row is gone afterwards, so a caller that wants to know how long
            the document had been in play can only learn it here.
        """
        stmt = select(ConversationAttachment).where(
            ConversationAttachment.conversation_id == conversation_id,
            ConversationAttachment.document_id == document_id,
        )
        result = await session.exec(stmt)
        attachment = result.first()
        if attachment is None:
            return None
        attached_at = attachment.attached_at
        await session.delete(attachment)
        await session.commit()
        logger.info(
            "Document %s detached from conversation %s",
            document_id,
            conversation_id,
        )
        return attached_at

    async def require_owned_document(
        self,
        session: AsyncSession,
        document_id: int,
        user_id: int,
    ) -> Document:
        """Return the document if ``user_id`` owns it and it is not deleted.

        Raises:
            DocumentNotFound: no such document, it is deleted, or it belongs to someone else.
        """
        stmt = select(Document).where(
            Document.id == document_id,
            Document.user_id == user_id,
            Document.is_deleted == False,  # noqa: E712
        )
        result = await session.exec(stmt)
        document = result.first()
        if document is None:
            logger.warning("Document %s not found for user %s", document_id, user_id)
            raise DocumentNotFound(_("Document not found or not accessible"))
        return document

    async def attach_owned_documents(
        self,
        session: AsyncSession,
        conversation_id: int,
        document_ids: list[int],
        user_id: int,
    ) -> AttachOutcome:
        """Attach the documents the user owns, skipping and logging the ids they do not.

        A request names ids, so it can name one belonging to someone else. Skipping keeps the
        rest of a legitimate request working; a bulk lookup keeps it to one query.

        Returns:
            What actually happened: the attachments this call created, and how many distinct
            ids were asked for against how many were dropped. Both counts are over distinct ids,
            so a repeated id cannot make the two disagree. The instructor is told none of
            this, so the caller is the only place it can be recorded.
        """
        owned_result = await session.exec(
            select(Document.id).where(
                col(Document.id).in_(document_ids),
                Document.user_id == user_id,
                Document.is_deleted == False,  # noqa: E712
            )
        )
        owned_ids = {document_id for document_id in owned_result.all() if document_id is not None}
        requested = set(document_ids)
        skipped = requested - owned_ids
        if skipped:
            logger.warning("Skipped %d unowned/deleted document IDs for user %s: %s", len(skipped), user_id, skipped)
        created: list[ConversationAttachment] = []
        for document_id in owned_ids:
            attachment, was_created = await self.attach_document(session, conversation_id, document_id)
            if was_created:
                created.append(attachment)
        return AttachOutcome(
            created=created,
            requested_count=len(requested),
            skipped_count=len(skipped),
        )

    async def add_incoming_messages(
        self,
        session: AsyncSession,
        conversation_id: int,
        messages: list[ChatMessage],
    ) -> list[Message]:
        """Store the turns a request carries, so reopening the conversation shows them.

        Returns the stored rows. This is the only place a request's content blocks are
        flattened into message text, so a caller that needs to measure what was stored —
        analytics does — reads it from here rather than re-deriving it from the request
        and drifting from this flattening.
        """
        stored: list[Message] = []
        for message in messages:
            stored.append(
                await self.add_message(
                    session=session,
                    conversation_id=conversation_id,
                    role=message.role,
                    # A turn of attachments alone still needs a body, or the transcript shows a blank.
                    content=text_of(message) or "[Document attachment]",
                )
            )
        return stored

    async def record_error_message(
        self,
        session: AsyncSession,
        conversation_uuid: UUID | None,
        message: str,
    ) -> None:
        """Store an assistant error against an existing conversation, so a reload still shows it.

        The conversation is found by uuid alone, whoever owns it. Does nothing without a
        conversation: the failure can predate one, and creating a conversation to hold an error
        would leave the user a thread containing only that error.
        A database failure here is swallowed — an error is already on its way to the user, and
        raising would replace it with a less useful one.
        """
        if conversation_uuid is None:
            return
        try:
            conversation = await self.get_conversation_by_uuid(session, conversation_uuid)
            if conversation and conversation.id is not None:
                await self.add_message(
                    session=session,
                    conversation_id=conversation.id,
                    role="assistant",
                    content=message,
                    is_error=True,
                )
        except SQLAlchemyError:
            logger.exception("Failed to record error message for conversation %s", conversation_uuid)

    async def list_conversation_attachments(
        self,
        session: AsyncSession,
        conversation_id: int,
    ) -> ConversationDocuments:
        """List the documents attached to a conversation, split by whether chat can use them.

        Chat can only work from READY documents, but the ones it cannot use are the more
        interesting half: an instructor whose document is still ingesting gets a reply that
        ignores it, with nothing to say why. Filtering them out inside the query threw that
        away before any caller could see it, so the split is returned instead of applied.
        """
        stmt = (
            select(Document)
            .join(
                ConversationAttachment,
                ConversationAttachment.document_id == Document.id,  # type: ignore[arg-type]
            )
            .where(ConversationAttachment.conversation_id == conversation_id)
        )
        result = await session.exec(stmt)
        ready: list[Document] = []
        unusable: list[Document] = []
        for document in result.all():
            if document.status == DocumentStatus.READY and not document.is_deleted:
                ready.append(document)
            else:
                unusable.append(document)
        return ConversationDocuments(ready=ready, unusable=unusable)


async def detach_deleted_document(session: AsyncSession, document: Document) -> None:
    """Clear a deleted document out of every conversation that had it attached."""
    stmt = (
        select(ConversationAttachment, Conversation.uuid)
        .join(Conversation, col(ConversationAttachment.conversation_id) == col(Conversation.id))
        .where(ConversationAttachment.document_id == document.id)
    )
    rows = (await session.exec(stmt)).all()
    if not rows:
        return

    removed_at = datetime.now(timezone.utc)
    detachments = [
        (str(conversation_uuid), max(int((removed_at - as_utc(attachment.attached_at)).total_seconds()), 0))
        for attachment, conversation_uuid in rows
    ]
    for attachment, _uuid in rows:
        await session.delete(attachment)
    await session.flush()

    logger.info("Document %s detached from %s conversation(s) on deletion", document.id, len(rows))
    await emit_documents_detached(
        detachments,
        document_id=cast(int, document.id),
        actor_id=str(document.user_id),
        occurred_at=removed_at,
    )


def get_compose_service() -> ComposeService:
    """Dependency to get compose service."""
    return ComposeService()
