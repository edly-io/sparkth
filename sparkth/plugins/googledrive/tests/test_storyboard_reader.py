"""Tests for the Google Docs storyboard reader."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.models import User
from sparkth.plugins.googledrive.client import GoogleDriveClient
from sparkth.plugins.googledrive.exceptions import GoogleDriveAPIError
from sparkth.plugins.googledrive.models import DriveOAuthToken
from sparkth.plugins.googledrive.plugin import GoogleDrivePlugin
from sparkth.plugins.googledrive.storyboard_reader import (
    GOOGLE_DOC_MIME_TYPE,
    GOOGLE_DOCS_READER,
    GOOGLE_DOCS_READER_NAME,
    get_google_doc_course_file,
    get_google_doc_id_or_none,
    get_google_doc_storyboard,
    get_google_doc_title,
    get_storyboard_from_google_doc,
)
from sparkth.plugins.storyboard.lib import ElementKind
from sparkth.plugins.storyboard.lib.exceptions import (
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.hooks import STORYBOARD_READERS
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement, TextRun

FIXTURES = Path(__file__).parent / "fixtures" / "storyboard_documents.json"
DOCUMENT_ID = 12
DOC_ID = "1AbC-def_234"
IMAGE_URI = "https://lh3.googleusercontent.com/fixture-1"
LOGGER_NAME = "sparkth.plugins.googledrive.storyboard_reader"


def _get_case(name: str) -> dict[str, Any]:
    """Get a recorded Docs API document by case name."""
    cases: dict[str, dict[str, Any]] = json.loads(FIXTURES.read_text())
    return cases[name]


def _create_document(content: list[dict[str, Any]]) -> dict[str, Any]:
    """Create a one-tab Docs API document whose body holds ``content``."""
    return {
        "title": "Inline",
        "revisionId": "rev-inline",
        "tabs": [{"tabProperties": {"tabId": "t.0", "title": "Tab 1"}, "documentTab": {"body": {"content": content}}}],
    }


def _summarize(storyboard: Storyboard) -> list[tuple[str, ElementKind, str]]:
    """Summarize every element of a storyboard, nested ones included, as its id, kind and text."""
    return [(element.id, element.kind, element.text) for element in storyboard.all_elements]


def _create_text_part(content: str, insertion: str | None = None, **style: Any) -> dict[str, Any]:
    """Create a Docs API paragraph part holding a text run, inserted by a suggestion when ``insertion`` is given."""
    text_run: dict[str, Any] = {"content": content, "textStyle": style}
    if insertion:
        text_run["suggestedInsertionIds"] = [insertion]
    return {"textRun": text_run}


def _create_paragraph(parts: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    """Create a Docs API paragraph block from its parts and any other paragraph fields."""
    return {"paragraph": {"elements": parts, **fields}}


def _get_texts(storyboard: Storyboard) -> list[str]:
    """Get the text of each top-level element of a storyboard."""
    return [element.text for element in storyboard.elements]


@pytest.fixture
def google_credentials() -> Iterator[None]:
    """Give Sparkth a Google OAuth client."""
    settings = MagicMock(GOOGLE_CLIENT_ID="client-id", GOOGLE_CLIENT_SECRET="client-secret")
    with patch("sparkth.plugins.googledrive.storyboard_reader.get_settings", return_value=settings):
        yield


@pytest.fixture
def connected_user(google_credentials: None, test_user: User, test_oauth_token: DriveOAuthToken) -> User:
    """Get a user who has connected Google Drive; the test binds them as the caller."""
    return test_user


def _bind_caller(user: User) -> None:
    """Bind ``user`` as the caller for the rest of the running test, which must be async so nothing leaks."""
    bind_current_user_id(cast(int, user.id))


def test_headings_and_styled_runs_become_elements_in_order() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("headings_and_styles"), DOCUMENT_ID)

    assert storyboard.title == "Headings and styles"
    assert storyboard.revision == "rev-headings"
    assert storyboard.elements[0] == StoryboardElement(
        "12.1", ElementKind.HEADING, runs=(TextRun("Module 1"),), level=0
    )
    assert storyboard.elements[1] == StoryboardElement(
        "12.2", ElementKind.HEADING, runs=(TextRun("Lesson overview"),), level=1
    )
    assert storyboard.elements[2].runs == (TextRun("Plants make "), TextRun("glucose", bold=True), TextRun("."))
    assert storyboard.elements[3].runs == (
        TextRun("It is "),
        TextRun("slow", italic=True),
        TextRun(" and "),
        TextRun("steady", underline=True),
        TextRun(" and "),
        TextRun("old", strikethrough=True),
        TextRun(" "),
        TextRun("everything", bold=True, italic=True),
    )
    assert storyboard.elements[4] == StoryboardElement(
        "12.5", ElementKind.HEADING, runs=(TextRun("Sub-topic"),), level=3
    )
    assert storyboard.elements[5].kind == ElementKind.PARAGRAPH
    assert _get_texts(storyboard)[5:] == ["A caption in the subtitle style", "After the empty line"]
    assert storyboard.elements[6].id == "12.7"
    assert storyboard.unaccepted_suggestions == 0


def test_links_are_kept_on_their_runs() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("links_and_lists"), DOCUMENT_ID)

    assert storyboard.elements[0].runs == (
        TextRun("Read the "),
        TextRun("course syllabus", link="https://example.com/syllabus"),
        TextRun(" first."),
    )


def test_nested_lists_keep_their_level_and_numbering() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("links_and_lists"), DOCUMENT_ID)

    items = [(e.text, e.kind, e.level, e.ordered) for e in storyboard.elements[1:]]
    assert items == [
        ("Apples", ElementKind.LIST_ITEM, 0, False),
        ("Green apples", ElementKind.LIST_ITEM, 1, False),
        ("Pears", ElementKind.LIST_ITEM, 0, False),
        ("Step one", ElementKind.LIST_ITEM, 0, True),
        ("A side note", ElementKind.LIST_ITEM, 1, False),
        ("Step two", ElementKind.LIST_ITEM, 0, True),
    ]


def test_a_list_item_of_an_unknown_list_is_unordered() -> None:
    document = _create_document(
        [
            {
                "paragraph": {
                    "elements": [{"textRun": {"content": "Orphan\n", "textStyle": {}}}],
                    "bullet": {"listId": "kix.missing", "nestingLevel": 4},
                }
            }
        ]
    )

    item = get_storyboard_from_google_doc(document, DOCUMENT_ID).elements[0]

    assert (item.kind, item.level, item.ordered) == (ElementKind.LIST_ITEM, 4, False)


def test_a_table_keeps_its_cells_and_their_content() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("table"), DOCUMENT_ID)

    assert [element.kind for element in storyboard.elements] == [
        ElementKind.PARAGRAPH,
        ElementKind.TABLE,
        ElementKind.PARAGRAPH,
    ]
    table = storyboard.elements[1]
    assert [(cell.id, cell.kind, cell.row, cell.column) for cell in table.children] == [
        ("12.3", ElementKind.TABLE_CELL, 0, 0),
        ("12.5", ElementKind.TABLE_CELL, 0, 1),
        ("12.7", ElementKind.TABLE_CELL, 1, 0),
        ("12.9", ElementKind.TABLE_CELL, 1, 1),
    ]
    assert table.children[0].children == (
        StoryboardElement("12.4", ElementKind.PARAGRAPH, runs=(TextRun("Term", bold=True),)),
    )
    assert _summarize(storyboard)[-3:] == [
        ("12.9", ElementKind.TABLE_CELL, ""),
        ("12.10", ElementKind.PARAGRAPH, "Green pigment"),
        ("12.11", ElementKind.PARAGRAPH, "After the table"),
    ]


def test_an_inline_image_follows_its_paragraph() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("images"), DOCUMENT_ID)

    assert [(e.id, e.kind, e.text, e.url, e.alt_text) for e in storyboard.elements] == [
        ("12.1", ElementKind.PARAGRAPH, "Figure below: ", None, None),
        ("12.2", ElementKind.IMAGE, "", IMAGE_URI, "A green leaf"),
        ("12.3", ElementKind.PARAGRAPH, "Second figure ", None, None),
        ("12.4", ElementKind.IMAGE, "", "https://lh3.googleusercontent.com/fixture-2", "Root diagram"),
        ("12.5", ElementKind.PARAGRAPH, "Third figure ", None, None),
        ("12.6", ElementKind.IMAGE, "", "https://lh3.googleusercontent.com/fixture-3", None),
        ("12.7", ElementKind.PARAGRAPH, "A paragraph with a floating picture.", None, None),
        ("12.8", ElementKind.IMAGE, "", "https://lh3.googleusercontent.com/fixture-4", "A floating sun"),
        ("12.9", ElementKind.PARAGRAPH, "Last line", None, None),
    ]


def test_an_image_without_an_address_is_kept_without_one() -> None:
    drawing = {"embeddedDrawingProperties": {}, "title": "Sketch"}
    document = _create_document([{"paragraph": {"elements": [{"inlineObjectElement": {"inlineObjectId": "kix.d"}}]}}])
    document["tabs"][0]["documentTab"]["inlineObjects"] = {
        "kix.d": {"inlineObjectProperties": {"embeddedObject": drawing}}
    }

    image = get_storyboard_from_google_doc(document, DOCUMENT_ID).elements[0]

    assert (image.kind, image.url, image.alt_text) == (ElementKind.IMAGE, None, "Sketch")


def test_a_youtube_link_is_also_a_video_link_element() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("youtube"), DOCUMENT_ID)

    assert [(e.id, e.kind, e.text, e.url) for e in storyboard.elements] == [
        ("12.1", ElementKind.PARAGRAPH, "Watch the lecture and the recap.", None),
        ("12.2", ElementKind.VIDEO_LINK, "the lecture", "https://www.youtube.com/watch?v=abc123"),
        ("12.3", ElementKind.VIDEO_LINK, "the recap", "https://youtu.be/xyz789"),
        ("12.4", ElementKind.PARAGRAPH, "Embedded: https://www.youtube.com/embed/emb456", None),
        (
            "12.5",
            ElementKind.VIDEO_LINK,
            "https://www.youtube.com/embed/emb456",
            "https://www.youtube.com/embed/emb456",
        ),
        ("12.6", ElementKind.PARAGRAPH, "Not a video: a channel", None),
    ]
    assert storyboard.elements[1].runs == (TextRun("the lecture", link="https://www.youtube.com/watch?v=abc123"),)
    assert storyboard.elements[5].runs[1].link == "https://www.youtube.com/@someone"


def test_every_tab_is_read_under_its_title() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("tabs"), DOCUMENT_ID)

    assert [(e.id, e.kind, e.level, e.text) for e in storyboard.elements] == [
        ("12.1", ElementKind.HEADING, 0, "Intro"),
        ("12.2", ElementKind.PARAGRAPH, None, "First tab text"),
        ("12.3", ElementKind.HEADING, 0, "Details"),
        ("12.4", ElementKind.PARAGRAPH, None, "Child tab text"),
        ("12.5", ElementKind.HEADING, 0, "Outro"),
        ("12.6", ElementKind.PARAGRAPH, None, "Second tab text"),
    ]


def test_a_document_with_one_tab_has_no_tab_heading() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("links_and_lists"), DOCUMENT_ID)

    assert storyboard.elements[0].text.startswith("Read the ")


def test_unaccepted_suggestions_are_left_out_and_counted() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("suggestions"), DOCUMENT_ID)

    assert _get_texts(storyboard) == [
        "Kept text  and removed by a suggestion.",
        "A paragraph that is Another new ",
        "A picture nobody accepted yet: ",
    ]
    assert not any(element.kind == ElementKind.IMAGE for element in storyboard.elements)
    assert storyboard.unaccepted_suggestions == 6


def test_a_paragraph_break_a_suggestion_inserts_joins_the_paragraph_to_the_next() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("suggestions"), DOCUMENT_ID)

    assert storyboard.elements[1].id == "12.2"
    assert storyboard.elements[1].runs == (TextRun("A paragraph that is "), TextRun("Another new "))


def test_a_wholly_inserted_paragraph_emits_nothing() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("inserted_paragraph"), DOCUMENT_ID)

    assert _get_texts(storyboard) == ["Before", "After"]
    assert storyboard.unaccepted_suggestions == 1


def test_an_inserted_break_at_the_end_of_a_block_keeps_its_text() -> None:
    document = _create_document(
        [_create_paragraph([_create_text_part("Last words"), _create_text_part("\n", insertion="s.1")])]
    )

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert _get_texts(storyboard) == ["Last words"]


def test_an_inserted_break_does_not_join_text_across_a_table() -> None:
    document = _create_document(
        [
            _create_paragraph([_create_text_part("Before"), _create_text_part("\n", insertion="s.1")]),
            {"table": {"tableRows": []}},
            _create_paragraph([_create_text_part("After\n")]),
        ]
    )

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert [(e.kind, e.text) for e in storyboard.elements] == [
        (ElementKind.PARAGRAPH, "Before"),
        (ElementKind.TABLE, ""),
        (ElementKind.PARAGRAPH, "After"),
    ]


def test_a_horizontal_rule_is_kept_and_a_table_of_contents_is_not() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("rules_and_chips"), DOCUMENT_ID)

    assert [(e.id, e.kind) for e in storyboard.elements] == [
        ("12.1", ElementKind.PARAGRAPH),
        ("12.2", ElementKind.HORIZONTAL_RULE),
        ("12.3", ElementKind.PARAGRAPH),
    ]


def test_people_and_rich_links_keep_the_text_they_show() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("rules_and_chips"), DOCUMENT_ID)

    assert storyboard.elements[2].runs == (
        TextRun("Ask "),
        TextRun("Author"),
        TextRun(" about "),
        TextRun("Lab handout", link="https://example.com/handout"),
    )


def test_a_footnote_follows_its_paragraph_under_a_superscript_number() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("footnotes"), DOCUMENT_ID)

    assert storyboard.elements[0].runs == (TextRun("A claim here."), TextRun("1", superscript=True))
    assert storyboard.elements[1].runs == (TextRun("1", superscript=True), TextRun(" The source of the claim."))
    assert storyboard.elements[1].id == "12.2"


def test_superscript_and_subscript_are_kept_on_their_runs() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("scripts"), DOCUMENT_ID)

    assert storyboard.elements[0].runs == (TextRun("E = mc"), TextRun("2", superscript=True))
    assert storyboard.elements[1].runs == (TextRun("H"), TextRun("2", subscript=True), TextRun("O"))


def test_a_block_of_an_unknown_kind_is_returned_as_unread_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    unknown = _create_document([{"someFutureBlock": {}}])
    known = _create_document([{"sectionBreak": {}}, {"tableOfContents": {"content": []}}])

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        control = get_storyboard_from_google_doc(known, DOCUMENT_ID)
        assert caplog.records == []
        storyboard = get_storyboard_from_google_doc(unknown, DOCUMENT_ID)

    assert control.unread_parts == ()
    assert storyboard.unread_parts == ("someFutureBlock in 12.1",)
    assert "someFutureBlock" in caplog.text


@pytest.mark.parametrize("kind", ["equation", "dropdown"])
def test_a_paragraph_part_that_cannot_be_read_is_returned_as_unread(kind: str) -> None:
    paragraph = _create_paragraph([_create_text_part("Before "), {kind: {}}, _create_text_part(" after\n")])

    storyboard = get_storyboard_from_google_doc(_create_document([paragraph]), DOCUMENT_ID)

    assert storyboard.elements[0].text == "Before  after"
    assert storyboard.unread_parts == (f"{kind} in 12.1",)


def test_an_unread_part_of_an_empty_paragraph_names_the_next_element() -> None:
    document = _create_document([_create_paragraph([{"equation": {}}, _create_text_part("\n")])])

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert storyboard.elements == ()
    assert storyboard.unread_parts == ("equation in 12.1",)


def test_parts_with_no_content_of_their_own_are_not_unread() -> None:
    paragraph = _create_paragraph(
        [_create_text_part("Text"), {"pageBreak": {}}, {"autoText": {}}, _create_text_part("\n")]
    )

    storyboard = get_storyboard_from_google_doc(_create_document([paragraph]), DOCUMENT_ID)

    assert storyboard.unread_parts == ()


@pytest.mark.parametrize(("key", "label"), [("headers", "header"), ("footers", "footer")])
def test_a_header_or_footer_with_text_is_returned_as_unread(key: str, label: str) -> None:
    document = _create_document([])
    content = [_create_paragraph([_create_text_part("Draft v2\n")])]
    document["tabs"][0]["documentTab"][key] = {"kix.h1": {"content": content}}

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert storyboard.unread_parts == (f"{label} of tab 'Tab 1'",)


@pytest.mark.parametrize("key", ["headers", "footers"])
def test_a_header_or_footer_without_text_is_not_unread(key: str) -> None:
    document = _create_document([])
    document["tabs"][0]["documentTab"][key] = {"kix.h1": {"content": [_create_paragraph([_create_text_part("\n")])]}}

    assert get_storyboard_from_google_doc(document, DOCUMENT_ID).unread_parts == ()


def test_a_header_that_holds_an_image_or_a_table_is_unread() -> None:
    document = _create_document([])
    holders = {
        "kix.h1": {"content": [_create_paragraph([{"inlineObjectElement": {"inlineObjectId": "kix.i"}}])]},
        "kix.h2": {"content": [{"table": {"tableRows": []}}]},
    }
    document["tabs"][0]["documentTab"]["headers"] = holders

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert storyboard.unread_parts == ("header of tab 'Tab 1'", "header of tab 'Tab 1'")


@pytest.mark.parametrize("name", ["headings_and_styles", "table", "images", "youtube", "tabs", "footnotes", "scripts"])
def test_a_document_with_nothing_unreadable_has_no_unread_parts(name: str) -> None:
    assert get_storyboard_from_google_doc(_get_case(name), DOCUMENT_ID).unread_parts == ()


def _get_cell_places(storyboard: Storyboard) -> list[tuple[int | None, int | None, int, int]]:
    """Get the row, column, row span and column span of each cell of a storyboard's first table."""
    cells = storyboard.elements[0].children
    return [(c.row, c.column, c.row_span, c.column_span) for c in cells]


