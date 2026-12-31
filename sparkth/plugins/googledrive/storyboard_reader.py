"""Reads a Google Doc into a storyboard through the Docs API.

The reader keeps the Doc's wording, text styles, links, tables, images and order. A suggested edit that
is not accepted yet is left out when it adds text and kept when it removes text, and each is counted.
A table keeps its merged cells: a merged cell is one element with its spans, and the covered cells inside its
span are not elements.
Parts of a Doc that a storyboard cannot represent are named on the storyboard, never silently merged or dropped.
"""

# This file was generated with LLM assistance.

import mimetypes
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from itertools import groupby
from typing import Any, NamedTuple
from urllib.parse import urlparse

import aiohttp

from sparkth.lib.auth import current_user_id
from sparkth.lib.db import session_scope
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.log import get_logger
from sparkth.lib.settings import get_settings
from sparkth.plugins.googledrive.client import GoogleDriveClient
from sparkth.plugins.googledrive.exceptions import GoogleDriveAPIError, GoogleDriveNotConnected
from sparkth.plugins.googledrive.oauth import get_valid_access_token
from sparkth.plugins.storyboard.lib import ElementKind
from sparkth.plugins.storyboard.lib.exceptions import (
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.types import CourseFile, Storyboard, StoryboardElement, TextRun

logger = get_logger(__name__)

# The name the reader registers under.
GOOGLE_DOCS_READER_NAME = "google-docs"

# The Drive media type of a Google Doc.
GOOGLE_DOC_MIME_TYPE = "application/vnd.google-apps.document"

_DOCS_HOST = "docs.google.com"
_DOC_PATH = re.compile(r"^/document/(?:u/\d+/)?d/([^/]+)")
_YOUTUBE_LINK = re.compile(r"^https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch|embed/)|youtu\.be/)")
_HEADING_LEVELS = {
    "TITLE": 0,
    "HEADING_1": 1,
    "HEADING_2": 2,
    "HEADING_3": 3,
    "HEADING_4": 4,
    "HEADING_5": 5,
    "HEADING_6": 6,
}
# The text colour of a run that has no colour of its own.
_BLACK = "#000000"
_UNORDERED_GLYPH_TYPES = (None, "", "GLYPH_TYPE_UNSPECIFIED")
# The keys that place a paragraph part or a block in its tab, which say nothing about what it is.
_POSITION_KEYS = ("startIndex", "endIndex")
# Paragraph parts that carry no content of their own.
_EMPTY_PARAGRAPH_PARTS = ("pageBreak", "columnBreak", "autoText")
# Blocks that carry no content of their own.
_EMPTY_BLOCKS = ("sectionBreak", "tableOfContents")

_Pending = Callable[[], list[StoryboardElement]]


def get_google_doc_id_or_none(link: str) -> str | None:
    """Get the id of the Google Doc a link opens.

    - A link to a Drive file, a Sheet, a Slide, another host, or over `http` is not a Google Doc.

    Args:
        link: The link the author pasted.

    Returns:
        The document's id, or None when the link does not open a Google Doc.
    """
    parsed = urlparse(link.strip())
    if parsed.scheme != "https" or parsed.hostname != _DOCS_HOST:
        return None
    match = _DOC_PATH.match(parsed.path)
    if match is None:
        return None
    try:
        return GoogleDriveClient._validate_id(match.group(1))
    except ValueError:
        return None


async def get_google_doc_title(external_id: str) -> str:
    """Get the title of a Google Doc, which proves the caller can open it.

    Args:
        external_id: The document's Drive id.

    Returns:
        The document's name in Drive.

    Raises:
        StoryboardSourceNotConnected: The caller has not connected Google Drive.
        StoryboardNotReadable: The caller cannot open the file.
        StoryboardFormatNotSupported: The file is not a Google Doc.
    """
    _check_external_id(external_id)
    async with _open_client(external_id) as client:
        drive_file = await client.get_file(external_id)
    if drive_file.get("mimeType") != GOOGLE_DOC_MIME_TYPE:
        raise StoryboardFormatNotSupported(external_id)
    return str(drive_file["name"])


async def get_google_doc_storyboard(external_id: str, document_id: int) -> Storyboard:
    """Get a Google Doc as a storyboard.

    Args:
        external_id: The document's Drive id.
        document_id: The id of the attached document the storyboard is read for.

    Returns:
        The storyboard at the Doc's current revision.

    Raises:
        StoryboardSourceNotConnected: The caller has not connected Google Drive.
        StoryboardNotReadable: The caller cannot open the Doc.
    """
    _check_external_id(external_id)
    async with _open_client(external_id) as client:
        document = await client.get_document(external_id)
    return get_storyboard_from_google_doc(document, document_id)


async def get_google_doc_course_file(element: StoryboardElement) -> CourseFile:
    """Get the image of a storyboard element as a course file.

    Args:
        element: An image element read from a Google Doc.

    Returns:
        The image's bytes with its media type, named after the element.

    Raises:
        StoryboardSourceNotConnected: The caller has not connected Google Drive.
        StoryboardNotReadable: The element has no image address, or the image cannot be downloaded.
    """
    if element.url is None:
        raise StoryboardNotReadable(element.id)
    async with _open_client(element.id) as client:
        content, mime_type = await client.download_image(element.url)
    extension = mimetypes.guess_extension(mime_type) or ""
    file_name = f"storyboard-{element.id.replace('.', '-')}{extension}"
    return CourseFile(element.id, file_name, mime_type, content)


def get_storyboard_from_google_doc(document: dict[str, Any], document_id: int) -> Storyboard:
    """Convert a Docs API document into a storyboard.

    - Tabs are read depth first, a child tab after its parent; with more than one tab each opens with its title.

    Args:
        document: The Docs API's JSON for the document, with its tabs and suggestions inline.
        document_id: The id of the attached document, which prefixes every element id.

    Returns:
        The storyboard, with the same element ids for the same revision.
    """
    converter = _DocumentConverter(document_id)
    tabs = _get_tabs_depth_first(document.get("tabs", []))
    elements: list[StoryboardElement] = []
    for tab in tabs:
        elements.extend(converter.convert_tab(tab, len(tabs) > 1))
    return Storyboard(
        document_id,
        document["title"],
        document["revisionId"],
        tuple(elements),
        len(converter.suggestion_ids),
        tuple(converter.unread_parts),
    )


def _check_external_id(external_id: str) -> None:
    """Check that an external id can be a Drive id.

    Args:
        external_id: The id to check.

    Raises:
        StoryboardNotReadable: The id cannot be a Drive id.
    """
    try:
        GoogleDriveClient._validate_id(external_id)
    except ValueError as error:
        logger.warning("Google Docs id '%s' is not a Drive id", external_id)
        raise StoryboardNotReadable(external_id) from error


@asynccontextmanager
async def _open_client(external_id: str) -> AsyncIterator[GoogleDriveClient]:
    """Open a Drive client for the current caller, turning the API's refusals into the reader's errors.

    Args:
        external_id: What is being read, for the error that names it.

    Yields:
        A client holding a valid access token of the current caller.

    Raises:
        StoryboardSourceNotConnected: The caller has not connected Google Drive, their connection can no longer
            be refreshed, or Sparkth has no Google client.
        StoryboardNotReadable: The API refuses a request made with the client, or cannot be reached.
    """
    settings = get_settings()
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise StoryboardSourceNotConnected(GOOGLE_DOCS_READER_NAME)
    user_id = current_user_id()
    try:
        async with session_scope() as session:
            token = await get_valid_access_token(
                session, user_id, settings.GOOGLE_CLIENT_ID, settings.GOOGLE_CLIENT_SECRET
            )
    except GoogleDriveNotConnected as error:
        raise StoryboardSourceNotConnected(GOOGLE_DOCS_READER_NAME) from error
    except ValueError as error:
        logger.warning("Google Drive token of user %s cannot be refreshed: %s", user_id, error)
        raise StoryboardSourceNotConnected(GOOGLE_DOCS_READER_NAME) from error
    async with GoogleDriveClient(token) as client:
        try:
            yield client
        except GoogleDriveAPIError as error:
            logger.warning("Google refused to read '%s' with status %s", external_id, error.status_code)
            raise StoryboardNotReadable(external_id) from error
        except (aiohttp.ClientError, TimeoutError) as error:
            logger.warning("Google could not be reached to read '%s': %s %s", external_id, type(error).__name__, error)
            raise StoryboardNotReadable(external_id) from error


def _get_tabs_depth_first(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Get every tab, each followed by its child tabs.

    Args:
        tabs: The tabs at one level, with their `childTabs`.

    Returns:
        The tabs in reading order.
    """
    found: list[dict[str, Any]] = []
    for tab in tabs:
        found.append(tab)
        found.extend(_get_tabs_depth_first(tab.get("childTabs", [])))
    return found


class _Span(NamedTuple):
    """The grid positions one table cell takes up, from its first position.

    Attributes:
        row: The row of the cell's first position, from 0.
        column: The column of the cell's first position, from 0.
        row_span: How many rows the cell takes up.
        column_span: How many columns the cell takes up.
    """

    row: int
    column: int
    row_span: int
    column_span: int

    def covers(self, row: int, column: int) -> bool:
        """Check whether a grid position lies inside the span, apart from its first position.

        Args:
            row: The position's row, from 0.
            column: The position's column, from 0.

        Returns:
            True for a position the cell takes up besides the one it sits at.
        """
        return (
            (row, column) != (self.row, self.column)
            and self.row <= row < self.row + self.row_span
            and self.column <= column < self.column + self.column_span
        )


class _DocumentConverter:
    """Turns the tabs of one Docs API document into storyboard elements with running ids.

    Attributes:
        suggestion_ids: The ids of the suggested edits seen so far.
        unread_parts: What could not be represented, each as its kind and place.
    """

    def __init__(self, document_id: int) -> None:
        self._document_id = document_id
        self._count = 0
        self._tab: dict[str, Any] = {}
        self.suggestion_ids: set[str] = set()
        self.unread_parts: list[str] = []

    def convert_tab(self, tab: dict[str, Any], with_title: bool) -> list[StoryboardElement]:
        """Convert one tab.

        Args:
            tab: The Docs API's JSON for the tab.
            with_title: Whether the tab opens with a level 0 heading of its title.

        Returns:
            The tab's elements in reading order.
        """
        self._tab = tab.get("documentTab", {})
        title = tab.get("tabProperties", {}).get("title", "")
        elements: list[StoryboardElement] = []
        if with_title:
            elements.append(self._create_element(ElementKind.HEADING, runs=(TextRun(title),), level=0))
        elements.extend(self._convert_blocks(self._tab.get("body", {}).get("content", [])))
        self._record_headers_and_footers(title)
        return elements

    def _record_headers_and_footers(self, tab_title: str) -> None:
        """Record each header and footer of the current tab that holds something.

        Args:
            tab_title: The tab's title, to name its place.
        """
        for key, label in (("headers", "header"), ("footers", "footer")):
            for section in self._tab.get(key, {}).values():
                if _has_content(section.get("content", [])):
                    self._record_unread(f"{label} of tab '{tab_title}'")

    def _record_unread(self, description: str) -> None:
        """Record a part that cannot be represented, and log it.

        Args:
            description: The part's kind and place.
        """
        logger.warning("A Google Doc part was not read: %s", description)
        self.unread_parts.append(description)

    def _get_next_id(self) -> str:
        """Get the id the next element will have.

        Returns:
            The id, which names the place of whatever is read next.
        """
        return f"{self._document_id}.{self._count + 1}"

    def _create_element(self, kind: ElementKind, **fields: Any) -> StoryboardElement:
        """Create an element with the next id.

        Args:
            kind: What the element is.
            **fields: The element's other fields.

        Returns:
            The element.
        """
        element = StoryboardElement(self._get_next_id(), kind, **fields)
        self._count += 1
        return element

    def _is_inserted(self, node: dict[str, Any]) -> bool:
        """Check whether an unaccepted suggestion inserts a node, counting every suggestion it carries.

        Args:
            node: The Docs API's JSON for anything a suggestion can insert or delete.

        Returns:
            True when a suggestion inserts it; one that only deletes it is kept.
        """
        insertions = [
            *node.get("suggestedInsertionIds", []),
            *([node["suggestedInsertionId"]] if "suggestedInsertionId" in node else []),
        ]
        self.suggestion_ids.update(insertions, node.get("suggestedDeletionIds", []))
        return bool(insertions)

    def _convert_blocks(self, blocks: list[dict[str, Any]]) -> list[StoryboardElement]:
        """Convert the structural elements of a body, a cell or a footnote.

        - Text a suggestion's paragraph break ends is joined to the paragraph after it.

        Args:
            blocks: The Docs API's `content` list.

        Returns:
            The elements in reading order.
        """
        elements: list[StoryboardElement] = []
        carried: list[TextRun] = []
        for block in blocks:
            if "paragraph" in block:
                found, carried = self._convert_paragraph(block["paragraph"], carried)
                elements.extend(found)
                continue
            elements.extend(self._create_carried_paragraph(carried))
            carried = []
            elements.extend(self._convert_other_block(block))
        elements.extend(self._create_carried_paragraph(carried))
        return elements

    def _create_carried_paragraph(self, carried: list[TextRun]) -> list[StoryboardElement]:
        """Create the paragraph for text that no later paragraph in its block takes in.

        Args:
            carried: The text still waiting for a paragraph.

        Returns:
            The paragraph, or nothing when there is no text.
        """
        return [self._create_element(ElementKind.PARAGRAPH, runs=tuple(carried))] if carried else []

    def _convert_other_block(self, block: dict[str, Any]) -> list[StoryboardElement]:
        """Convert a block that is not a paragraph.

        Args:
            block: The Docs API's JSON for the block.

        Returns:
            The table, or nothing for a block with no content of its own or one a suggestion inserts.
        """
        if "table" in block:
            return [] if self._is_inserted(block["table"]) else [self._convert_table(block["table"])]
        if not any(key in block for key in _EMPTY_BLOCKS):
            self._record_unread(f"{_get_kind(block)} in {self._get_next_id()}")
        return []

    def _convert_table(self, table: dict[str, Any]) -> StoryboardElement:
        """Convert a table, with a child for each of its cells.

        - A row or a cell a suggestion inserts is left out, and the cells after it move up.
        - A merged cell is one child that keeps its spans; the covered cells inside its span are not children.
        - A covered cell that holds content gives its content to the cell it is covered by, after that cell's own.

        Args:
            table: The Docs API's JSON for the table.

        Returns:
            The table element.
        """
        element = self._create_element(ElementKind.TABLE)
        rows = [
            [cell for cell in row.get("tableCells", []) if not self._is_inserted(cell)]
            for row in table.get("tableRows", [])
            if not self._is_inserted(row)
        ]
        cells: list[StoryboardElement] = []
        spans: list[_Span] = []
        for row, (row_cells, row_columns) in enumerate(zip(rows, _get_cell_columns(rows, table.get("columns", 0)))):
            for index, (cell, column) in enumerate(zip(row_cells, row_columns)):
                if column is None:
                    # Only a row that lists its covered cells has one, and it sits at the column of its index.
                    self._give_content_to_covering_cell(cells, _get_covering_index(spans, row, index), cell)
                    continue
                cells.append(self._convert_cell(row, column, cell))
                spans.append(_Span(row, column, *_get_cell_spans(cell)))
        return replace(element, children=tuple(cells))

    def _give_content_to_covering_cell(
        self, cells: list[StoryboardElement], covering_index: int, covered_cell: dict[str, Any]
    ) -> None:
        """Convert the content of a covered cell and add it after the content of the cell that covers it.

        A covered cell that holds only empty paragraphs adds nothing and takes no id.

        Args:
            cells: The cells converted so far, of which the covering cell is one; it is replaced in place.
            covering_index: The position in `cells` of the cell that covers the covered cell.
            covered_cell: The Docs API's JSON for the covered cell.
        """
        blocks = covered_cell.get("content", [])
        if not _has_content(blocks):
            return
        covering = cells[covering_index]
        cells[covering_index] = replace(covering, children=(*covering.children, *self._convert_blocks(blocks)))

    def _convert_cell(self, row: int, column: int, cell: dict[str, Any]) -> StoryboardElement:
        """Convert a table cell with the content inside it.

        Args:
            row: The cell's row, from 0.
            column: The cell's column, from 0.
            cell: The Docs API's JSON for the cell.

        Returns:
            The cell element, holding its content as children, and the spans of a merged cell.
        """
        row_span, column_span = _get_cell_spans(cell)
        element = self._create_element(
            ElementKind.TABLE_CELL, row=row, column=column, row_span=row_span, column_span=column_span
        )
        return replace(element, children=tuple(self._convert_blocks(cell.get("content", []))))

    def _convert_paragraph(
        self, paragraph: dict[str, Any], carried: list[TextRun]
    ) -> tuple[list[StoryboardElement], list[TextRun]]:
        """Convert a paragraph, followed by the images, rules, video links and footnotes it holds.

        - A paragraph break a suggestion inserted ends nothing yet: its text goes on to the next paragraph.

        Args:
            paragraph: The Docs API's JSON for the paragraph.
            carried: Text of the paragraph before, whose end a suggestion inserted.

        Returns:
            The elements in order, the paragraph left out when it has no text, and the text to carry on.
        """
        runs = list(carried)
        pending: list[_Pending] = []
        unread: list[str] = []
        parts = paragraph.get("elements", [])
        for part in parts:
            self._read_paragraph_part(part, runs, pending, unread)
        pending.extend(self._get_positioned_images(paragraph))
        if _ends_with_inserted_break(parts):
            return self._create_following(pending), runs
        runs = _drop_paragraph_end(runs)
        pending.extend(self._get_video_links(runs))
        place = self._get_next_id()
        elements: list[StoryboardElement] = []
        if runs:
            elements.append(self._create_paragraph_element(paragraph, tuple(runs)))
        for kind in unread:
            self._record_unread(f"{kind} in {place}")
        return elements + self._create_following(pending), []

    def _create_following(self, pending: list[_Pending]) -> list[StoryboardElement]:
        """Create the elements that follow a paragraph.

        Args:
            pending: What each part of the paragraph that is not text creates.

        Returns:
            The elements, in order.
        """
        elements: list[StoryboardElement] = []
        for create in pending:
            elements.extend(create())
        return elements

    def _create_paragraph_element(self, paragraph: dict[str, Any], runs: tuple[TextRun, ...]) -> StoryboardElement:
        """Create the heading, list item or paragraph element a paragraph is.

        Args:
            paragraph: The Docs API's JSON for the paragraph.
            runs: The paragraph's text.

        Returns:
            The element; a heading in a list keeps whether the list is numbered.
        """
        named_style = paragraph.get("paragraphStyle", {}).get("namedStyleType")
        bullet = paragraph.get("bullet")
        level = 0 if bullet is None else bullet.get("nestingLevel", 0)
        ordered = bullet is not None and self._is_ordered(bullet.get("listId"), level)
        if named_style in _HEADING_LEVELS:
            return self._create_element(
                ElementKind.HEADING, runs=runs, level=_HEADING_LEVELS[named_style], ordered=ordered
            )
        if bullet is not None:
            return self._create_element(ElementKind.LIST_ITEM, runs=runs, level=level, ordered=ordered)
        return self._create_element(ElementKind.PARAGRAPH, runs=runs)

    def _is_ordered(self, list_id: str | None, level: int) -> bool:
        """Check whether a list numbers its items at a nesting level.

        Args:
            list_id: The id of the list in the tab.
            level: The nesting level of the item.

        Returns:
            True when the level has a glyph type other than none or unspecified.
        """
        levels = self._tab.get("lists", {}).get(list_id, {}).get("listProperties", {}).get("nestingLevels", [])
        if level >= len(levels):
            return False
        return levels[level].get("glyphType") not in _UNORDERED_GLYPH_TYPES

    def _read_paragraph_part(
        self, part: dict[str, Any], runs: list[TextRun], pending: list[_Pending], unread: list[str]
    ) -> None:
        """Read one part of a paragraph into its runs, or into what follows the paragraph.

        - A part an unaccepted suggestion inserts is left out.

        Args:
            part: The Docs API's JSON for the paragraph element.
            runs: The runs of the paragraph so far; text parts are added here.
            pending: What follows the paragraph so far; images, rules and footnotes are added here.
            unread: The kinds of the parts that cannot be represented; they are added here.
        """
        kind = _get_kind(part)
        body = part.get(kind, {})
        if kind in _EMPTY_PARAGRAPH_PARTS or self._is_inserted(body):
            return
        if kind == "textRun":
            runs.append(_create_run(body))
        elif kind == "inlineObjectElement":
            pending.append(partial(self._create_images, self._get_inline_object(body)))
        elif kind == "horizontalRule":
            pending.append(lambda: [self._create_element(ElementKind.HORIZONTAL_RULE)])
        elif kind == "footnoteReference":
            self._read_footnote_reference(body, runs, pending)
        elif kind == "person":
            properties = body.get("personProperties", {})
            runs.append(TextRun(properties.get("name") or properties.get("email", "")))
        elif kind == "richLink":
            properties = body.get("richLinkProperties", {})
            runs.append(TextRun(properties.get("title", ""), link=properties.get("uri")))
        elif kind == "dateElement":
            runs.append(TextRun(body.get("dateElementProperties", {}).get("displayText", "")))
        else:
            unread.append(kind)

    def _get_inline_object(self, inline_element: dict[str, Any]) -> dict[str, Any]:
        """Get the embedded object an inline object element points to.

        Args:
            inline_element: The Docs API's JSON for the inline object element.

        Returns:
            The embedded object, empty when the tab does not hold it.
        """
        properties = self._tab.get("inlineObjects", {}).get(inline_element.get("inlineObjectId"), {})
        embedded: dict[str, Any] = properties.get("inlineObjectProperties", {}).get("embeddedObject", {})
        return embedded

    def _get_positioned_images(self, paragraph: dict[str, Any]) -> list[_Pending]:
        """Get the images of the objects positioned on a paragraph.

        - An object an unaccepted suggestion inserts is left out; the suggestions that change them are counted.

        Args:
            paragraph: The Docs API's JSON for the paragraph.

        Returns:
            One image creator for each positioned object.
        """
        self.suggestion_ids.update(paragraph.get("suggestedPositionedObjectIds", {}))
        objects = self._tab.get("positionedObjects", {})
        found: list[_Pending] = []
        for object_id in paragraph.get("positionedObjectIds", []):
            positioned = objects.get(object_id, {})
            if self._is_inserted(positioned):
                continue
            embedded = positioned.get("positionedObjectProperties", {}).get("embeddedObject", {})
            found.append(partial(self._create_images, embedded))
        return found

    def _create_images(self, embedded: dict[str, Any]) -> list[StoryboardElement]:
        """Create the image element of an embedded object.

        Args:
            embedded: The Docs API's JSON for the embedded object.

        Returns:
            The image, with no address when the object has none, such as a drawing.
        """
        url = embedded.get("imageProperties", {}).get("contentUri")
        alt_text = embedded.get("description") or embedded.get("title") or None
        return [self._create_element(ElementKind.IMAGE, url=url, alt_text=alt_text)]

    def _get_video_links(self, runs: list[TextRun]) -> list[_Pending]:
        """Get the video link elements of the YouTube links in a paragraph.

        - Runs next to each other that share one link are one video link.

        Args:
            runs: The paragraph's runs.

        Returns:
            One video link creator for each such link.
        """
        return [
            partial(self._create_video_links, tuple(group), link)
            for link, group in groupby(runs, key=lambda run: run.link)
            if link and _YOUTUBE_LINK.match(link)
        ]

    def _create_video_links(self, runs: tuple[TextRun, ...], link: str) -> list[StoryboardElement]:
        """Create the video link element of the runs of one link.

        Args:
            runs: The runs that carry the link.
            link: The link to a YouTube video.

        Returns:
            The video link, whose address is the link.
        """
        return [self._create_element(ElementKind.VIDEO_LINK, runs=runs, url=link)]

    def _read_footnote_reference(self, reference: dict[str, Any], runs: list[TextRun], pending: list[_Pending]) -> None:
        """Read a footnote reference into a superscript number and the footnote's content after the paragraph.

        Args:
            reference: The Docs API's JSON for the footnote reference.
            runs: The runs of the paragraph so far; the number is added here.
            pending: What follows the paragraph so far; the footnote's content is added here.
        """
        number = TextRun(reference.get("footnoteNumber", ""), superscript=True)
        runs.append(number)
        footnote = self._tab.get("footnotes", {}).get(reference.get("footnoteId"), {})
        pending.append(lambda: _prefix_first_runs(self._convert_blocks(footnote.get("content", [])), number))


def _get_kind(node: dict[str, Any]) -> str:
    """Get what a block or a paragraph part is, from its one key that is not a position.

    Args:
        node: The Docs API's JSON for a block or a paragraph part.

    Returns:
        The key naming its kind, or the keys joined when there are several.
    """
    return ", ".join(sorted(key for key in node if key not in _POSITION_KEYS))


def _get_hex_color_or_none(optional_color: dict[str, Any]) -> str | None:
    """Get an optional Docs API colour as `#rrggbb`.

    - A colour with no `color` is transparent, and has no hex form.
    - A missing red, green or blue component is read as 0.

    Args:
        optional_color: The Docs API's JSON for the `OptionalColor`.

    Returns:
        The colour as `#rrggbb`, or None when it is transparent.
    """
    rgb = optional_color.get("color", {}).get("rgbColor")
    if rgb is None:
        return None
    return "#" + "".join(f"{round(rgb.get(name, 0) * 255):02x}" for name in ("red", "green", "blue"))


def _create_run(text_run: dict[str, Any]) -> TextRun:
    """Create a run from a text run.

    Args:
        text_run: The Docs API's JSON for the text run.

    Returns:
        The run with its text, styles, colours and link; black text has no text colour.
    """
    style = text_run.get("textStyle", {})
    text_color = _get_hex_color_or_none(style.get("foregroundColor", {}))
    return TextRun(
        text_run.get("content", ""),
        bold=style.get("bold", False),
        italic=style.get("italic", False),
        underline=style.get("underline", False),
        strikethrough=style.get("strikethrough", False),
        superscript=style.get("baselineOffset") == "SUPERSCRIPT",
        subscript=style.get("baselineOffset") == "SUBSCRIPT",
        link=style.get("link", {}).get("url"),
        highlight_color=_get_hex_color_or_none(style.get("backgroundColor", {})),
        text_color=None if text_color == _BLACK else text_color,
    )


def _ends_with_inserted_break(parts: list[dict[str, Any]]) -> bool:
    """Check whether a suggestion inserts the line break that ends a paragraph.

    Args:
        parts: The Docs API's paragraph elements.

    Returns:
        True when the last part is an inserted run ending in a line break.
    """
    if not parts or "textRun" not in parts[-1]:
        return False
    text_run = parts[-1]["textRun"]
    return text_run.get("content", "").endswith("\n") and bool(text_run.get("suggestedInsertionIds"))


def _get_cell_spans(cell: dict[str, Any]) -> tuple[int, int]:
    """Get how many rows and columns a table cell takes up.

    Args:
        cell: The Docs API's JSON for the cell.

    Returns:
        The row span and the column span, each 1 for a cell that is not merged.
    """
    style = cell.get("tableCellStyle", {})
    return style.get("rowSpan", 1), style.get("columnSpan", 1)


def _get_cell_columns(rows: list[list[dict[str, Any]]], column_count: int) -> list[list[int | None]]:
    """Get the column of every listed cell of a table, or None for a cell at a covered position.

    - A row that lists as many cells as the table has columns lists its covered cells too: cell `i` sits at column `i`.
    - A row that lists fewer leaves its covered cells out: each cell takes the next column no earlier span covers.

    Args:
        rows: The cells each row lists, after the cells a suggestion inserts are left out.
        column_count: How many columns the table has, or 0 when the Doc does not say.

    Returns:
        For each row, the column of each of its cells, in the order the row lists them.
    """
    spans: list[_Span] = []
    placed: list[list[int | None]] = []
    for row, cells in enumerate(rows):
        columns: list[int | None] = []
        next_column = 0
        lists_covered_cells = len(cells) == column_count
        for index, cell in enumerate(cells):
            column = index if lists_covered_cells else _get_free_column(spans, row, next_column)
            if lists_covered_cells and any(span.covers(row, column) for span in spans):
                columns.append(None)
                continue
            spans.append(_Span(row, column, *_get_cell_spans(cell)))
            columns.append(column)
            next_column = column + 1
        placed.append(columns)
    return placed


def _get_free_column(spans: list[_Span], row: int, first_column: int) -> int:
    """Get the first column of a row, from a column on, that no span covers.

    Args:
        spans: The spans of the cells placed so far.
        row: The row, from 0.
        first_column: The column to start looking from.

    Returns:
        The column.
    """
    column = first_column
    while any(span.covers(row, column) for span in spans):
        column += 1
    return column


def _get_covering_index(spans: list[_Span], row: int, column: int) -> int:
    """Get which of the spans covers a grid position.

    Args:
        spans: The spans of the cells placed so far, in placement order.
        row: The position's row, from 0.
        column: The position's column, from 0.

    Returns:
        The index of the first span that covers the position.
    """
    return next(index for index, span in enumerate(spans) if span.covers(row, column))


def _has_content(blocks: list[dict[str, Any]]) -> bool:
    """Check whether blocks, such as a header's or a covered table cell's, hold anything an author can see.

    Args:
        blocks: The Docs API's `content` list.

    Returns:
        True for a table, or a paragraph with text or any part that is not text.
    """
    for block in blocks:
        if "table" in block:
            return True
        for part in block.get("paragraph", {}).get("elements", []):
            if "textRun" not in part or part["textRun"].get("content", "").strip():
                return True
    return False


def _prefix_first_runs(elements: list[StoryboardElement], marker: TextRun) -> list[StoryboardElement]:
    """Put a footnote's number in front of the text of its first element that has text.

    Args:
        elements: The footnote's elements.
        marker: The superscript number the reference carries in the text.

    Returns:
        The elements, the first one with text starting with the number.
    """
    for index, element in enumerate(elements):
        if element.runs:
            marked = replace(element, runs=(marker, *element.runs))
            return [*elements[:index], marked, *elements[index + 1 :]]
    return elements


def _drop_paragraph_end(runs: list[TextRun]) -> list[TextRun]:
    """Drop the line break that ends a paragraph, and the runs that hold nothing else.

    Args:
        runs: The paragraph's runs.

    Returns:
        The runs without the final line break, and without a run left empty by it.
    """
    if runs and runs[-1].text.endswith("\n"):
        trimmed = replace(runs[-1], text=runs[-1].text[:-1])
        runs = [*runs[:-1], trimmed] if trimmed.text else runs[:-1]
    return runs


# The reader the plugin registers.
GOOGLE_DOCS_READER = StoryboardReader(
    GOOGLE_DOCS_READER_NAME,
    gettext_noop("Google Docs"),
    get_google_doc_id_or_none,
    get_google_doc_title,
    get_google_doc_storyboard,
    get_google_doc_course_file,
)
