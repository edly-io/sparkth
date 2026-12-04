"""What a turn's model calls read besides the conversation: the uploaded files, under one heading."""

from collections.abc import Iterator

import pytest

from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import CONTEXT_HEADING
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.schemas import UploadedFile

NOTES = UploadedFile(name="notes.txt", text="Cells divide.")
OUTLINE = UploadedFile(name="outline.md", text="Week 1: cells.")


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


@pytest.mark.usefixtures("fresh_settings")
def test_the_file_cap_comes_from_its_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMPOSE_FILE_CONTEXT_TOKEN_BUDGET", "5")

    assert FileContext.get_token_cap() == 5


def test_the_context_is_the_files_text_under_the_heading() -> None:
    context = Context(FileContext([NOTES]))

    assert context.format() == f"{CONTEXT_HEADING}\n[File: notes.txt]\n\nCells divide."


def test_a_context_with_nothing_is_empty() -> None:
    assert Context().format() == ""
