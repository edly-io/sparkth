"""Tests for the Google Docs storyboard reader."""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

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
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.exceptions import StoryboardNotReadable, StoryboardSourceNotConnected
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
        "A paragraph that is ",
        "Another new ",
        "A picture nobody accepted yet: ",
    ]
    assert not any(element.kind == ElementKind.IMAGE for element in storyboard.elements)
    assert storyboard.unaccepted_suggestions == 5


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


def test_a_footnote_follows_its_paragraph_under_its_marker() -> None:
    storyboard = get_storyboard_from_google_doc(_get_case("footnotes"), DOCUMENT_ID)

    assert [(e.id, e.text) for e in storyboard.elements] == [
        ("12.1", "A claim here.[1]"),
        ("12.2", "[1] The source of the claim."),
    ]


def test_a_part_of_an_unknown_kind_is_logged_and_a_known_empty_one_is_not(caplog: pytest.LogCaptureFixture) -> None:
    unknown = _create_document([{"someFutureBlock": {}}])
    known = _create_document([{"sectionBreak": {}}, {"tableOfContents": {"content": []}}])

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        assert get_storyboard_from_google_doc(known, DOCUMENT_ID).elements == ()
        assert caplog.records == []
        assert get_storyboard_from_google_doc(unknown, DOCUMENT_ID).elements == ()

    assert "someFutureBlock" in caplog.text


def test_a_paragraph_part_of_an_unknown_kind_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    unknown = _create_document([{"paragraph": {"elements": [{"equation": {}}]}}])
    known = _create_document([{"paragraph": {"elements": [{"pageBreak": {}}]}}])

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        get_storyboard_from_google_doc(known, DOCUMENT_ID)
        assert caplog.records == []
        get_storyboard_from_google_doc(unknown, DOCUMENT_ID)

    assert "equation" in caplog.text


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
    bind_current_user_id(cast(int, test_user.id))

    with pytest.raises(StoryboardSourceNotConnected) as error:
        await get_google_doc_storyboard(DOC_ID, DOCUMENT_ID)

    assert error.value.reader_name == GOOGLE_DOCS_READER_NAME


@pytest.mark.parametrize(("client_id", "client_secret"), [("", "client-secret"), ("client-id", ""), ("", "")])
async def test_without_a_google_client_the_source_is_not_connected(
    test_user: User, test_oauth_token: DriveOAuthToken, client_id: str, client_secret: str
) -> None:
    bind_current_user_id(cast(int, test_user.id))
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


async def test_a_drive_file_that_is_not_a_google_doc_is_not_readable(connected_user: User) -> None:
    _bind_caller(connected_user)
    get_file = AsyncMock(
        return_value={"id": DOC_ID, "name": "Sheet", "mimeType": "application/vnd.google-apps.spreadsheet"}
    )

    with patch.object(GoogleDriveClient, "get_file", get_file):
        with pytest.raises(StoryboardNotReadable):
            await get_google_doc_title(DOC_ID)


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


def test_the_plugin_registers_the_google_docs_reader() -> None:
    plugin = GoogleDrivePlugin()

    assert (plugin, GOOGLE_DOCS_READER) in list(STORYBOARD_READERS.iter_items())


def test_the_reader_is_labelled_google_docs() -> None:
    assert GOOGLE_DOCS_READER.label == "Google Docs"
