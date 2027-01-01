"""Reads a Google Doc into a storyboard through the Docs API.

The reader keeps the Doc's wording, text styles, links, tables, images and order. A suggested edit that
is not accepted yet is left out when it adds text and kept when it removes text, and each is counted.
A table keeps its merged cells: a merged cell is one element with its spans, and the covered cells inside its
span are not elements. A table row that fits neither way Docs writes a table's cells is returned as unread.
Parts of a Doc that a storyboard cannot represent are named on the storyboard, never silently merged or dropped.
"""

# This file was generated with LLM assistance.

import mimetypes
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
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


class _Spacing(NamedTuple):
    """The spacing a paragraph has, named as the fields of the element it becomes.

    Attributes:
        space_above: The space above the paragraph in points, or None when no style sets it.
        space_below: The space below the paragraph in points, or None when no style sets it.
        line_spacing: The line spacing as a percentage, or None when no style sets it.
    """

    space_above: float | None
    space_below: float | None
    line_spacing: float | None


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


@dataclass
class _PlacedCell:
    """A table cell at its place on the grid, with the cells that sit at positions it covers.

    Attributes:
        row: The row of the cell's first position, from 0, counting every row the Docs API lists.
        column: The column of the cell's first position, from 0, counting every cell the Docs API lists.
        cell: The Docs API's JSON for the cell.
        covered: The cells the Doc lists at positions this cell covers, in reading order.
    """

    row: int
    column: int
    cell: dict[str, Any]
    covered: list["_PlacedCell"] = field(default_factory=list)

    @property
    def span(self) -> _Span:
        """The grid positions the cell takes up."""
        return _Span(self.row, self.column, *_get_cell_spans(self.cell))


class _Placement(NamedTuple):
    """Where every cell of a table sits on its grid.

    Attributes:
        cells: The cells that no other cell covers, in reading order.
        unmatched_rows: The rows, from 0, whose cells fit neither way Docs writes a table's cells.
    """

    cells: list[_PlacedCell]
    unmatched_rows: list[int]


