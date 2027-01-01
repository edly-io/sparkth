"""The document sections a reply saves are in the context of the next message."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from pydantic import TypeAdapter
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.models import User
from sparkth.lib.rag import DocumentChunk, DocumentChunkLink, SectionRef
from sparkth.plugins.compose.context.documents.schemas import DocumentSections, SectionSelection
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.planner import PlannerSetup
from sparkth.plugins.compose.planner.types import NonStreamedReply, TurnRouting
from sparkth.plugins.compose.routes.utils import get_saved_value_or_none
from sparkth.plugins.compose.tests.helpers import (
    build_conversation_turn_url,
    seed_conversation,
    seed_llm_config,
    stored_messages,
)

NUCLEUS = SectionRef(chapter="Cells", section="Nucleus")
NUCLEUS_TEXT = "The nucleus holds the DNA."
SELECTION = SectionSelection(documents=[DocumentSections(document_id=10, sections=[NUCLEUS])])
CONTEXT_DOCUMENTS = TypeAdapter(list[DocumentSections])
SAVED_CONTEXT_DOCUMENTS = [{"document_id": 10, "name": "Biology.pdf", "sections": [NUCLEUS.model_dump()]}]


def _reply(metadata: dict[str, Any] | None, *, is_error: bool = False) -> Message:
    """Build a saved assistant message.

    Args:
        metadata: What the message saved besides its text, or None for nothing.
        is_error: Whether the message is an error message.

    Returns:
        The message.
    """
    return Message(
        conversation_id=1,
        role="assistant",
        content="Here is the summary.",
        model_metadata=json.dumps(metadata) if metadata is not None else None,
        is_error=is_error,
    )


def test_the_latest_replys_sections_are_returned() -> None:
    """The sections come from the latest reply."""
    assert (
        get_saved_value_or_none(
            [_reply({}), _reply({"context_documents": SAVED_CONTEXT_DOCUMENTS})], "context_documents", CONTEXT_DOCUMENTS
        )
        == SELECTION.documents
    )


def test_an_error_message_is_skipped() -> None:
    """An error message is passed over for the reply before it."""
    messages = [_reply({"context_documents": SAVED_CONTEXT_DOCUMENTS}), _reply(None, is_error=True)]

    assert get_saved_value_or_none(messages, "context_documents", CONTEXT_DOCUMENTS) == SELECTION.documents


@pytest.mark.parametrize("metadata", [None, {}], ids=["no_metadata", "no_context_documents"])
def test_a_reply_that_saved_no_context_has_none(metadata: dict[str, Any] | None) -> None:
    """A latest reply with no saved context gives no sections, whatever earlier replies saved."""
    assert (
        get_saved_value_or_none(
            [_reply({"context_documents": SAVED_CONTEXT_DOCUMENTS}), _reply(metadata)],
            "context_documents",
            CONTEXT_DOCUMENTS,
        )
        is None
    )


def test_a_conversation_with_no_reply_has_none() -> None:
    """A conversation with no reply gives no sections."""
    assert get_saved_value_or_none([], "context_documents", CONTEXT_DOCUMENTS) is None


@pytest.mark.parametrize("stored", ["soon", [{"sections": []}]], ids=["not_a_list", "no_id"])
def test_a_saved_context_that_cant_be_read_has_none(stored: object) -> None:
    """A saved context in the wrong shape gives no sections."""
    messages = [_reply({"context_documents": stored})]

    assert get_saved_value_or_none(messages, "context_documents", CONTEXT_DOCUMENTS) is None


async def _add_the_nucleus_section(*args: object, planner_setup: PlannerSetup) -> NonStreamedReply:
    """Stand in for a turn whose document step selected the Nucleus section.

    Args:
        *args: The turn's other inputs, which are not used.
        planner_setup: The planner's inputs, whose context gets the section.

    Returns:
        The turn's reply.
    """
    await planner_setup.context.documents.add_selected_sections(SELECTION)
    return NonStreamedReply("Here is the summary.", {}, TurnRouting(), (), (), (), False)


async def test_sections_a_reply_drew_on_are_in_the_context_of_the_next_message(
    client: AsyncClient, current_user: User, session: AsyncSession
) -> None:
    """A reply saves the sections in its context, and the next message has their text in its context."""
    assert current_user.id is not None
    user_id = current_user.id
    config_id = await seed_llm_config(session, user_id)
    conversation_uuid = await seed_conversation(session, user_id)
    session.add(Document(id=10, user_id=user_id, name="Biology.pdf", status=DocumentStatus.READY))
    session.add(
        DocumentChunk(id=1, source_name="Biology.pdf", chapter="Cells", section="Nucleus", content=NUCLEUS_TEXT)
    )
    session.add(DocumentChunkLink(document_id=10, chunk_id=1))
    await session.commit()
    reply = NonStreamedReply("Here is the quiz.", {}, TurnRouting(), (), (), (), False)
    turn = AsyncMock()

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=MagicMock()),
        patch("sparkth.plugins.compose.routes.utils.turn.complete_turn", new=turn),
    ):
        for text, document_ids, side_effect in [
            ("Summarise the nucleus", [10], _add_the_nucleus_section),
            ("Make that a quiz", [], AsyncMock(return_value=reply)),
        ]:
            turn.side_effect = side_effect
            response = await client.post(
                build_conversation_turn_url(conversation_uuid),
                json={
                    "llm_config_id": config_id,
                    "messages": [{"role": "user", "content": text}],
                    "document_ids": document_ids,
                    "stream": False,
                },
            )
            assert response.status_code == 200

    _, first_reply, _, second_reply = await stored_messages(session, conversation_uuid)
    assert json.loads(first_reply.model_metadata or "{}")["context_documents"] == SAVED_CONTEXT_DOCUMENTS
    assert turn.await_args is not None
    assert NUCLEUS_TEXT in turn.await_args.kwargs["planner_setup"].context.format()
    assert json.loads(second_reply.model_metadata or "{}")["context_documents"] == SAVED_CONTEXT_DOCUMENTS