def _get_table_rows(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Get the rows of the first table of a one-tab Docs API document, to change in place."""
    content = document["tabs"][0]["documentTab"]["body"]["content"]
    rows: list[dict[str, Any]] = next(block["table"]["tableRows"] for block in content if "table" in block)
    return rows


def test_a_merged_cell_keeps_its_spans_and_its_covered_cell_is_not_an_element() -> None:
    """FC2, FC3: the covered cell the Doc lists is not a second cell; nothing is returned as unread."""
    storyboard = get_storyboard_from_google_doc(_get_case("merged_cells"), DOCUMENT_ID)

    assert _get_cell_places(storyboard) == [(0, 0, 1, 2), (1, 0, 1, 1), (1, 1, 1, 1)]
    assert storyboard.unread_parts == ()


def test_a_cell_spanning_rows_keeps_the_next_rows_columns() -> None:
    """FC2, FC3: the cells after a row span stay in their own columns, and the covered cell is skipped."""
    storyboard = get_storyboard_from_google_doc(_get_case("merged_rows"), DOCUMENT_ID)

    assert _get_cell_places(storyboard) == [(0, 0, 2, 1), (0, 1, 1, 1), (1, 1, 1, 1), (2, 0, 1, 1), (2, 1, 1, 1)]
    assert [e.text for e in storyboard.all_elements if e.kind == ElementKind.PARAGRAPH] == [
        "Group",
        "Top",
        "Middle",
        "Left",
        "Right",
    ]
    assert storyboard.unread_parts == ()


@pytest.mark.parametrize(
    ("case", "row", "covered_column"), [("merged_rows", 1, 0), ("merged_cells", 0, 1)], ids=["rows", "columns"]
)
def test_a_row_that_leaves_out_covered_cells_places_its_cells_after_the_span(
    case: str, row: int, covered_column: int
) -> None:
    """FC2, FC3: a Doc that does not list the covered cell reads as one that lists it (R8)."""
    listed_document, document = _get_case(case), _get_case(case)
    listed_cells = _get_table_rows(listed_document)[row]["tableCells"]
    cells = _get_table_rows(document)[row]["tableCells"]
    del cells[covered_column]

    listed = get_storyboard_from_google_doc(listed_document, DOCUMENT_ID)
    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert len(cells) == len(listed_cells) - 1
    assert storyboard.elements == listed.elements
    assert storyboard.unread_parts == ()


def test_a_covered_cell_with_text_gives_its_text_to_the_head_cell() -> None:
    """FC2: text a covered cell holds is kept, after the head cell's own content; Docs merges it the same way."""
    control = get_storyboard_from_google_doc(_get_case("merged_rows"), DOCUMENT_ID)
    document = _get_case("merged_rows")
    covered = _get_table_rows(document)[1]["tableCells"][0]
    covered["content"] = [_create_paragraph([_create_text_part("Extra\n", bold=True)])]

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert [e.text for e in control.elements[0].children[0].children] == ["Group"]
    head = storyboard.elements[0].children[0]
    assert [e.text for e in head.children] == ["Group", "Extra"]
    assert head.children[1].runs == (TextRun("Extra", bold=True),)
    assert _get_cell_places(storyboard) == _get_cell_places(control)
    assert storyboard.unread_parts == ()


def test_a_table_without_merged_cells_has_one_span_and_no_unread_part() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("table"), DOCUMENT_ID)

    assert {(c.row_span, c.column_span) for c in storyboard.elements[1].children} == {(1, 1)}
    assert storyboard.unread_parts == ()