class _InsertedParts(NamedTuple):
    """The rows and cells of a table that an unaccepted suggestion inserts.

    Attributes:
        rows: The inserted rows, from 0.
        cells: The row and column of each inserted cell.
    """

    rows: frozenset[int]
    cells: frozenset[tuple[int, int]]

    def has(self, placed: _PlacedCell) -> bool:
        """Check whether a cell is inserted, or sits in an inserted row.

        Args:
            placed: The cell and its place.

        Returns:
            True when the cell is left out.
        """
        return placed.row in self.rows or (placed.row, placed.column) in self.cells

    def get_row(self, row: int) -> int:
        """Get a row's number once the inserted rows are left out.

        Args:
            row: The row, from 0, counting every row the Docs API lists.

        Returns:
            The row, from 0, among the rows that are kept.
        """
        return row - sum(1 for inserted in self.rows if inserted < row)

    def get_column(self, row: int, column: int) -> int:
        """Get a column's number once the inserted cells of its row are left out.

        Args:
            row: The cell's row, from 0, counting every row the Docs API lists.
            column: The cell's column, from 0, counting every cell the Docs API lists.

        Returns:
            The column, from 0, among the cells that are kept.
        """
        return column - sum(1 for inserted_row, inserted in self.cells if inserted_row == row and inserted < column)

    def get_row_span(self, row: int, row_span: int) -> int:
        """Get how many rows a cell takes up once the inserted rows are left out.

        Args:
            row: The cell's row, from 0, counting every row the Docs API lists.
            row_span: The cell's row span as the Docs API gives it.

        Returns:
            The number of kept rows the cell takes up.
        """
        return row_span - sum(1 for inserted in self.rows if row <= inserted < row + row_span)

    def get_column_span(self, row: int, column: int, column_span: int) -> int:
        """Get how many columns a cell takes up once the inserted cells of its row are left out.

        Args:
            row: The cell's row, from 0, counting every row the Docs API lists.
            column: The cell's column, from 0, counting every cell the Docs API lists.
            column_span: The cell's column span as the Docs API gives it.

        Returns:
            The number of kept columns the cell takes up.
        """
        inserted_columns = (inserted for inserted_row, inserted in self.cells if inserted_row == row)
        return column_span - sum(1 for inserted in inserted_columns if column <= inserted < column + column_span)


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

        - Cells are placed on the table as the Docs API lists it; then a row or a cell a suggestion inserts is
          left out, and the cells after it move up.
        - A merged cell is one child that keeps its spans; the covered cells inside its span are not children.
        - A covered cell that holds content gives its content to the cell it is covered by, after that cell's own.
        - A row that fits neither way Docs writes a table's cells is placed as if covered cells were left out, and
          returned as unread.

        Args:
            table: The Docs API's JSON for the table.

        Returns:
            The table element.
        """
        element = self._create_element(ElementKind.TABLE)
        raw_rows = table.get("tableRows", [])
        placement = _get_placed_cells([row.get("tableCells", []) for row in raw_rows], table.get("columns", 0))
        inserted = self._get_inserted_parts(raw_rows, placement.cells)
        for row in placement.unmatched_rows:
            if row not in inserted.rows:
                self._record_unread(f"table row {row + 1} that does not match its merged cells in {element.id}")
        cells = [self._convert_cell(head, inserted) for head in placement.cells if not inserted.has(head)]
        return replace(element, children=tuple(cells))

    def _get_inserted_parts(self, rows: list[dict[str, Any]], heads: list[_PlacedCell]) -> _InsertedParts:
        """Get the rows and cells of a table that an unaccepted suggestion inserts, counting their suggestions.

        Args:
            rows: The Docs API's JSON for each row of the table.
            heads: The cells of the table that no other cell covers, with the cells they cover.

        Returns:
            The inserted rows and cells.
        """
        inserted_rows = frozenset(index for index, row in enumerate(rows) if self._is_inserted(row))
        placed = [cell for head in heads for cell in (head, *head.covered)]
        inserted_cells = frozenset((cell.row, cell.column) for cell in placed if self._is_inserted(cell.cell))
        return _InsertedParts(inserted_rows, inserted_cells)

    def _convert_cell(self, head: _PlacedCell, inserted: _InsertedParts) -> StoryboardElement:
        """Convert a table cell with the content inside it, and the content of the cells it covers.

        Args:
            head: The cell, its place and the cells it covers.
            inserted: The rows and cells a suggestion inserts, which are left out.

        Returns:
            The cell element, holding its content as children, and the spans of a merged cell.
        """
        row_span, column_span = _get_cell_spans(head.cell)
        element = self._create_element(
            ElementKind.TABLE_CELL,
            row=inserted.get_row(head.row),
            column=inserted.get_column(head.row, head.column),
            row_span=inserted.get_row_span(head.row, row_span),
            column_span=inserted.get_column_span(head.row, head.column, column_span),
        )
        children = self._convert_blocks(head.cell.get("content", []))
        for covered in head.covered:
            if not inserted.has(covered):
                children.extend(self._convert_covered_content(covered.cell))
        return replace(element, children=tuple(children))

    def _convert_covered_content(self, covered_cell: dict[str, Any]) -> list[StoryboardElement]:
        """Convert the content of a covered cell.

        A covered cell that holds only empty paragraphs adds nothing and takes no id, but its suggestions are counted.

        Args:
            covered_cell: The Docs API's JSON for the covered cell.

        Returns:
            The elements of its content.
        """
        blocks = covered_cell.get("content", [])
        if _has_content(blocks):
            return self._convert_blocks(blocks)
        for block in blocks:
            for part in block.get("paragraph", {}).get("elements", []):
                self._is_inserted(part.get(_get_kind(part), {}))
        return []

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
        style_bold = self._is_style_bold(paragraph)
        for part in parts:
            self._read_paragraph_part(part, runs, pending, unread, style_bold)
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
        spacing = self._get_spacing(paragraph)._asdict()
        bullet = paragraph.get("bullet")
        level = 0 if bullet is None else bullet.get("nestingLevel", 0)
        ordered = bullet is not None and self._is_ordered(bullet.get("listId"), level)
        if named_style in _HEADING_LEVELS:
            return self._create_element(
                ElementKind.HEADING, runs=runs, level=_HEADING_LEVELS[named_style], ordered=ordered, **spacing
            )
        if bullet is not None:
            return self._create_element(ElementKind.LIST_ITEM, runs=runs, level=level, ordered=ordered, **spacing)
        return self._create_element(ElementKind.PARAGRAPH, runs=runs, **spacing)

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

    def _get_named_style(self, paragraph: dict[str, Any], style_key: str) -> dict[str, Any]:
        """Get the settings a paragraph's named style gives, over the normal style it is based on.

        Args:
            paragraph: The Docs API's JSON for the paragraph.
            style_key: Which settings to get: `textStyle` or `paragraphStyle`.

        Returns:
            The settings of the normal text style, each replaced by the paragraph's named style's own.
        """
        styles = {
            style.get("namedStyleType"): style.get(style_key, {})
            for style in self._tab.get("namedStyles", {}).get("styles", [])
        }
        named = paragraph.get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        return {**styles.get("NORMAL_TEXT", {}), **styles.get(named, {})}

    def _is_style_bold(self, paragraph: dict[str, Any]) -> bool:
        """Check whether a paragraph's named style makes its text bold, through the normal style it is based on too.

        Args:
            paragraph: The Docs API's JSON for the paragraph.

        Returns:
            True when the paragraph's named style, or the normal text style under it, is bold.
        """
        return bool(self._get_named_style(paragraph, "textStyle").get("bold", False))

    def _get_spacing(self, paragraph: dict[str, Any]) -> _Spacing:
        """Get the spacing of a paragraph: its own, else its named style's, else the normal text style's.

        Args:
            paragraph: The Docs API's JSON for the paragraph.

        Returns:
            The spacing above, below and between lines; a part no style sets is None, and a space with no magnitude
            is 0.
        """
        settings = {**self._get_named_style(paragraph, "paragraphStyle"), **paragraph.get("paragraphStyle", {})}
        return _Spacing(
            _get_space_or_none(settings.get("spaceAbove")),
            _get_space_or_none(settings.get("spaceBelow")),
            settings.get("lineSpacing"),
        )

    def _read_paragraph_part(
        self,
        part: dict[str, Any],
        runs: list[TextRun],
        pending: list[_Pending],
        unread: list[str],
        style_bold: bool = False,
    ) -> None:
        """Read one part of a paragraph into its runs, or into what follows the paragraph.

        - A part an unaccepted suggestion inserts is left out.

        Args:
            part: The Docs API's JSON for the paragraph element.
            runs: The runs of the paragraph so far; text parts are added here.
            pending: What follows the paragraph so far; images, rules and footnotes are added here.
            unread: The kinds of the parts that cannot be represented; they are added here.
            style_bold: Whether the paragraph's style makes its text bold.
        """
        kind = _get_kind(part)
        body = part.get(kind, {})
        if kind in _EMPTY_PARAGRAPH_PARTS or self._is_inserted(body):
            return
        if kind == "textRun":
            runs.append(_create_run(body, style_bold))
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


def _get_space_or_none(dimension: dict[str, Any] | None) -> float | None:
    """Get the points a Docs API dimension holds.

    Args:
        dimension: The Docs API's JSON for the space, or None when no style sets it.

    Returns:
        The magnitude in points, 0 when the dimension has none, or None when there is no dimension.
    """
    if dimension is None:
        return None
    magnitude: float = dimension.get("magnitude", 0)
    return magnitude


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


def _create_run(text_run: dict[str, Any], style_bold: bool = False) -> TextRun:
    """Create a run from a text run.

    Args:
        text_run: The Docs API's JSON for the text run.
        style_bold: Whether the run's paragraph style makes it bold; a run that sets bold itself keeps its own.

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
        style_bold=style_bold and "bold" not in style,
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
    row_span: int = style.get("rowSpan", 1)
    column_span: int = style.get("columnSpan", 1)
    return row_span, column_span


