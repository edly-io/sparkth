"""The sections of the attached documents as context: added once, listed for the planner, pruned to the cap."""

from collections.abc import Iterator
from unittest.mock import AsyncMock

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.rag import (
    DocumentChunk,
    DocumentChunkLink,
    DocumentSections,
    RetrievedChunk,
    SectionRef,
    SectionSelection,
    bind_readable_document_ids,
    get_section_chunks,
)
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import NO_SECTION_MATCHED, SECTIONS_ADDED_HEADING
from sparkth.plugins.compose.context import documents
from sparkth.plugins.compose.context.documents import ContextDocument, ContextSection, DocumentContext

OWNER_ID = 1
MEMBRANES = SectionRef(chapter="Cells", section="Membranes")
NUCLEUS = SectionRef(chapter="Cells", section="Nucleus")
MEMBRANES_TEXT = "Membranes hold the cell together."
NUCLEUS_TEXT = "The nucleus holds the DNA."
NUCLEUS_SECOND_TEXT = "The nucleus also makes ribosomes."
STILL_PROCESSING = "Notes.pdf is still processing."


@pytest.fixture(autouse=True)
async def _seed(session: AsyncSession) -> None:
    """Document 10, Biology.pdf, owned by the requesting user: one Membranes chunk and two Nucleus chunks."""
    bind_current_user_id(OWNER_ID)
    session.add(Document(id=10, user_id=OWNER_ID, name="Biology.pdf", status=DocumentStatus.READY))
    chunks = [(MEMBRANES, MEMBRANES_TEXT), (NUCLEUS, NUCLEUS_TEXT), (NUCLEUS, NUCLEUS_SECOND_TEXT)]
    for chunk_id, (section, content) in enumerate(chunks, start=1):
        session.add(
            DocumentChunk(
                id=chunk_id,
                source_name="Biology.pdf",
                chapter=section.chapter,
                section=section.section,
                subsection=None,
                content=content,
            )
        )
        session.add(DocumentChunkLink(document_id=10, chunk_id=chunk_id))
    await session.commit()