# A cell of a grid: its text, row span and column span. A plain string is a cell at a position another cell covers.
_GridCell = tuple[str, int, int] | str

_BOTH_FORMS = pytest.mark.parametrize("lists_covered_cells", [True, False], ids=["listed", "left-out"])


def _unmerged(text: str) -> _GridCell:
    """Create the grid cell of a position no merge touches."""
    return (text, 1, 1)


def _create_grid_cell(start: int, cell: _GridCell) -> dict[str, Any]:
    """Create a Docs API table cell that starts at an index, with one paragraph and the cell's spans."""
    text, row_span, column_span = (cell, 1, 1) if isinstance(cell, str) else cell
    end = start + 1 + len(text) + 1
    part = {"startIndex": start + 1, "endIndex": end, "textRun": {"content": f"{text}\n", "textStyle": {}}}
    paragraph = {"elements": [part], "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}}
    return {
        "startIndex": start,
        "endIndex": end,
        "content": [{"startIndex": start + 1, "endIndex": end, "paragraph": paragraph}],
        "tableCellStyle": {"rowSpan": row_span, "columnSpan": column_span},
    }


def _create_grid_table(grid: list[list[_GridCell]], lists_covered_cells: bool) -> dict[str, Any]:
    """Create a Docs API table block, with contiguous indices, from the cells of each row of a grid.

    A row lists a cell for every column when ``lists_covered_cells`` is true; otherwise it leaves out the cells at
    positions another cell covers. Either way the table's ``columns`` is the length of the first row of the grid.
    """
    position = 2
    rows = []
    for row in grid:
        row_start, position, cells = position, position + 1, []
        for cell in row:
            if lists_covered_cells or not isinstance(cell, str):
                cells.append(_create_grid_cell(position, cell))
                position = cells[-1]["endIndex"]
        rows.append({"startIndex": row_start, "endIndex": position, "tableCells": cells})
    table = {"rows": len(grid), "columns": len(grid[0]), "tableRows": rows}
    return {"startIndex": 1, "endIndex": position, "table": table}


def _create_grid_document(grid: list[list[_GridCell]], lists_covered_cells: bool) -> dict[str, Any]:
    """Create a one-tab Docs API document that holds a grid as a table and an empty paragraph after it."""
    return _create_document(
        [_create_grid_table(grid, lists_covered_cells), _create_paragraph([_create_text_part("\n")])]
    )


def _read_grid(grid: list[list[_GridCell]], lists_covered_cells: bool) -> Storyboard:
    """Read a grid as a table of a Doc."""
    return get_storyboard_from_google_doc(_create_grid_document(grid, lists_covered_cells), DOCUMENT_ID)


def _get_head_texts(grid: list[list[_GridCell]]) -> list[str]:
    """Get the text of each cell of a grid that no merge covers, row by row."""
    return [cell[0] for row in grid for cell in row if not isinstance(cell, str)]


_MERGED_GRIDS: dict[str, tuple[list[list[_GridCell]], list[tuple[int, int, int, int]]]] = {
    "fully covered row": (
        [[("Group", 2, 2), ""], ["", ""], [_unmerged("Left"), _unmerged("Right")]],
        [(0, 0, 2, 2), (2, 0, 1, 1), (2, 1, 1, 1)],
    ),
    "block and column": (
        [
            [("Head", 2, 2), "", _unmerged("C")],
            ["", "", _unmerged("D")],
            [_unmerged("E"), _unmerged("F"), _unmerged("G")],
        ],
        [(0, 0, 2, 2), (0, 2, 1, 1), (1, 2, 1, 1), (2, 0, 1, 1), (2, 1, 1, 1), (2, 2, 1, 1)],
    ),
    "last row": (
        [[_unmerged("A"), _unmerged("B"), _unmerged("C")], [("D", 1, 2), "", _unmerged("E")]],
        [(0, 0, 1, 1), (0, 1, 1, 1), (0, 2, 1, 1), (1, 0, 1, 2), (1, 2, 1, 1)],
    ),
    "middle column over three rows": (
        [
            [_unmerged("A"), ("B", 3, 1), _unmerged("C")],
            [_unmerged("D"), "", _unmerged("E")],
            [_unmerged("F"), "", _unmerged("G")],
        ],
        [(0, 0, 1, 1), (0, 1, 3, 1), (0, 2, 1, 1), (1, 0, 1, 1), (1, 2, 1, 1), (2, 0, 1, 1), (2, 2, 1, 1)],
    ),
    "last column": (
        [[_unmerged("A"), ("B", 2, 1)], [_unmerged("C"), ""]],
        [(0, 0, 1, 1), (0, 1, 2, 1), (1, 0, 1, 1)],
    ),
}


@_BOTH_FORMS
@pytest.mark.parametrize("case", list(_MERGED_GRIDS), ids=list(_MERGED_GRIDS))
def test_a_cell_stays_at_its_column_around_every_kind_of_merge(case: str, lists_covered_cells: bool) -> None:
    """FC2, FC3, FC4: each merge, a fully covered row included, gives one cell per place, in either form."""
    grid, places = _MERGED_GRIDS[case]

    storyboard = _read_grid(grid, lists_covered_cells)

    assert _get_cell_places(storyboard) == places
    assert [e.text for e in storyboard.all_elements if e.kind == ElementKind.PARAGRAPH] == _get_head_texts(grid)
    assert storyboard.unread_parts == ()


def test_the_text_of_a_covered_cell_has_the_id_after_its_head_cells_text_and_before_the_next_cell() -> None:
    """FC4: ids run in reading order, so the text a covered cell gives its head sits where the head ends."""
    grid = [[("Group", 2, 1), _unmerged("Top")], ["Extra", _unmerged("Middle")]]

    storyboard = _read_grid(grid, True)

    ids = [int(element.id.split(".")[1]) for element in storyboard.all_elements]
    assert [e.text for e in storyboard.all_elements if e.kind == ElementKind.PARAGRAPH] == [
        "Group",
        "Extra",
        "Top",
        "Middle",
    ]
    assert ids == sorted(ids)


@_BOTH_FORMS
def test_a_cell_a_suggestion_inserts_beside_a_covered_cell_leaves_the_others_in_their_columns(
    lists_covered_cells: bool,
) -> None:
    """FC2, FC3: the Doc counts the inserted column, so the covered cell is found before it is left out."""
    grid = [[("Head", 2, 1), _unmerged("B"), _unmerged("X")], ["", _unmerged("C"), _unmerged("Y")]]
    document = _create_grid_document(grid, lists_covered_cells)
    for row in _get_table_rows(document):
        row["tableCells"][-1]["suggestedInsertionIds"] = ["s.1"]

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)
    control = _read_grid([row[:2] for row in grid], lists_covered_cells)

    assert _get_cell_places(storyboard) == [(0, 0, 2, 1), (0, 1, 1, 1), (1, 1, 1, 1)]
    assert storyboard.elements == control.elements
    assert storyboard.unaccepted_suggestions == 1
    assert storyboard.unread_parts == ()


