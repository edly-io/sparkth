"""Which sections a conversation's saved replies carry into its next message."""

import json
from typing import Any

from sparkth.lib.rag import DocumentSections, SectionRef
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.routes.utils import get_recent_carried_document_sections


def _reply(chapter: str | None, *, is_error: bool = False) -> Message:
    """A saved reply that drew on ``chapter`` of document 10, or on nothing when it is None."""
    metadata: dict[str, Any] = {}
    if chapter is not None:
        metadata["loaded_sections"] = [{"document_id": 10, "sections": [{"chapter": chapter}]}]
    return Message(
        conversation_id=1, role="assistant", content="…", model_metadata=json.dumps(metadata), is_error=is_error
    )


def _chapters(carried: list[DocumentSections]) -> list[str | None]:
    return [section.chapter for document in carried for section in document.sections]


def test_the_latest_replies_that_drew_on_sections_come_newest_first() -> None:
    messages = [_reply("Cells"), _reply("Genes"), _reply(None), _reply("Atoms")]

    assert _chapters(get_recent_carried_document_sections(messages, 2)) == ["Atoms", "Genes"]


def test_errors_and_the_authors_turns_carry_nothing() -> None:
    author = Message(conversation_id=1, role="user", content="hi")

    assert get_recent_carried_document_sections([author, _reply("Cells", is_error=True)], 3) == []


def test_unreadable_saved_sections_are_skipped() -> None:
    broken = Message(
        conversation_id=1,
        role="assistant",
        content="…",
        model_metadata=json.dumps({"loaded_sections": [{"document_id": "ten"}]}),
    )

    assert get_recent_carried_document_sections([_reply("Cells"), broken], 3) == [
        DocumentSections(document_id=10, sections=[SectionRef(chapter="Cells")])
    ]