@pytest.fixture
def cap_of_10_tokens(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Room for one seeded chunk, not two."""
    monkeypatch.setenv("COMPOSE_CONTEXT_TOKEN_CAP", "10")
    get_compose_settings.cache_clear()
    yield
    get_compose_settings.cache_clear()


def _select(*sections: SectionRef, unavailable: str | None = None) -> SectionSelection:
    """A selection of ``sections`` of document 10."""
    return SectionSelection(
        documents=[DocumentSections(document_id=10, sections=list(sections))], unavailable=unavailable
    )


async def _add_and_summarize(context: DocumentContext, section_selection: SectionSelection) -> str:
    """Add ``section_selection`` to ``context`` and return the summary the planner reads."""
    await context.add_selected_sections(section_selection)
    return context.get_selected_sections_summary(section_selection)


def test_no_sections_format_to_nothing() -> None:
    assert DocumentContext().format() == ""


async def test_a_section_is_formatted_as_its_text_under_its_document_and_headings() -> None:
    context = DocumentContext()

    await context.add_selected_sections(_select(NUCLEUS))

    assert context.format() == (
        f"[Document: Biology.pdf, section: Cells / Nucleus]\n\n{NUCLEUS_TEXT}\n\n{NUCLEUS_SECOND_TEXT}"
    )


def test_a_section_with_no_headings_is_formatted_under_its_document() -> None:
    chunk = RetrievedChunk("Biology.pdf", None, None, None, "Cells are small.")

    assert DocumentContext([ContextSection(10, (chunk,))]).format() == "[Document: Biology.pdf]\n\nCells are small."


async def test_only_the_selected_sections_are_added() -> None:
    context = DocumentContext()

    await context.add_selected_sections(_select(NUCLEUS))

    assert NUCLEUS_TEXT in context.format()
    assert MEMBRANES_TEXT not in context.format()


async def test_the_summary_lists_the_headings_not_the_text() -> None:
    summary = await _add_and_summarize(DocumentContext(), _select(MEMBRANES, NUCLEUS))

    assert summary == f"{SECTIONS_ADDED_HEADING}\n- Biology.pdf: Cells / Membranes\n- Biology.pdf: Cells / Nucleus"


async def test_a_section_already_in_the_context_is_listed_but_not_fetched_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = DocumentContext()
    await context.add_selected_sections(_select(NUCLEUS))
    fetch = AsyncMock(wraps=get_section_chunks)
    monkeypatch.setattr(documents, "get_section_chunks", fetch)

    summary = await _add_and_summarize(context, _select(MEMBRANES, NUCLEUS))

    assert fetch.await_args is not None
    assert fetch.await_args.args[2] == [NUCLEUS]
    assert context.format().count(NUCLEUS_TEXT) == 1
    assert MEMBRANES_TEXT in context.format()
    assert "- Biology.pdf: Cells / Nucleus" in summary


async def test_an_empty_selection_returns_nothing_matched() -> None:
    assert await _add_and_summarize(DocumentContext(), SectionSelection()) == NO_SECTION_MATCHED


async def test_a_section_the_document_lacks_returns_nothing_matched() -> None:
    assert await _add_and_summarize(DocumentContext(), _select(SectionRef(chapter="Plants"))) == NO_SECTION_MATCHED


async def test_a_document_outside_the_readable_ones_adds_nothing() -> None:
    bind_readable_document_ids([])
    context = DocumentContext()

    assert await _add_and_summarize(context, _select(NUCLEUS)) == NO_SECTION_MATCHED
    assert context.format() == ""


async def test_why_a_document_couldnt_be_read_follows_what_was_added() -> None:
    summary = await _add_and_summarize(DocumentContext(), _select(NUCLEUS, unavailable=STILL_PROCESSING))

    assert summary.startswith(SECTIONS_ADDED_HEADING)
    assert summary.endswith(f"\n\n{STILL_PROCESSING}")


@pytest.mark.usefixtures("cap_of_10_tokens")
async def test_the_oldest_sections_are_dropped_over_the_cap() -> None:
    context = DocumentContext()
    await context.add_selected_sections(_select(MEMBRANES))

    await context.add_selected_sections(_select(SectionRef(chapter="Plants")))
    assert MEMBRANES_TEXT in context.format()

    summary = await _add_and_summarize(context, _select(NUCLEUS))

    assert MEMBRANES_TEXT not in context.format()
    assert NUCLEUS_TEXT in context.format()
    assert "Membranes" not in summary


@pytest.mark.usefixtures("cap_of_10_tokens")
async def test_a_single_section_over_the_cap_keeps_its_first_chunks() -> None:
    context = DocumentContext()

    await context.add_selected_sections(_select(NUCLEUS))

    assert NUCLEUS_TEXT in context.format()
    assert NUCLEUS_SECOND_TEXT not in context.format()


@pytest.mark.usefixtures("cap_of_10_tokens")
async def test_a_section_whose_first_chunk_is_over_the_cap_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMPOSE_CONTEXT_TOKEN_CAP", "5")
    get_compose_settings.cache_clear()
    context = DocumentContext()

    await context.add_selected_sections(_select(NUCLEUS))

    assert context.sections == []


async def test_the_documents_in_the_context_are_listed_with_their_sections_headings() -> None:
    """Each document in the context is listed once, with its name and the headings of its sections."""
    context = DocumentContext()
    await context.add_selected_sections(_select(MEMBRANES, NUCLEUS))

    assert context.get_context_documents() == [
        ContextDocument(document_id=10, name="Biology.pdf", sections=[MEMBRANES, NUCLEUS])
    ]


def test_no_sections_list_no_documents() -> None:
    """A context with no sections lists no documents."""
    assert DocumentContext().get_context_documents() == []