@_BOTH_FORMS
def test_a_row_a_suggestion_inserts_inside_a_merge_is_taken_off_the_cells_span(lists_covered_cells: bool) -> None:
    """FC2, FC3: the Doc's row span counts the inserted row, which is left out, so the span shrinks by it."""
    grid = [[("Head", 3, 1), _unmerged("A")], ["", _unmerged("X")], ["", _unmerged("B")]]
    document = _create_grid_document(grid, lists_covered_cells)
    _get_table_rows(document)[1]["suggestedInsertionIds"] = ["s.1"]

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert _get_cell_places(storyboard) == [(0, 0, 2, 1), (0, 1, 1, 1), (1, 1, 1, 1)]
    assert [e.text for e in storyboard.all_elements if e.kind == ElementKind.PARAGRAPH] == ["Head", "A", "B"]
    assert storyboard.unaccepted_suggestions == 1
    assert storyboard.unread_parts == ()


@pytest.mark.parametrize(
    ("short_row", "places"),
    [
        ([_unmerged("C")], [(1, 0, 1, 1)]),
        ([_unmerged("C"), _unmerged("D"), _unmerged("E")], [(1, 0, 1, 1), (1, 1, 1, 1), (1, 2, 1, 1)]),
    ],
    ids=["too few cells", "too many cells"],
)
def test_a_row_that_fits_neither_form_is_placed_left_out_and_returned_as_unread(
    short_row: list[_GridCell], places: list[tuple[int, int, int, int]]
) -> None:
    """FC2, FC4: a row of a table that the Doc did not shape as either form is guessed, so the author is told."""
    grid = [[_unmerged("A"), _unmerged("B")], short_row]

    storyboard = _read_grid(grid, True)
    control = _read_grid([grid[0], [_unmerged("C"), _unmerged("D")]], True)

    table = storyboard.elements[0]
    assert _get_cell_places(storyboard)[2:] == places
    assert storyboard.unread_parts == (f"table row 2 that does not match its merged cells in {table.id}",)
    assert control.unread_parts == ()


