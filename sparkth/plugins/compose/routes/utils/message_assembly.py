"""Building the message list a request sends to the provider.

Three sources feed it: the conversation's stored history, the documents attached to the conversation, and
the turns the request itself carried. The request's turns replace their stored copies because storage
flattens content blocks to text. The attached documents are never stored with the history, so they are
listed every turn.
"""

from collections.abc import Sequence
from typing import Any

from sparkth.lib.documents import Document
from sparkth.plugins.compose.constants import ATTACHED_DOCUMENTS_HEADING, CONVERSATION_CONTEXT_TAG
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.schemas import ConversationTurnRequest


def _create_attached_documents_turn(documents: Sequence[Document]) -> dict[str, Any]:
    """Create the turn that lists the attached documents inside the context tags.

    - A document with a source is listed with it in parentheses after its name.

    Args:
        documents: The documents to list.

    Returns:
        The user turn holding the listing.
    """
    listed = "\n".join(
        f"- {document.id}: {document.name}" + (f" ({document.source})" if document.source else "")
        for document in documents
    )
    content = f"<{CONVERSATION_CONTEXT_TAG}>\n{ATTACHED_DOCUMENTS_HEADING}\n{listed}\n</{CONVERSATION_CONTEXT_TAG}>"
    return {"role": "user", "content": content}


def assemble_provider_messages(
    request: ConversationTurnRequest,
    db_messages: list[Message],
    listed_documents: Sequence[Document],
) -> list[dict[str, Any]]:
    """Assemble the messages the provider is sent.

    - The attached documents are listed by id, name and source before the request's turns, when there are any.

    Args:
        request: The turn request, whose messages replace their stored copies.
        db_messages: The conversation's stored messages, ending with the stored copies of the request's turns.
        listed_documents: The documents attached to the conversation, ready or not but not deleted.

    Returns:
        The stored history, the documents listing and the request's turns, in that order.
    """
    current_count = len(request.messages)
    history: list[dict[str, Any]] = (
        [{"role": m.role, "content": m.content} for m in db_messages[:-current_count]]
        if len(db_messages) > current_count
        else []
    )
    current = [{"role": message.role, "content": message.content} for message in request.messages]
    listing = [_create_attached_documents_turn(listed_documents)] if listed_documents else []
    return history + listing + current
