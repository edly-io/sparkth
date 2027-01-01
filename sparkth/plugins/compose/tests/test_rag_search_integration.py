"""Integration tests for the attached documents in a turn: a step of the rag agent
searches them, and only the caller's own documents a request names are attached."""

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.rag import SectionRef
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import ScriptedChatModel
from sparkth.plugins.compose.constants import REPORT_STEP_OUTCOME_CALLBACK_NAME
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.models import Conversation, ConversationAttachment, Message
from sparkth.plugins.compose.tests.helpers import (
    answering_model,
    build_conversation_turn_url,
    finished_step,
    planning,
    seed_biology_document,
    stored_messages,
)
from sparkth.plugins.compose.types import ConversationDocuments
from sparkth.rag.models import DocumentChunk, DocumentChunkLink

# The id of the seeded Biology.pdf.
BIOLOGY_ID = 10
# The headings of the only section Biology.pdf has.
NUCLEUS = {"chapter": "Cells", "section": "Nucleus"}
# The rag agent's reply to a search that found sections.
SENTENCE = "I found the relevant sections in your documents."
# The context documents saved with a reply when the Nucleus section is in the context.
NUCLEUS_CONTEXT = [{"document_id": BIOLOGY_ID, "name": "Biology.pdf", "sections": [{**NUCLEUS, "subsection": None}]}]


class _SeededData:
    def __init__(self, conv_id: int, conv_uuid: str, llm_config_id: int) -> None:
        self.conv_id = conv_id
        self.conv_uuid = conv_uuid
        self.llm_config_id = llm_config_id


async def _seed(session: AsyncSession, user_id: int) -> _SeededData:
    settings = get_settings()
    enc = get_encryption_service(settings.ENCRYPTION_KEY)
    llm_config = LLMConfig(
        user_id=user_id,
        name="test-cfg",
        provider="openai",
        model="gpt-4o",
        encrypted_key=enc.encrypt("sk-test"),
        masked_key="sk-***",
        is_active=True,
    )
    session.add(llm_config)
    await session.flush()
    llm_config_id = llm_config.id or 0  # capture before expiry

    conv = Conversation(
        user_id=user_id,
        provider="openai",
        model="gpt-4o",
        llm_config_id=llm_config_id,
    )
    session.add(conv)
    await session.flush()
    conv_id = conv.id or 0  # capture before expiry
    conv_uuid = str(conv.uuid)
    await session.commit()
    return _SeededData(conv_id=conv_id, conv_uuid=conv_uuid, llm_config_id=llm_config_id)


# Helpers for document seeding


async def _seed_document(session: AsyncSession, user_id: int, name: str = "test.pdf") -> int:
    document = Document(user_id=user_id, name=name, status=DocumentStatus.READY)
    session.add(document)
    await session.flush()
    document_id = cast(int, document.id)
    await session.commit()
    return document_id


def _mock_attachment(document_id: int = 1) -> MagicMock:
    """A stand-in for ConversationAttachment with the fields the route reads."""
    attachment = MagicMock()
    attachment.document_id = document_id
    attachment.attached_at = datetime.now(timezone.utc)
    return attachment


def _base_patches() -> tuple[Any, ...]:
    """Return the common patch stack shared by ownership-check tests."""
    return (
        patch("sparkth.plugins.compose.service.ComposeService.list_conversation_attachments", new_callable=AsyncMock),
        patch(
            "sparkth.plugins.compose.service.ComposeService.attach_document",
            new_callable=AsyncMock,
            # Shaped like the real return: the attachment plus whether this call created
            # it, with a real attached_at, which is what times the analytics event.
            return_value=(_mock_attachment(), True),
        ),
        patch("sparkth.plugins.compose.service.ComposeService.add_message", new_callable=AsyncMock),
        patch("sparkth.plugins.compose.service.ComposeService.get_conversation_messages", new_callable=AsyncMock),
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider"),
    )


