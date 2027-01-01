"""The values a storyboard reader returns and a course writer returns or consumes."""

# This file was generated with LLM assistance.

from dataclasses import dataclass

from sparkth.plugins.storyboard.constants import COURSE_FILE_PLACEHOLDER_PREFIX
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.schemas import StoryboardFlag


@dataclass(frozen=True)
class TextRun:
    """A stretch of text that shares one style.

    Attributes:
        text: The characters of the run.
        bold: Whether the run is bold.
        italic: Whether the run is italic.
        underline: Whether the run is underlined.
        strikethrough: Whether the run is struck through.
        superscript: Whether the run is raised above the line, such as the 2 of "mc2".
        subscript: Whether the run is lowered below the line, such as the 2 of "H2O".
        link: The address the run links to, or None when it links nowhere.
        highlight_color: The run's background colour as `#rrggbb`, or None when it has none.
        text_color: The run's text colour as `#rrggbb`, or None for the default black.
        style_bold: Whether the run is bold only because its paragraph's style is; it shows bold but never marks an
            answer, because every run of that style has it.
    """

    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikethrough: bool = False
    superscript: bool = False
    subscript: bool = False
    link: str | None = None
    highlight_color: str | None = None
    text_color: str | None = None
    style_bold: bool = False


@dataclass(frozen=True)
class StoryboardElement:
    """One part of a storyboard document: a heading, a paragraph, a table, an image and so on.

    Attributes:
        id: The element's id, `<document_id>.<n>`, with n counting every element in reading order from 1.
        kind: What the element is.
        runs: The styled text of the element, in order.
        children: The elements inside this one: a table's cells, or a cell's paragraphs and list items.
        level: A heading's level (0 for a title, 1-6 for headings) or a list item's nesting from 0.
        ordered: Whether a list item, or a heading that is part of a list, is numbered.
        row: A table cell's row, from 0.
        column: A table cell's column, from 0.
        row_span: How many rows a table cell covers.
        column_span: How many columns a table cell covers.
        url: A video link's target, or an image's address, which can stop working soon after the read.
        alt_text: An image's description.
        space_above: The space above a paragraph, heading or list item in points, or None when the document sets none.
        space_below: The space below a paragraph, heading or list item in points, or None when the document sets none.
        line_spacing: The line spacing of a paragraph, heading or list item as a percentage (100 is single spacing), or
            None when the document sets none.
    """

    id: str
    kind: ElementKind
    runs: tuple[TextRun, ...] = ()
    children: tuple["StoryboardElement", ...] = ()
    level: int | None = None
    ordered: bool = False
    row: int | None = None
    column: int | None = None
    row_span: int = 1
    column_span: int = 1
    url: str | None = None
    alt_text: str | None = None
    space_above: float | None = None
    space_below: float | None = None
    line_spacing: float | None = None

    @property
    def text(self) -> str:
        """The element's text, with its runs joined.

        Returns:
            The text of every run, in order, without separators.
        """
        return "".join(run.text for run in self.runs)


@dataclass(frozen=True)
class Storyboard:
    """A storyboard document as read at one revision.

    Attributes:
        document_id: The id of the attached document the storyboard was read from.
        title: The document's title.
        revision: The document's revision at the time it was read.
        elements: The document's top-level elements, in reading order.
        unaccepted_suggestions: How many suggested edits in the document are still unaccepted.
        unread_parts: What the reader could not represent, each as its kind and place, such as "equation in 12.7".
    """

    document_id: int
    title: str
    revision: str
    elements: tuple[StoryboardElement, ...]
    unaccepted_suggestions: int = 0
    unread_parts: tuple[str, ...] = ()

    @property
    def all_elements(self) -> tuple[StoryboardElement, ...]:
        """Every element of the storyboard, depth first, in reading order.

        Returns:
            The top-level elements, each followed by all the elements nested in it.
        """
        return tuple(_get_descendants(self.elements))


def _get_descendants(elements: tuple[StoryboardElement, ...]) -> list[StoryboardElement]:
    """Get each element followed by everything nested in it, depth first.

    Args:
        elements: The elements to walk, in reading order.

    Returns:
        The elements and all their nested elements, in reading order.
    """
    found: list[StoryboardElement] = []
    for element in elements:
        found.append(element)
        found.extend(_get_descendants(element.children))
    return found


@dataclass(frozen=True)
class CourseFile:
    """A file a course carries, such as an image from the storyboard.

    Attributes:
        element_id: The id of the storyboard element the file comes from.
        file_name: The file's name.
        mime_type: The file's media type, such as `image/png`.
        content: The file's bytes.
    """

    element_id: str
    file_name: str
    mime_type: str
    content: bytes

    @property
    def placeholder(self) -> str:
        """The src a rendered image carries until the uploaded file's path replaces it.

        Returns:
            The placeholder prefix followed by the element's id.
        """
        return f"{COURSE_FILE_PLACEHOLDER_PREFIX}{self.element_id}"


@dataclass(frozen=True)
class CreatedCourse:
    """A course a writer created.

    Attributes:
        course_key: The course's key in the LMS.
        url: The address of the course outline in the LMS's authoring app.
        hidden_from_learners: Whether learners cannot see the course yet.
    """

    course_key: str
    url: str
    hidden_from_learners: bool


@dataclass(frozen=True)
class RenderedHtml:
    """The HTML rendered from storyboard elements, with the files it needs.

    Attributes:
        html: The HTML, with each image as a placeholder `src` until the uploaded file's path replaces it.
        file_element_ids: The ids of the image elements the HTML holds placeholders for, in order, each once.
    """

    html: str
    file_element_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FidelityReport:
    """What the fidelity check found in a course outline.

    Attributes:
        errors: What the agent must fix before the outline can be shown, each as a sentence naming the element.
        flags: What the check raised for the author's attention; none changes the outline.
    """

    errors: tuple[str, ...]
    flags: tuple[StoryboardFlag, ...]