def test_a_suggestion_on_a_covered_cell_that_holds_nothing_is_counted() -> None:
    """FC2: the covered cell adds no content, but the edit suggested in it is still one the author must review."""
    grid = [[("Group", 2, 1), _unmerged("Top")], ["", _unmerged("Middle")]]
    document = _create_grid_document(grid, True)
    control = get_storyboard_from_google_doc(document, DOCUMENT_ID)
    covered = _get_table_rows(document)[1]["tableCells"][0]
    covered["content"][0]["paragraph"]["elements"][0]["textRun"]["suggestedInsertionIds"] = ["s.1"]

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert control.unaccepted_suggestions == 0
    assert storyboard.unaccepted_suggestions == 1
    assert storyboard.elements == control.elements


def test_a_nested_table_in_a_covered_cell_moves_to_the_head_cell_with_its_own_merge() -> None:
    """FC2, FC3: the table a covered cell holds is content, so the head cell takes it and its merged cell."""
    grid = [[("Group", 2, 1), _unmerged("Top")], ["", _unmerged("Middle")]]
    document = _create_grid_document(grid, True)
    nested = _create_grid_table([[("N", 1, 2), ""]], True)
    _get_table_rows(document)[1]["tableCells"][0]["content"] = [nested, _create_paragraph([_create_text_part("\n")])]

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    head = storyboard.elements[0].children[0]
    assert [child.kind for child in head.children] == [ElementKind.PARAGRAPH, ElementKind.TABLE]
    nested_cells = head.children[1].children
    assert [(c.row, c.column, c.row_span, c.column_span) for c in nested_cells] == [(0, 0, 1, 2)]
    assert [child.text for child in nested_cells[0].children] == ["N"]
    assert storyboard.unread_parts == ()


def _create_chip(kind: str) -> dict[str, Any]:
    """Create a Docs API paragraph part of ``kind`` that shows some text or a mark."""
    chips: dict[str, dict[str, Any]] = {
        "person": {"personProperties": {"name": "Author"}},
        "richLink": {"richLinkProperties": {"title": "Handout", "uri": "https://example.com/h"}},
        "dateElement": {"dateElementProperties": {"displayText": "Jan 1"}},
        "horizontalRule": {},
        "footnoteReference": {"footnoteId": "kix.fn", "footnoteNumber": "1"},
    }
    return {kind: chips[kind]}


@pytest.mark.parametrize("kind", ["person", "richLink", "dateElement", "horizontalRule", "footnoteReference"])
def test_an_inserted_part_of_any_kind_is_left_out_and_counted(kind: str) -> None:
    kept = _create_chip(kind)
    inserted = _create_chip(kind)
    inserted[kind]["suggestedInsertionIds"] = ["s.1"]
    inserted[kind]["suggestedDeletionIds"] = ["s.2"]
    footnotes = {"footnotes": {"kix.fn": {"content": [_create_paragraph([_create_text_part("Note\n")])]}}}

    def read(part: dict[str, Any]) -> Storyboard:
        document = _create_document([_create_paragraph([_create_text_part("Text "), part, _create_text_part("\n")])])
        document["tabs"][0]["documentTab"].update(footnotes)
        return get_storyboard_from_google_doc(document, DOCUMENT_ID)

    control = read(kept)
    storyboard = read(inserted)

    assert control.all_elements != storyboard.all_elements
    assert control.unaccepted_suggestions == 0
    assert storyboard.unaccepted_suggestions == 2
    assert [e.text for e in storyboard.elements] == ["Text "]


def test_a_deleted_part_is_kept_and_counted() -> None:
    chip = _create_chip("person")
    chip["person"]["suggestedDeletionIds"] = ["s.2"]
    document = _create_document([_create_paragraph([chip, _create_text_part("\n")])])

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert _get_texts(storyboard) == ["Author"]
    assert storyboard.unaccepted_suggestions == 1