def _configure_base_mocks(
    mock_list: AsyncMock,
    mock_add_msg: AsyncMock,
    mock_get_msgs: AsyncMock,
    mock_get_provider: MagicMock,
) -> None:
    mock_list.return_value = ConversationDocuments(ready=[], unusable=[])
    mock_get_msgs.return_value = []
    mock_msg = MagicMock()
    mock_msg.id = 99
    mock_msg.created_at = datetime.now(timezone.utc)
    mock_add_msg.return_value = mock_msg

    mock_provider = MagicMock()
    mock_provider.system_prompt = ""
    mock_provider.create_llm.return_value = answering_model("OK.", total_tokens=10)
    mock_get_provider.return_value = mock_provider


def _create_selecting_reply(document_id: int, *sections: dict[str, str]) -> AIMessage:
    """Create a rag reply that selects sections of one document.

    Args:
        document_id: The document the sections belong to.
        sections: The headings of each section. Leave them out for a search that found nothing.

    Returns:
        The reply.
    """
    selection = {"documents": [{"document_id": document_id, "sections": list(sections)}]}
    return AIMessage("", tool_calls=[{"name": "select_document_sections", "args": selection, "id": "select"}])


def _create_failed_reply(reply: str) -> AIMessage:
    """Create a rag reply that reports its step failed.

    Args:
        reply: What the author reads.

    Returns:
        The reply.
    """
    report = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": "failed"}, "id": "callback"}
    return AIMessage(reply, tool_calls=[report])


@pytest.fixture
async def rag_conversation(session: AsyncSession, current_user: User) -> _SeededData:
    """Create a conversation with a ready Biology.pdf attached, which has one Nucleus chunk.

    Args:
        session: The database session to write through.
        current_user: The user who owns the conversation and the document.

    Returns:
        The conversation and its AI key.
    """
    user_id = current_user.id or 1
    seeded = await _seed(session, user_id)
    await seed_biology_document(session, user_id, [(SectionRef.model_validate(NUCLEUS), "DNA.")])
    session.add(ConversationAttachment(conversation_id=seeded.conv_id, document_id=BIOLOGY_ID))
    await session.commit()
    return seeded


async def _post_rag_turn(
    seeded: _SeededData,
    rag_replies: Sequence[AIMessage],
    client: AsyncClient,
    session: AsyncSession,
    *,
    stream: bool = True,
) -> Message:
    """Post a turn that the planner hands to the rag agent, whose model gives the scripted replies.

    Args:
        seeded: The conversation and its AI key.
        rag_replies: The replies of the rag agent's model, in order.
        client: The client to post with.
        session: The database session to read the saved reply through.
        stream: Whether the reply is streamed.

    Returns:
        The saved assistant message, the only one of the turn.
    """
    provider = MagicMock(model="gpt-4o", provider_name="openai")
    provider.create_llm.return_value = ScriptedChatModel(messages=iter(rag_replies), disable_streaming=True)
    to_rag = AIMessage("", tool_calls=[{"name": "rag", "args": {"request": "Find the nucleus."}, "id": "rag"}])

    with patch("sparkth.plugins.compose.routes.utils.turn.get_provider", side_effect=planning(provider, to_rag)):
        response = await client.post(
            build_conversation_turn_url(seeded.conv_uuid),
            json={
                "llm_config_id": seeded.llm_config_id,
                "messages": [{"role": "user", "content": "What does the nucleus hold?"}],
                "stream": stream,
            },
        )
    # A streamed turn records its analytics after the stream closes.
    await join_live_tasks()

    assert response.status_code == 200
    [reply] = [message for message in await stored_messages(session, seeded.conv_uuid) if message.role == "assistant"]
    return reply


