"""Tests for get_section_chunks: the chunks of requested sections, minus the sections the caller already holds."""

from typing import Any

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.rag import SectionRef, get_section_chunks
from sparkth.rag.models import DocumentChunk, DocumentChunkLink

OWNER_ID = 1
OTHER_USER_ID = 2
MEMBRANES: dict[str, str | None] = {"chapter": "Cells", "section": "Membranes", "subsection": None}
NUCLEUS: dict[str, str | None] = {"chapter": "Cells", "section": "Nucleus", "subsection": None}


@pytest.fixture(autouse=True)
async def _seed(session: AsyncSession) -> None:
    """Document 10, owned by the requesting user, with a chunk in each of two sections."""
    bind_current_user_id(OWNER_ID)
    session.add(Document(id=10, user_id=OWNER_ID, name="Biology.pdf", status=DocumentStatus.READY))
    for chunk_id, section in enumerate([MEMBRANES, NUCLEUS], start=1):
        session.add(
            DocumentChunk(
                id=chunk_id,
                source_name="Biology.pdf",
                content=f"About {section['section']}.",
                chapter=section["chapter"],
                section=section["section"],
                subsection=section["subsection"],
            )
        )
        session.add(DocumentChunkLink(document_id=10, chunk_id=chunk_id))
    await session.commit()


async def _get_contents(exclude_sections: list[SectionRef] | None = None) -> list[str]:
    chunks = await get_section_chunks(10, [MEMBRANES, NUCLEUS], exclude_sections=exclude_sections)
    return [chunk.content for chunk in chunks]


async def test_an_excluded_section_is_left_out() -> None:
    assert await _get_contents(exclude_sections=[SectionRef(**NUCLEUS)]) == ["About Membranes."]


async def test_a_section_differing_in_one_heading_is_not_excluded() -> None:
    other_chapter = SectionRef(chapter="Plants", section="Nucleus")

    assert await _get_contents(exclude_sections=[other_chapter]) == ["About Membranes.", "About Nucleus."]


async def test_excluding_every_section_returns_nothing() -> None:
    assert await _get_contents(exclude_sections=[SectionRef(**MEMBRANES), SectionRef(**NUCLEUS)]) == []


async def test_no_exclusions_returns_every_requested_section() -> None:
    assert await _get_contents() == ["About Membranes.", "About Nucleus."]


@pytest.mark.parametrize(
    "changes",
    [{"user_id": OTHER_USER_ID}, {"status": DocumentStatus.PROCESSING}],
    ids=["another_users_document", "a_document_still_processing"],
)
async def test_a_document_that_cant_be_read_has_no_chunks(changes: dict[str, Any], session: AsyncSession) -> None:
    """Another user's document, or one not ready, gives no chunks."""
    document = await session.get(Document, 10)
    assert document is not None
    for name, value in changes.items():
        setattr(document, name, value)
    await session.commit()

    assert await _get_contents() == []


async def test_every_chunk_of_the_requested_sections_is_returned(session: AsyncSession) -> None:
    """Two sections of 8 chunks each come back whole, not cut at a chunk limit."""
    for chunk_id, section in enumerate([MEMBRANES] * 7 + [NUCLEUS] * 7, start=3):
        session.add(
            DocumentChunk(
                id=chunk_id,
                source_name="Biology.pdf",
                content=f"Chunk {chunk_id}.",
                chapter=section["chapter"],
                section=section["section"],
            )
        )
        session.add(DocumentChunkLink(document_id=10, chunk_id=chunk_id))
    await session.commit()

    assert len(await _get_contents()) == 16