def test_a_positioned_object_a_suggestion_inserts_is_left_out_and_counted() -> None:
    def read(object_fields: dict[str, Any]) -> Storyboard:
        document = _create_document([_create_paragraph([_create_text_part("Text\n")], positionedObjectIds=["kix.p"])])
        embedded = {"imageProperties": {"contentUri": IMAGE_URI}}
        properties = {"positionedObjectProperties": {"embeddedObject": embedded}, **object_fields}
        document["tabs"][0]["documentTab"]["positionedObjects"] = {"kix.p": properties}
        return get_storyboard_from_google_doc(document, DOCUMENT_ID)

    control = read({})
    storyboard = read({"suggestedInsertionId": "s.1"})

    assert [e.kind for e in control.elements] == [ElementKind.PARAGRAPH, ElementKind.IMAGE]
    assert [e.kind for e in storyboard.elements] == [ElementKind.PARAGRAPH]
    assert storyboard.unaccepted_suggestions == 1


def test_the_positioned_objects_a_suggestion_changes_are_counted() -> None:
    paragraph = _create_paragraph([_create_text_part("Text\n")], suggestedPositionedObjectIds={"s.1": {}, "s.2": {}})

    storyboard = get_storyboard_from_google_doc(_create_document([paragraph]), DOCUMENT_ID)

    assert storyboard.unaccepted_suggestions == 2


def _create_table(
    cell_fields: dict[str, Any], row_fields: dict[str, Any], table_fields: dict[str, Any]
) -> dict[str, Any]:
    """Create a one-row, two-cell Docs API table block with the given suggestion fields."""
    cells = [
        {"content": [_create_paragraph([_create_text_part(text + "\n")])], **(cell_fields if text == "B" else {})}
        for text in ("A", "B")
    ]
    return {"table": {"tableRows": [{"tableCells": cells, **row_fields}], **table_fields}}


@pytest.mark.parametrize(
    ("cell_fields", "row_fields", "table_fields", "texts"),
    [
        ({"suggestedInsertionIds": ["s.1"]}, {}, {}, ["", "A"]),
        ({}, {"suggestedInsertionIds": ["s.1"]}, {}, [""]),
        ({}, {}, {"suggestedInsertionIds": ["s.1"]}, []),
    ],
    ids=["cell", "row", "table"],
)
def test_a_table_row_or_cell_a_suggestion_inserts_is_left_out_and_counted(
    cell_fields: dict[str, Any], row_fields: dict[str, Any], table_fields: dict[str, Any], texts: list[str]
) -> None:
    def read(*fields: dict[str, Any]) -> Storyboard:
        document = _create_document([_create_table(*fields)])
        return get_storyboard_from_google_doc(document, DOCUMENT_ID)

    control = read({}, {}, {})
    storyboard = read(cell_fields, row_fields, table_fields)

    assert [e.text for e in control.all_elements] == ["", "", "A", "", "B"]
    assert len(storyboard.all_elements) < len(control.all_elements)
    assert storyboard.unaccepted_suggestions == 1
    assert control.unaccepted_suggestions == 0


def test_a_deleted_table_row_is_kept_and_counted() -> None:
    document = _create_document([_create_table({}, {"suggestedDeletionIds": ["s.1"]}, {})])

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert [e.text for e in storyboard.all_elements] == ["", "", "A", "", "B"]
    assert storyboard.unaccepted_suggestions == 1


def _get_first_run(**style: Any) -> TextRun:
    """Read a paragraph holding one run of the given text style and get that run."""
    document = _create_document([_create_paragraph([_create_text_part("Paris\n", **style)])])

    return get_storyboard_from_google_doc(document, DOCUMENT_ID).elements[0].runs[0]


def test_a_highlighted_run_keeps_its_highlight() -> None:
    """FC6: a highlight can mark an answer, so it reaches the agent."""
    run = _get_first_run(backgroundColor={"color": {"rgbColor": {"red": 1, "green": 1}}})

    assert run.highlight_color == "#ffff00"


def test_a_transparent_background_is_no_highlight() -> None:
    """FC6: a background with no colour marks nothing, so no answer is read from it."""
    assert _get_first_run(backgroundColor={}).highlight_color is None
    assert _get_first_run().highlight_color is None


def test_a_coloured_run_keeps_its_text_colour() -> None:
    """FC6: a text colour can mark an answer, so it reaches the agent."""
    run = _get_first_run(foregroundColor={"color": {"rgbColor": {"red": 1}}})

    assert run.text_color == "#ff0000"


def test_black_text_is_the_default_colour() -> None:
    """FC6: black is the colour of unmarked text, so it does not single a choice out."""
    run = _get_first_run(foregroundColor={"color": {"rgbColor": {}}})

    assert run.text_color is None


def test_a_youtube_link_split_across_styled_runs_is_one_video_link() -> None:
    link = "https://www.youtube.com/watch?v=abc123"
    paragraph = _create_paragraph(
        [
            _create_text_part("Watch the ", link={"url": link}),
            _create_text_part("intro", link={"url": link}, bold=True),
            _create_text_part(" video", link={"url": link}),
            _create_text_part("\n"),
        ]
    )

    storyboard = get_storyboard_from_google_doc(_create_document([paragraph]), DOCUMENT_ID)

    videos = [e for e in storyboard.elements if e.kind == ElementKind.VIDEO_LINK]
    assert len(videos) == 1
    assert videos[0].url == link
    assert videos[0].runs == (
        TextRun("Watch the ", link=link),
        TextRun("intro", bold=True, link=link),
        TextRun(" video", link=link),
    )


def test_a_numbered_heading_keeps_its_numbering() -> None:
    document = _create_document([])
    document["tabs"][0]["documentTab"]["lists"] = {
        "kix.n": {"listProperties": {"nestingLevels": [{"glyphType": "DECIMAL"}]}},
        "kix.b": {"listProperties": {"nestingLevels": [{"glyphSymbol": "x"}]}},
    }
    content = document["tabs"][0]["documentTab"]["body"]["content"]
    for list_id in ("kix.n", "kix.b", None):
        fields: dict[str, Any] = {"paragraphStyle": {"namedStyleType": "HEADING_2"}}
        if list_id:
            fields["bullet"] = {"listId": list_id}
        content.append(_create_paragraph([_create_text_part("Photosynthesis\n")], **fields))

    storyboard = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert [(e.kind, e.level, e.ordered) for e in storyboard.elements] == [
        (ElementKind.HEADING, 2, True),
        (ElementKind.HEADING, 2, False),
        (ElementKind.HEADING, 2, False),
    ]


def test_element_ids_are_the_same_for_the_same_revision() -> None:
    document = _get_case("table")

    first = get_storyboard_from_google_doc(document, DOCUMENT_ID)
    second = get_storyboard_from_google_doc(document, DOCUMENT_ID)

    assert first == second


