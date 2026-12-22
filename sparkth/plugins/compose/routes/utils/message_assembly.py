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


def _build_attached_documents_turn(documents: Sequence[Document]) -> dict[str, Any]:
    """One turn listing ``documents`` by id and name inside the context tags, for the planner and its agents to name
    them by."""
    listed = "\n".join(f"- {document.id}: {document.name}" for document in documents)
    content = f"<{CONVERSATION_CONTEXT_TAG}>\n{ATTACHED_DOCUMENTS_HEADING}\n{listed}\n</{CONVERSATION_CONTEXT_TAG}>"
    return {"role": "user", "content": content}


def assemble_provider_messages(
    request: ConversationTurnRequest,
    db_messages: list[Message],
    listed_documents: Sequence[Document],
) -> list[dict[str, Any]]:
    """Return the provider's messages.

    ``listed_documents`` are the documents attached to the conversation, ready or not but not deleted,
    listed by id and name before the request's turns when there are any.
    """
    current_count = len(request.messages)
    history: list[dict[str, Any]] = (
        [{"role": m.role, "content": m.content} for m in db_messages[:-current_count]]
        if len(db_messages) > current_count
        else []
    )
    current = [{"role": message.role, "content": message.content} for message in request.messages]
    listing = [_build_attached_documents_turn(listed_documents)] if listed_documents else []
    return history + listing + current