async def _get_event_payloads(event_type: str, analytics_session: SQLAlchemyAsyncSession) -> list[dict[str, Any]]:
    """Get the payloads of the recorded analytics events of one type.

    Args:
        event_type: The type of the events.
        analytics_session: The session of the analytics database.

    Returns:
        One payload for each event.
    """
    query = sa_select(raw_events).where(raw_events.c.event_type == event_type)
    rows = (await analytics_session.execute(query)).mappings().all()
    return [row["payload"] for row in rows]


class TestARagStep:
    @pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
    async def test_the_reply_lists_the_sections_the_rag_agent_selected(
        self,
        stream: bool,
        client: AsyncClient,
        session: AsyncSession,
        analytics_session: SQLAlchemyAsyncSession,
        rag_conversation: _SeededData,
    ) -> None:
        reply = await _post_rag_turn(
            rag_conversation,
            [_create_selecting_reply(BIOLOGY_ID, NUCLEUS), finished_step(SENTENCE)],
            client,
            session,
            stream=stream,
        )

        metadata = json.loads(reply.model_metadata or "{}")
        assert reply.content == SENTENCE
        assert metadata["context_documents"] == NUCLEUS_CONTEXT
        [search] = await _get_event_payloads("compose.rag_search_completed", analytics_session)
        assert (search["result"], search["chunks_found"], search["document_count"]) == ("found", 1, 1)
        [served] = await _get_event_payloads("compose.turn_served", analytics_session)
        assert served["rag_used"] is True
        if stream:
            assert {"name": "select_document_sections", "status": "done"} in metadata["tool_calls"]

    @pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
    async def test_a_search_that_finds_nothing_is_recorded_as_empty(
        self,
        stream: bool,
        client: AsyncClient,
        session: AsyncSession,
        analytics_session: SQLAlchemyAsyncSession,
        rag_conversation: _SeededData,
    ) -> None:
        sentence = "I couldn't find anything about plants in your documents."

        reply = await _post_rag_turn(
            rag_conversation,
            [_create_selecting_reply(BIOLOGY_ID), finished_step(sentence)],
            client,
            session,
            stream=stream,
        )

        metadata = json.loads(reply.model_metadata or "{}")
        assert reply.content == sentence
        assert not reply.is_error
        assert "context_documents" not in metadata
        [search] = await _get_event_payloads("compose.rag_search_completed", analytics_session)
        assert (search["result"], search["chunks_found"], search["document_count"]) == ("empty", 0, 1)
        [served] = await _get_event_payloads("compose.turn_served", analytics_session)
        assert served["rag_used"] is True
        if stream:
            assert {"name": "select_document_sections", "status": "done"} in metadata["tool_calls"]

    async def test_a_document_that_cannot_be_read_does_not_stop_the_others(
        self,
        client: AsyncClient,
        current_user: User,
        session: AsyncSession,
        rag_conversation: _SeededData,
    ) -> None:
        notes = Document(user_id=current_user.id or 1, name="Notes.pdf", status=DocumentStatus.PROCESSING)
        session.add(notes)
        await session.flush()
        notes_id = cast(int, notes.id)
        # Notes.pdf has the section that is selected, so only its status keeps the section out.
        session.add(DocumentChunk(id=2, source_name="Notes.pdf", content="Leaves.", chapter="Plants"))
        session.add(DocumentChunkLink(document_id=notes_id, chunk_id=2))
        session.add(ConversationAttachment(conversation_id=rag_conversation.conv_id, document_id=notes_id))
        await session.commit()
        selection = {
            "documents": [
                {"document_id": BIOLOGY_ID, "sections": [NUCLEUS]},
                {"document_id": notes_id, "sections": [{"chapter": "Plants"}]},
            ]
        }
        select_both = AIMessage("", tool_calls=[{"name": "select_document_sections", "args": selection, "id": "s"}])
        sentence = "I found the relevant sections in Biology.pdf, but Notes.pdf is still processing."

        reply = await _post_rag_turn(rag_conversation, [select_both, finished_step(sentence)], client, session)

        assert reply.content == sentence
        assert not reply.is_error
        assert json.loads(reply.model_metadata or "{}")["context_documents"] == NUCLEUS_CONTEXT

    @pytest.mark.parametrize(
        "replies_before_failing",
        [[], [_create_selecting_reply(BIOLOGY_ID, NUCLEUS)]],
        ids=["nothing_selected", "sections_selected"],
    )
    async def test_a_failed_search_saves_rags_reply_and_records_no_search(
        self,
        replies_before_failing: list[AIMessage],
        client: AsyncClient,
        session: AsyncSession,
        analytics_session: SQLAlchemyAsyncSession,
        rag_conversation: _SeededData,
    ) -> None:
        sentence = "Something went wrong while searching your documents."

        reply = await _post_rag_turn(
            rag_conversation, [*replies_before_failing, _create_failed_reply(sentence)], client, session
        )

        assert reply.content == sentence
        assert not reply.is_error
        assert "context_documents" not in json.loads(reply.model_metadata or "{}")
        assert await _get_event_payloads("compose.rag_search_completed", analytics_session) == []
        [served] = await _get_event_payloads("compose.turn_served", analytics_session)
        assert served["rag_used"] is False

    async def test_a_selection_corrected_after_a_failure_finishes_the_step(
        self,
        client: AsyncClient,
        session: AsyncSession,
        analytics_session: SQLAlchemyAsyncSession,
        rag_conversation: _SeededData,
    ) -> None:
        reply = await _post_rag_turn(
            rag_conversation,
            [
                _create_selecting_reply(BIOLOGY_ID, {"chapter": "Plants"}),
                _create_selecting_reply(BIOLOGY_ID, NUCLEUS),
                finished_step(SENTENCE),
            ],
            client,
            session,
        )

        metadata = json.loads(reply.model_metadata or "{}")
        assert reply.content == SENTENCE
        assert not reply.is_error
        assert metadata["context_documents"] == NUCLEUS_CONTEXT
        statuses = [call["status"] for call in metadata["tool_calls"] if call["name"] == "select_document_sections"]
        assert statuses == ["failed", "done"]
        assert len(await _get_event_payloads("compose.rag_search_completed", analytics_session)) == 1