@pytest.mark.parametrize(
    "link",
    [
        f"https://docs.google.com/document/d/{DOC_ID}/edit",
        f"https://docs.google.com/document/u/1/d/{DOC_ID}/edit#heading=h.x",
        f"https://docs.google.com/document/d/{DOC_ID}/edit?tab=t.0",
    ],
)
def test_a_google_doc_link_gives_its_id(link: str) -> None:
    assert get_google_doc_id_or_none(link) == DOC_ID


@pytest.mark.parametrize(
    "link",
    [
        f"https://drive.google.com/file/d/{DOC_ID}/view",
        f"https://docs.google.com/spreadsheets/d/{DOC_ID}/edit",
        f"https://docs.google.com/presentation/d/{DOC_ID}/edit",
        f"https://example.com/document/d/{DOC_ID}",
        f"http://docs.google.com/document/d/{DOC_ID}/edit",
        "https://docs.google.com/document/d/bad%20id/edit",
        "not a link",
    ],
)
def test_a_link_that_is_not_a_google_doc_is_not_recognised(link: str) -> None:
    assert get_google_doc_id_or_none(link) is None


async def test_without_a_drive_connection_the_source_is_not_connected(
    google_credentials: None, test_user: User
) -> None:
    _bind_caller(test_user)

    with pytest.raises(StoryboardSourceNotConnected) as error:
        await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    assert error.value.reader_name == GOOGLE_DOCS_READER_NAME


@pytest.mark.parametrize(("client_id", "client_secret"), [("", "client-secret"), ("client-id", ""), ("", "")])
async def test_without_a_google_client_the_source_is_not_connected(
    test_user: User, test_oauth_token: DriveOAuthToken, client_id: str, client_secret: str
) -> None:
    _bind_caller(test_user)
    settings = MagicMock(GOOGLE_CLIENT_ID=client_id, GOOGLE_CLIENT_SECRET=client_secret)

    with patch("sparkth.plugins.googledrive.storyboard_reader.get_settings", return_value=settings):
        with pytest.raises(StoryboardSourceNotConnected):
            await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)


async def test_a_connected_user_gets_the_storyboard_of_a_doc(connected_user: User) -> None:
    _bind_caller(connected_user)
    get_document = AsyncMock(return_value=_get_case("tabs"))

    with patch.object(GoogleDriveClient, "get_document", get_document):
        storyboard = await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    get_document.assert_awaited_once_with(DOC_ID)
    assert storyboard.title == "Many tabs"
    assert storyboard.document_id == DOCUMENT_ID


async def test_a_token_that_cannot_be_refreshed_means_the_source_is_not_connected(
    google_credentials: None, test_user: User, test_oauth_token: DriveOAuthToken, caplog: pytest.LogCaptureFixture
) -> None:
    _bind_caller(test_user)
    refused = AsyncMock(side_effect=ValueError("Token refresh failed: revoked"))

    with (
        patch("sparkth.plugins.googledrive.storyboard_reader.get_valid_access_token", refused),
        caplog.at_level(logging.WARNING, logger=LOGGER_NAME),
    ):
        with pytest.raises(StoryboardSourceNotConnected):
            await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    assert f"user {test_user.id}" in caplog.text