def _get_placed_cells(rows: list[list[dict[str, Any]]], column_count: int) -> _Placement:
    """Place the cells of a table on its grid, in either way Docs writes them.

    - A row that lists as many cells as the table has columns lists its covered cells too: cell `i` sits at column `i`.
    - Any other row leaves its covered cells out: each cell takes the next column no earlier span covers. Such a
      row must fill every column its cells and the earlier spans take up, or it is an unmatched row.

    Args:
        rows: The cells each row lists, as the Docs API lists them.
        column_count: How many columns the table has, or 0 when the Doc does not say.

    Returns:
        The cells no other cell covers, each with the cells it covers, and the rows that fit neither way.
    """
    heads: list[_PlacedCell] = []
    unmatched_rows: list[int] = []
    for row, cells in enumerate(rows):
        lists_covered_cells = len(cells) == column_count
        next_column = 0
        for index, cell in enumerate(cells):
            column = index if lists_covered_cells else _get_free_column(heads, row, next_column)
            placed = _PlacedCell(row, column, cell)
            covering = _get_covering_head_or_none(heads, row, column)
            if covering is None:
                heads.append(placed)
            else:
                covering.covered.append(placed)
            next_column = column + 1
        if column_count and not lists_covered_cells and _get_taken_columns(heads, row) != set(range(column_count)):
            unmatched_rows.append(row)
    return _Placement(heads, unmatched_rows)


def _get_free_column(heads: list[_PlacedCell], row: int, first_column: int) -> int:
    """Get the first column of a row, from a column on, that no cell covers.

    Args:
        heads: The cells placed so far that no other cell covers.
        row: The row, from 0.
        first_column: The column to start looking from.

    Returns:
        The column.
    """
    column = first_column
    while _get_covering_head_or_none(heads, row, column) is not None:
        column += 1
    return column


def _get_covering_head_or_none(heads: list[_PlacedCell], row: int, column: int) -> _PlacedCell | None:
    """Get the cell that covers a grid position.

    Args:
        heads: The cells placed so far that no other cell covers.
        row: The position's row, from 0.
        column: The position's column, from 0.

    Returns:
        The first cell whose span covers the position, or None when no cell does.
    """
    return next((head for head in heads if head.span.covers(row, column)), None)


def _get_taken_columns(heads: list[_PlacedCell], row: int) -> set[int]:
    """Get the columns of a row that a cell sits at or covers.

    Args:
        heads: The cells placed so far that no other cell covers.
        row: The row, from 0.

    Returns:
        The columns, including any past the end of the table.
    """
    return {
        column
        for head in heads
        for column in range(head.span.column, head.span.column + head.span.column_span)
        if head.span.row <= row < head.span.row + head.span.row_span
    }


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
