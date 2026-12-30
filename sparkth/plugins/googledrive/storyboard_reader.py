"""Reads a Google Doc into a storyboard through the Docs API.

The reader keeps the Doc's wording, text styles, links, tables, images and order. A suggested edit that
is not accepted yet is left out when it adds text and kept when it removes text, and each is counted.
Parts of a Doc that a storyboard cannot represent are logged, never silently merged into other content.
"""

# This file was generated with LLM assistance.

import mimetypes
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from typing import Any
from urllib.parse import urlparse

from sparkth.lib.auth import current_user_id
from sparkth.lib.db import session_scope
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.log import get_logger
from sparkth.lib.settings import get_settings
from sparkth.plugins.googledrive.client import GoogleDriveClient
from sparkth.plugins.googledrive.exceptions import GoogleDriveAPIError, GoogleDriveNotConnected
from sparkth.plugins.googledrive.oauth import get_valid_access_token
from sparkth.plugins.storyboard.lib import ElementKind
from sparkth.plugins.storyboard.lib.exceptions import StoryboardNotReadable, StoryboardSourceNotConnected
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
_UNORDERED_GLYPH_TYPES = (None, "", "GLYPH_TYPE_UNSPECIFIED")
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
        StoryboardNotReadable: The caller cannot open the file, or it is not a Google Doc.
    """
    _check_external_id(external_id)
    async with _open_client(external_id) as client:
        drive_file = await client.get_file(external_id)
    if drive_file.get("mimeType") != GOOGLE_DOC_MIME_TYPE:
        raise StoryboardNotReadable(external_id)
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
        document_id, document["title"], document["revisionId"], tuple(elements), len(converter.suggestion_ids)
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
        StoryboardSourceNotConnected: The caller has not connected Google Drive, or Sparkth has no Google client.
        StoryboardNotReadable: The API refuses a request made with the client.
    """
    settings = get_settings()
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise StoryboardSourceNotConnected(GOOGLE_DOCS_READER_NAME)
    try:
        async with session_scope() as session:
            token = await get_valid_access_token(
                session, current_user_id(), settings.GOOGLE_CLIENT_ID, settings.GOOGLE_CLIENT_SECRET
            )
    except GoogleDriveNotConnected as error:
        raise StoryboardSourceNotConnected(GOOGLE_DOCS_READER_NAME) from error
    async with GoogleDriveClient(token) as client:
        try:
            yield client
        except GoogleDriveAPIError as error:
            logger.warning("Google refused to read '%s' with status %s", external_id, error.status_code)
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