@pytest.mark.parametrize("failure", [aiohttp.ClientConnectionError("down"), TimeoutError()], ids=["network", "timeout"])
async def test_a_network_failure_makes_the_doc_not_readable(
    connected_user: User, failure: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    _bind_caller(connected_user)
    get_document = AsyncMock(side_effect=failure)

    with (
        patch.object(GoogleDriveClient, "get_document", get_document),
        caplog.at_level(logging.WARNING, logger=LOGGER_NAME),
    ):
        with pytest.raises(StoryboardNotReadable) as error:
            await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    assert error.value.external_id == DOC_ID
    assert type(failure).__name__ in caplog.text


@pytest.mark.parametrize("status", [403, 404, 500])
async def test_a_doc_the_author_cannot_open_is_not_readable(
    connected_user: User, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    _bind_caller(connected_user)
    get_document = AsyncMock(side_effect=GoogleDriveAPIError(status, "refused"))

    with (
        patch.object(GoogleDriveClient, "get_document", get_document),
        caplog.at_level(logging.WARNING, logger=LOGGER_NAME),
    ):
        with pytest.raises(StoryboardNotReadable) as error:
            await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    assert error.value.external_id == DOC_ID
    assert f"status {status}" in caplog.text


async def test_a_doc_id_that_is_not_a_drive_id_is_not_readable(connected_user: User) -> None:
    _bind_caller(connected_user)
    get_document = AsyncMock()

    with patch.object(GoogleDriveClient, "get_document", get_document):
        with pytest.raises(StoryboardNotReadable):
            await get_google_doc_storyboard("../files", DOCUMENT_ID)

    get_document.assert_not_awaited()


async def test_the_title_of_a_google_doc_is_its_drive_name(connected_user: User) -> None:
    _bind_caller(connected_user)
    get_file = AsyncMock(return_value={"id": DOC_ID, "name": "Biology", "mimeType": GOOGLE_DOC_MIME_TYPE})

    with patch.object(GoogleDriveClient, "get_file", get_file):
        title = await get_google_doc_title(DOC_ID)

    assert title == "Biology"


WORD_MIME_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.mark.parametrize("mime_type", [WORD_MIME_TYPE, "application/vnd.google-apps.spreadsheet"])
async def test_a_drive_file_that_is_not_a_google_doc_is_not_a_supported_format(
    connected_user: User, mime_type: str
) -> None:
    _bind_caller(connected_user)
    get_file = AsyncMock(return_value={"id": DOC_ID, "name": "Sheet", "mimeType": mime_type})

    with patch.object(GoogleDriveClient, "get_file", get_file):
        with pytest.raises(StoryboardFormatNotSupported) as error:
            await get_google_doc_title(DOC_ID)

    assert error.value.external_id == DOC_ID
    assert not isinstance(error.value, StoryboardNotReadable)


async def test_a_title_the_author_cannot_open_is_not_readable(connected_user: User) -> None:
    _bind_caller(connected_user)
    get_file = AsyncMock(side_effect=GoogleDriveAPIError(404, "gone"))

    with patch.object(GoogleDriveClient, "get_file", get_file):
        with pytest.raises(StoryboardNotReadable):
            await get_google_doc_title(DOC_ID)


@pytest.mark.parametrize(("mime_type", "extension"), [("image/png", ".png"), ("image/jpeg", ".jpg")])
async def test_an_image_is_fetched_as_a_course_file(connected_user: User, mime_type: str, extension: str) -> None:
    _bind_caller(connected_user)
    element = StoryboardElement("12.2", ElementKind.IMAGE, url=IMAGE_URI)
    download_image = AsyncMock(return_value=(b"bytes", mime_type))

    with patch.object(GoogleDriveClient, "download_image", download_image):
        course_file = await get_google_doc_course_file(element)

    download_image.assert_awaited_once_with(IMAGE_URI)
    assert (course_file.element_id, course_file.file_name, course_file.mime_type, course_file.content) == (
        "12.2",
        f"storyboard-12-2{extension}",
        mime_type,
        b"bytes",
    )


async def test_an_image_the_download_refuses_is_not_readable(connected_user: User) -> None:
    _bind_caller(connected_user)
    element = StoryboardElement("12.2", ElementKind.IMAGE, url="https://evil.example/x.png")
    download_image = AsyncMock(side_effect=GoogleDriveAPIError(400, "Refused to download an image outside Google"))

    with patch.object(GoogleDriveClient, "download_image", download_image):
        with pytest.raises(StoryboardNotReadable) as error:
            await get_google_doc_course_file(element)

    assert error.value.external_id == "12.2"


async def test_an_image_without_an_address_is_not_readable(connected_user: User) -> None:
    _bind_caller(connected_user)
    element = StoryboardElement("12.2", ElementKind.IMAGE)
    download_image = AsyncMock()

    with patch.object(GoogleDriveClient, "download_image", download_image):
        with pytest.raises(StoryboardNotReadable):
            await get_google_doc_course_file(element)

    download_image.assert_not_awaited()


def _read_spacing_of_paragraphs(
    paragraphs: list[dict[str, Any]], named_styles: list[dict[str, Any]]
) -> list[tuple[float | None, float | None, float | None]]:
    """Read paragraphs of a document with ``named_styles``, and get each element's spacing above, below and line."""
    document = _create_document(paragraphs)
    document["tabs"][0]["documentTab"]["namedStyles"] = {"styles": named_styles}
    elements = get_storyboard_from_google_doc(document, DOCUMENT_ID).elements
    return [(element.space_above, element.space_below, element.line_spacing) for element in elements]


def _create_spaced_paragraph(text: str, **paragraph_style: Any) -> dict[str, Any]:
    """Create a paragraph of ``text`` with ``paragraph_style`` as its own paragraph style."""
    return _create_paragraph([_create_text_part(f"{text}\n")], paragraphStyle=paragraph_style)


_SPACED_NAMED_STYLES = [
    {
        "namedStyleType": "NORMAL_TEXT",
        "paragraphStyle": {"spaceBelow": {"magnitude": 8, "unit": "PT"}, "lineSpacing": 116.25},
    },
    {
        "namedStyleType": "HEADING_3",
        "paragraphStyle": {"spaceAbove": {"magnitude": 16, "unit": "PT"}},
    },
]


def test_a_paragraph_without_spacing_of_its_own_takes_the_normal_text_spacing() -> None:
    spacing = _read_spacing_of_paragraphs([_create_spaced_paragraph("Plain")], _SPACED_NAMED_STYLES)

    assert spacing == [(None, 8, 116.25)]


def test_a_paragraph_keeps_the_spacing_it_sets_and_inherits_the_rest() -> None:
    paragraph = _create_spaced_paragraph(
        "Gap",
        namedStyleType="NORMAL_TEXT",
        spaceAbove={"magnitude": 8, "unit": "PT"},
        spaceBelow={"magnitude": 17, "unit": "PT"},
    )

    spacing = _read_spacing_of_paragraphs([paragraph], _SPACED_NAMED_STYLES)

    assert spacing == [(8, 17, 116.25)]


def test_a_paragraph_sets_its_own_line_spacing() -> None:
    paragraph = _create_spaced_paragraph("Tight", lineSpacing=100)

    spacing = _read_spacing_of_paragraphs([paragraph], _SPACED_NAMED_STYLES)

    assert spacing == [(None, 8, 100)]


def test_a_heading_takes_its_named_style_spacing_and_the_normal_text_spacing_it_is_based_on() -> None:
    heading = _create_spaced_paragraph("Week 1", namedStyleType="HEADING_3")

    spacing = _read_spacing_of_paragraphs([heading], _SPACED_NAMED_STYLES)

    assert spacing == [(16, 8, 116.25)]


def test_a_spacing_without_a_magnitude_is_zero() -> None:
    paragraph = _create_spaced_paragraph("Flush", spaceBelow={"unit": "PT"}, spaceAbove={"unit": "PT"})

    spacing = _read_spacing_of_paragraphs([paragraph], _SPACED_NAMED_STYLES)

    assert spacing == [(0, 0, 116.25)]


def test_a_list_item_takes_its_spacing_from_its_paragraph() -> None:
    item = _create_paragraph(
        [_create_text_part("Item\n")],
        paragraphStyle={"spaceBelow": {"magnitude": 2, "unit": "PT"}},
        bullet={"listId": "l1"},
    )

    spacing = _read_spacing_of_paragraphs([item], _SPACED_NAMED_STYLES)

    assert spacing == [(None, 2, 116.25)]


def test_a_document_with_no_named_styles_gives_no_spacing() -> None:
    document = _create_document([_create_spaced_paragraph("Plain")])

    element = get_storyboard_from_google_doc(document, DOCUMENT_ID).elements[0]

    assert (element.space_above, element.space_below, element.line_spacing) == (None, None, None)


def test_the_plugin_registers_the_google_docs_reader() -> None:
    plugin = GoogleDrivePlugin()

    assert (plugin, GOOGLE_DOCS_READER) in list(STORYBOARD_READERS.iter_items())


def test_the_reader_is_labelled_google_docs() -> None:
    assert GOOGLE_DOCS_READER.label == "Google Docs"


def _read_runs_of_a_bold_normal_style(parts: list[dict[str, Any]], named_style: str = "NORMAL_TEXT") -> list[TextRun]:
    """Read one paragraph of a document whose normal text is bold, and get its runs."""
    document = _create_document([_create_paragraph(parts, paragraphStyle={"namedStyleType": named_style})])
    document["tabs"][0]["documentTab"]["namedStyles"] = {
        "styles": [
            {"namedStyleType": "NORMAL_TEXT", "textStyle": {"bold": True}},
            {"namedStyleType": "HEADING_3", "textStyle": {"fontSize": {"magnitude": 13}}},
        ]
    }
    return list(get_storyboard_from_google_doc(document, DOCUMENT_ID).elements[0].runs)


def test_a_run_that_inherits_the_bold_of_its_paragraph_style_is_style_bold() -> None:
    """Text bold through the document's normal style shows bold, as the author sees it."""
    runs = _read_runs_of_a_bold_normal_style(
        [_create_text_part("This module marks the ", bold=False), _create_text_part("beginning\n")]
    )

    assert [(run.text, run.bold, run.style_bold) for run in runs] == [
        ("This module marks the ", False, False),
        ("beginning", False, True),
    ]


def test_a_heading_inherits_the_bold_of_the_normal_style_it_is_based_on() -> None:
    runs = _read_runs_of_a_bold_normal_style([_create_text_part("Week 1\n")], named_style="HEADING_3")

    assert runs[0].style_bold


def test_a_run_in_a_document_with_no_named_styles_is_not_style_bold() -> None:
    assert not _get_first_run().style_bold
    assert _get_first_run(bold=True).bold  # positive control: bold set on the run is still bold
