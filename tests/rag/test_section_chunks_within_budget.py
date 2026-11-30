"""Tests for reading saved sections back within a token budget (against a real in-memory DB)."""

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.rag import DocumentSections, SectionRef, get_section_chunks_within_budget
from sparkth.rag.ingestion.chunking import count_tokens
from sparkth.rag.models import DocumentChunk, DocumentChunkLink

OWNER_ID = 1
CELLS = "Cells are the smallest unit of life."
GENES = "Genes are passed from parent to child."
ATOMS = "Atoms bond to form molecules."


@pytest.fixture(autouse=True)
async def _owner_is_requesting() -> None:
    bind_current_user_id(OWNER_ID)


async def _seed(session: AsyncSession) -> None:
    """Document 10, Biology.pdf, with one chunk in each of three chapters."""
    session.add(Document(id=10, user_id=OWNER_ID, name="Biology.pdf", status=DocumentStatus.READY))
    for chunk_id, chapter, content in [(1, "Cells", CELLS), (2, "Genes", GENES), (3, "Atoms", ATOMS)]:
        session.add(DocumentChunk(id=chunk_id, source_name="Biology.pdf", chapter=chapter, content=content))
        session.add(DocumentChunkLink(document_id=10, chunk_id=chunk_id))
    await session.commit()


def _sections(*chapters: str) -> DocumentSections:
    return DocumentSections(document_id=10, sections=[SectionRef(chapter=chapter) for chapter in chapters])


async def test_sections_are_read_in_the_order_given_until_the_budget_runs_out(session: AsyncSession) -> None:
    await _seed(session)
    budget = count_tokens(GENES) + count_tokens(CELLS)

    chunks = await get_section_chunks_within_budget([_sections("Genes", "Cells"), _sections("Atoms")], budget)

    assert [chunk.content for chunk in chunks] == [GENES, CELLS]


async def test_a_section_given_twice_counts_once(session: AsyncSession) -> None:
    await _seed(session)
    budget = count_tokens(GENES) + count_tokens(ATOMS)

    chunks = await get_section_chunks_within_budget([_sections("Genes"), _sections("Genes", "Atoms")], budget)

    assert [chunk.content for chunk in chunks] == [GENES, ATOMS]
