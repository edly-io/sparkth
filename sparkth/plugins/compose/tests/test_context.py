"""What a turn's model calls read besides the conversation: each kind of context, under one heading."""

from collections.abc import Iterator

import pytest

from sparkth.lib.llm import count_tokens
from sparkth.lib.rag import RetrievedChunk
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import CONTEXT_HEADING
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.documents import DocumentContext
from sparkth.plugins.compose.context.documents.types import ContextSection
from sparkth.plugins.compose.context.files import FileContext, FileUsage
from sparkth.plugins.compose.schemas import UploadedFile

NOTES = UploadedFile(name="notes.txt", text="Cells divide.")
OUTLINE = UploadedFile(name="outline.md", text="Week 1: cells.")
LONG = UploadedFile(name="long.txt", text="The cell membrane controls what enters and leaves the cell. " * 50)


@pytest.fixture
def fresh_settings() -> Iterator[None]:
    """Settings are read from the environment again in the test, and again after it."""
    get_compose_settings.cache_clear()
    yield
    get_compose_settings.cache_clear()


def test_each_file_is_formatted_under_its_name() -> None:
    files = FileContext([NOTES, OUTLINE])

    assert files.format() == "[File: notes.txt]\n\nCells divide.\n\n[File: outline.md]\n\nWeek 1: cells."


def test_no_files_format_to_nothing() -> None:
    assert FileContext().format() == ""


@pytest.fixture
def cap_of_20_tokens(monkeypatch: pytest.MonkeyPatch, fresh_settings: None) -> None:
    monkeypatch.setenv("COMPOSE_CONTEXT_TOKEN_CAP", "20")


@pytest.mark.usefixtures("cap_of_20_tokens")
def test_files_within_the_cap_are_kept_whole() -> None:
    files = FileContext([NOTES, OUTLINE])

    files.prune()

    assert files.files == [NOTES, OUTLINE]
    assert files.pruned_file_usages == []


@pytest.mark.usefixtures("cap_of_20_tokens")
def test_the_file_that_crosses_the_cap_loses_its_end() -> None:
    files = FileContext([NOTES, LONG])

    files.prune()

    kept_notes, kept_long = files.files
    assert kept_notes == NOTES
    assert LONG.text.startswith(kept_long.text)
    assert count_tokens(NOTES.text) + count_tokens(kept_long.text) <= 20
    [usage] = files.pruned_file_usages
    assert usage.name == "long.txt"
    assert 0 < usage.retained_percent < 100


@pytest.mark.usefixtures("cap_of_20_tokens")
def test_files_after_the_one_that_crossed_are_dropped() -> None:
    files = FileContext([LONG, OUTLINE])

    files.prune()

    assert [file.name for file in files.files] == ["long.txt"]
    assert files.pruned_file_usages[1] == FileUsage("outline.md", 0)


@pytest.mark.usefixtures("cap_of_20_tokens")
def test_a_file_in_a_dense_script_is_cut_by_tokens() -> None:
    files = FileContext([UploadedFile(name="hanzi.txt", text="汉" * 2000)])

    files.prune()

    assert 0 < count_tokens(files.files[0].text) <= 20


def test_the_context_is_the_files_text_under_the_heading_inside_the_context_tags() -> None:
    context = Context(FileContext([NOTES]))

    assert context.format() == (
        f"<conversation_context>\n{CONTEXT_HEADING}\n[File: notes.txt]\n\nCells divide.\n</conversation_context>"
    )


def test_the_context_lists_the_document_sections_after_the_files() -> None:
    chunk = RetrievedChunk("Biology.pdf", "Cells", "Nucleus", None, "The nucleus holds the DNA.")
    documents = DocumentContext([ContextSection(10, (chunk,))])

    context = Context(FileContext([NOTES]), documents)

    assert context.format() == (
        f"<conversation_context>\n{CONTEXT_HEADING}\n[File: notes.txt]\n\nCells divide.\n\n"
        "[Document: Biology.pdf, section: Cells / Nucleus]\n\nThe nucleus holds the DNA.\n</conversation_context>"
    )


def test_a_context_with_nothing_is_empty() -> None:
    assert Context().format() == ""