class TestDocumentIdsOwnershipCheck:
    """Which of the document ids a turn names are attached.

    Verifies: all-owned IDs are each attached, mixed owned/unowned only attaches
    owned and logs a warning, all-unowned attaches nothing and logs a warning
    without raising a 4xx.
    """

    @pytest.mark.asyncio
    async def test_all_owned_ids_are_attached(
        self,
        client: AsyncClient,
        current_user: User,
        session: AsyncSession,
    ) -> None:
        """document_ids all owned by the current user → attach_document called for each."""
        seed = await _seed(session, current_user.id or 1)
        document1_id = await _seed_document(session, current_user.id or 1, "doc1.pdf")
        document2_id = await _seed_document(session, current_user.id or 1, "doc2.pdf")

        with (
            patch(
                "sparkth.plugins.compose.service.ComposeService.list_conversation_attachments",
                new_callable=AsyncMock,
            ) as mock_list,
            patch(
                "sparkth.plugins.compose.service.ComposeService.attach_document",
                new_callable=AsyncMock,
                return_value=(_mock_attachment(), True),
            ) as mock_attach,
            patch(
                "sparkth.plugins.compose.service.ComposeService.add_message",
                new_callable=AsyncMock,
            ) as mock_add_msg,
            patch(
                "sparkth.plugins.compose.service.ComposeService.get_conversation_messages",
                new_callable=AsyncMock,
            ) as mock_get_msgs,
            patch("sparkth.plugins.compose.routes.utils.turn.get_provider") as mock_get_provider,
        ):
            _configure_base_mocks(mock_list, mock_add_msg, mock_get_msgs, mock_get_provider)

            response = await client.post(
                build_conversation_turn_url(seed.conv_uuid),
                json={
                    "llm_config_id": seed.llm_config_id,
                    "messages": [{"role": "user", "content": "Hello"}],
                    "stream": False,
                    "document_ids": [document1_id, document2_id],
                },
            )

        assert response.status_code == 200
        attached_ids = {call.args[2] for call in mock_attach.call_args_list}
        assert attached_ids == {document1_id, document2_id}

    @pytest.mark.asyncio
    async def test_mixed_owned_unowned_attaches_only_owned(
        self,
        client: AsyncClient,
        current_user: User,
        session: AsyncSession,
    ) -> None:
        """Owned ID is attached; non-existent ID is skipped — no 4xx, no attach for bad ID."""
        seed = await _seed(session, current_user.id or 1)
        owned_id = await _seed_document(session, current_user.id or 1, "owned.pdf")
        unowned_id = 9999  # does not exist in the DB

        with (
            patch(
                "sparkth.plugins.compose.service.ComposeService.list_conversation_attachments",
                new_callable=AsyncMock,
            ) as mock_list,
            patch(
                "sparkth.plugins.compose.service.ComposeService.attach_document",
                new_callable=AsyncMock,
                return_value=(_mock_attachment(), True),
            ) as mock_attach,
            patch(
                "sparkth.plugins.compose.service.ComposeService.add_message",
                new_callable=AsyncMock,
            ) as mock_add_msg,
            patch(
                "sparkth.plugins.compose.service.ComposeService.get_conversation_messages",
                new_callable=AsyncMock,
            ) as mock_get_msgs,
            patch("sparkth.plugins.compose.routes.utils.turn.get_provider") as mock_get_provider,
        ):
            _configure_base_mocks(mock_list, mock_add_msg, mock_get_msgs, mock_get_provider)

            response = await client.post(
                build_conversation_turn_url(seed.conv_uuid),
                json={
                    "llm_config_id": seed.llm_config_id,
                    "messages": [{"role": "user", "content": "Hello"}],
                    "stream": False,
                    "document_ids": [owned_id, unowned_id],
                },
            )

        assert response.status_code == 200
        attached_ids = {call.args[2] for call in mock_attach.call_args_list}
        assert attached_ids == {owned_id}
        assert unowned_id not in attached_ids

    @pytest.mark.asyncio
    async def test_all_unowned_ids_no_attach_no_error(
        self,
        client: AsyncClient,
        current_user: User,
        session: AsyncSession,
    ) -> None:
        """All non-existent document_ids: no attach calls, 200 returned (not 4xx)."""
        seed = await _seed(session, current_user.id or 1)

        with (
            patch(
                "sparkth.plugins.compose.service.ComposeService.list_conversation_attachments",
                new_callable=AsyncMock,
            ) as mock_list,
            patch(
                "sparkth.plugins.compose.service.ComposeService.attach_document",
                new_callable=AsyncMock,
                return_value=(_mock_attachment(), True),
            ) as mock_attach,
            patch(
                "sparkth.plugins.compose.service.ComposeService.add_message",
                new_callable=AsyncMock,
            ) as mock_add_msg,
            patch(
                "sparkth.plugins.compose.service.ComposeService.get_conversation_messages",
                new_callable=AsyncMock,
            ) as mock_get_msgs,
            patch("sparkth.plugins.compose.routes.utils.turn.get_provider") as mock_get_provider,
        ):
            _configure_base_mocks(mock_list, mock_add_msg, mock_get_msgs, mock_get_provider)

            response = await client.post(
                build_conversation_turn_url(seed.conv_uuid),
                json={
                    "llm_config_id": seed.llm_config_id,
                    "messages": [{"role": "user", "content": "Hello"}],
                    "stream": False,
                    "document_ids": [9997, 9998],
                },
            )

        assert response.status_code == 200
        mock_attach.assert_not_called()