class _DocumentConverter:
    """Turns the tabs of one Docs API document into storyboard elements with running ids.

    Attributes:
        suggestion_ids: The ids of the suggested insertions and deletions seen so far.
    """

    def __init__(self, document_id: int) -> None:
        self._document_id = document_id
        self._count = 0
        self._tab: dict[str, Any] = {}
        self.suggestion_ids: set[str] = set()

    def convert_tab(self, tab: dict[str, Any], with_title: bool) -> list[StoryboardElement]:
        """Convert one tab.

        Args:
            tab: The Docs API's JSON for the tab.
            with_title: Whether the tab opens with a level 0 heading of its title.

        Returns:
            The tab's elements in reading order.
        """
        self._tab = tab.get("documentTab", {})
        elements: list[StoryboardElement] = []
        if with_title:
            title = tab.get("tabProperties", {}).get("title", "")
            elements.append(self._create_element(ElementKind.HEADING, runs=(TextRun(title),), level=0))
        elements.extend(self._convert_blocks(self._tab.get("body", {}).get("content", [])))
        return elements

    def _create_element(self, kind: ElementKind, **fields: Any) -> StoryboardElement:
        """Create an element with the next id.

        Args:
            kind: What the element is.
            **fields: The element's other fields.

        Returns:
            The element.
        """
        self._count += 1
        return StoryboardElement(f"{self._document_id}.{self._count}", kind, **fields)

    def _convert_blocks(self, blocks: list[dict[str, Any]]) -> list[StoryboardElement]:
        """Convert the structural elements of a body, a cell or a footnote.

        Args:
            blocks: The Docs API's `content` list.

        Returns:
            The elements in reading order.
        """
        elements: list[StoryboardElement] = []
        for block in blocks:
            if "paragraph" in block:
                elements.extend(self._convert_paragraph(block["paragraph"]))
            elif "table" in block:
                elements.append(self._convert_table(block["table"]))
            elif not any(key in block for key in _EMPTY_BLOCKS):
                logger.warning("A Google Doc block of an unknown kind was not read: %s", sorted(block))
        return elements

    def _convert_table(self, table: dict[str, Any]) -> StoryboardElement:
        """Convert a table, with a child for each of its cells.

        Args:
            table: The Docs API's JSON for the table.

        Returns:
            The table element.
        """
        element = self._create_element(ElementKind.TABLE)
        cells = [
            self._convert_cell(row_index, column_index, cell)
            for row_index, row in enumerate(table.get("tableRows", []))
            for column_index, cell in enumerate(row.get("tableCells", []))
        ]
        return replace(element, children=tuple(cells))

    def _convert_cell(self, row: int, column: int, cell: dict[str, Any]) -> StoryboardElement:
        """Convert a table cell with the content inside it.

        Args:
            row: The cell's row, from 0.
            column: The cell's column, from 0.
            cell: The Docs API's JSON for the cell.

        Returns:
            The cell element, holding its content as children.
        """
        element = self._create_element(ElementKind.TABLE_CELL, row=row, column=column)
        return replace(element, children=tuple(self._convert_blocks(cell.get("content", []))))

    def _convert_paragraph(self, paragraph: dict[str, Any]) -> list[StoryboardElement]:
        """Convert a paragraph, followed by the images, rules, video links and footnotes it holds.

        Args:
            paragraph: The Docs API's JSON for the paragraph.

        Returns:
            The paragraph element, left out when it has no text, then what it holds in order.
        """
        runs: list[TextRun] = []
        pending: list[_Pending] = []
        for part in paragraph.get("elements", []):
            self._read_paragraph_part(part, runs, pending)
        runs = _drop_paragraph_end(runs)
        pending.extend(self._get_positioned_images(paragraph))
        pending.extend(self._get_video_links(runs))
        elements: list[StoryboardElement] = []
        if runs:
            elements.append(self._create_paragraph_element(paragraph, tuple(runs)))
        for create in pending:
            elements.extend(create())
        return elements

    def _create_paragraph_element(self, paragraph: dict[str, Any], runs: tuple[TextRun, ...]) -> StoryboardElement:
        """Create the heading, list item or paragraph element a paragraph is.

        Args:
            paragraph: The Docs API's JSON for the paragraph.
            runs: The paragraph's text.

        Returns:
            The element.
        """
        named_style = paragraph.get("paragraphStyle", {}).get("namedStyleType")
        bullet = paragraph.get("bullet")
        if named_style in _HEADING_LEVELS:
            return self._create_element(ElementKind.HEADING, runs=runs, level=_HEADING_LEVELS[named_style])
        if bullet is not None:
            level = bullet.get("nestingLevel", 0)
            ordered = self._is_ordered(bullet.get("listId"), level)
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

    def _read_paragraph_part(self, part: dict[str, Any], runs: list[TextRun], pending: list[_Pending]) -> None:
        """Read one part of a paragraph into its runs, or into what follows the paragraph.

        Args:
            part: The Docs API's JSON for the paragraph element.
            runs: The runs of the paragraph so far; text parts are added here.
            pending: What follows the paragraph so far; images, rules and footnotes are added here.
        """
        if "textRun" in part:
            run = self._convert_text_run(part["textRun"])
            if run is not None:
                runs.append(run)
        elif "inlineObjectElement" in part:
            self._read_inline_object(part["inlineObjectElement"], pending)
        elif "horizontalRule" in part:
            pending.append(lambda: [self._create_element(ElementKind.HORIZONTAL_RULE)])
        elif "footnoteReference" in part:
            self._read_footnote_reference(part["footnoteReference"], runs, pending)
        elif "person" in part:
            properties = part["person"].get("personProperties", {})
            runs.append(TextRun(properties.get("name") or properties.get("email", "")))
        elif "richLink" in part:
            properties = part["richLink"].get("richLinkProperties", {})
            runs.append(TextRun(properties.get("title", ""), link=properties.get("uri")))
        elif "dateElement" in part:
            runs.append(TextRun(part["dateElement"].get("dateElementProperties", {}).get("displayText", "")))
        elif not any(key in part for key in _EMPTY_PARAGRAPH_PARTS):
            logger.warning("A Google Doc paragraph part of an unknown kind was not read: %s", sorted(part))

    def _convert_text_run(self, text_run: dict[str, Any]) -> TextRun | None:
        """Convert a text run, counting its suggestions.

        - A run an unaccepted suggestion inserts is left out; one it deletes is kept.

        Args:
            text_run: The Docs API's JSON for the text run.

        Returns:
            The run, or None when a suggestion inserts it.
        """
        insertions = text_run.get("suggestedInsertionIds", [])
        self.suggestion_ids.update(insertions, text_run.get("suggestedDeletionIds", []))
        if insertions:
            return None
        style = text_run.get("textStyle", {})
        return TextRun(
            text_run.get("content", ""),
            bold=style.get("bold", False),
            italic=style.get("italic", False),
            underline=style.get("underline", False),
            strikethrough=style.get("strikethrough", False),
            link=style.get("link", {}).get("url"),
        )

    def _read_inline_object(self, inline_element: dict[str, Any], pending: list[_Pending]) -> None:
        """Read an inline object into an image that follows the paragraph.

        - An object an unaccepted suggestion inserts is left out and counted.

        Args:
            inline_element: The Docs API's JSON for the inline object element.
            pending: What follows the paragraph so far; the image is added here.
        """
        insertions = inline_element.get("suggestedInsertionIds", [])
        self.suggestion_ids.update(insertions, inline_element.get("suggestedDeletionIds", []))
        if insertions:
            return
        properties = self._tab.get("inlineObjects", {}).get(inline_element.get("inlineObjectId"), {})
        embedded = properties.get("inlineObjectProperties", {}).get("embeddedObject", {})
        pending.append(partial(self._create_images, embedded))

    def _get_positioned_images(self, paragraph: dict[str, Any]) -> list[_Pending]:
        """Get the images of the objects positioned on a paragraph.

        Args:
            paragraph: The Docs API's JSON for the paragraph.

        Returns:
            One image creator for each positioned object.
        """
        objects = self._tab.get("positionedObjects", {})
        found: list[_Pending] = []
        for object_id in paragraph.get("positionedObjectIds", []):
            properties = objects.get(object_id, {}).get("positionedObjectProperties", {})
            embedded = properties.get("embeddedObject", {})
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
        """Get the video link elements of the runs that link to YouTube.

        Args:
            runs: The paragraph's runs.

        Returns:
            One video link creator for each such run.
        """
        return [partial(self._create_video_links, run) for run in runs if run.link and _YOUTUBE_LINK.match(run.link)]

    def _create_video_links(self, run: TextRun) -> list[StoryboardElement]:
        """Create the video link element of a run.

        Args:
            run: A run that links to YouTube.

        Returns:
            The video link, whose address is the run's link.
        """
        return [self._create_element(ElementKind.VIDEO_LINK, runs=(run,), url=run.link)]

    def _read_footnote_reference(self, reference: dict[str, Any], runs: list[TextRun], pending: list[_Pending]) -> None:
        """Read a footnote reference into a marker run and the footnote's content after the paragraph.

        Args:
            reference: The Docs API's JSON for the footnote reference.
            runs: The runs of the paragraph so far; the marker is added here.
            pending: What follows the paragraph so far; the footnote's content is added here.
        """
        marker = f"[{reference.get('footnoteNumber', '')}]"
        runs.append(TextRun(marker))
        footnote = self._tab.get("footnotes", {}).get(reference.get("footnoteId"), {})
        pending.append(lambda: _prefix_first_runs(self._convert_blocks(footnote.get("content", [])), marker))


def _prefix_first_runs(elements: list[StoryboardElement], marker: str) -> list[StoryboardElement]:
    """Put a footnote's marker in front of the text of its first element that has text.

    Args:
        elements: The footnote's elements.
        marker: The marker the reference carries in the text.

    Returns:
        The elements, the first one with text starting with the marker.
    """
    for index, element in enumerate(elements):
        if element.runs:
            marked = replace(element, runs=(TextRun(f"{marker} "), *element.runs))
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
