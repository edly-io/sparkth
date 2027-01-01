"""Lists the elements of a storyboard as the lines the agent reads."""

# This file was generated with LLM assistance.

from collections.abc import Sequence

from sparkth.plugins.storyboard.answer_marks import get_marked_text_color_or_none, has_marked_underline
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement, TextRun

# The kinds whose listing line carries a level after the kind.
_LEVELLED_KINDS = frozenset({ElementKind.HEADING, ElementKind.LIST_ITEM})


def _get_run_text(run: TextRun) -> str:
    """Get a run's text with its formatting marked up.

    The text is wrapped, innermost first, in italic, bold, underline, text colour, highlight and link. A link's own
    underline and blue text colour are left unmarked, because Google Docs stores them on every link.

    Args:
        run: The run.

    Returns:
        The text, as `*italic*`, `**bold**`, `[underlined]…[/underlined]`, `[colour #rrggbb]…[/colour]`,
        `[highlight #rrggbb]…[/highlight]` or `[text](url)` where the run has them.
    """
    text = run.text
    if run.italic:
        text = f"*{text}*"
    if run.bold:
        text = f"**{text}**"
    if has_marked_underline(run):
        text = f"[underlined]{text}[/underlined]"
    text_color = get_marked_text_color_or_none(run)
    if text_color is not None:
        text = f"[colour {text_color}]{text}[/colour]"
    if run.highlight_color is not None:
        text = f"[highlight {run.highlight_color}]{text}[/highlight]"
    if run.link is not None:
        text = f"[{text}]({run.link})"
    return text


def _get_listing_line(element: StoryboardElement) -> str:
    """Get the line that lists one element, without its indent.

    Args:
        element: The element.

    Returns:
        The line, as `[<id>] <kind>[ <level>]: <text>`, or the form its kind has; a cell that spans more than one row or
        column ends with its spans.
    """
    if element.kind == ElementKind.TABLE_CELL:
        spans = (
            f", spans {element.row_span} rows and {element.column_span} columns"
            if element.row_span > 1 or element.column_span > 1
            else ""
        )
        return f"[{element.id}] cell row {element.row} column {element.column}{spans}"
    if element.kind == ElementKind.TABLE:
        return f"[{element.id}] table"
    if element.kind == ElementKind.IMAGE:
        return f"[{element.id}] image: {element.alt_text or ''}".rstrip()
    if element.kind == ElementKind.VIDEO_LINK:
        return f"[{element.id}] video link: {element.url or ''}".rstrip()
    kind = element.kind.value.replace("_", " ")
    level = f" {element.level}" if element.kind in _LEVELLED_KINDS and element.level is not None else ""
    return f"[{element.id}] {kind}{level}: {''.join(_get_run_text(run) for run in element.runs)}".rstrip()


def _get_listing_lines(elements: Sequence[StoryboardElement], depth: int) -> list[str]:
    """Get the lines that list elements and everything nested in them, two spaces of indent per depth.

    Args:
        elements: The sibling elements, in reading order.
        depth: How deeply the elements are nested.

    Returns:
        The lines, each element followed by its children.
    """
    lines: list[str] = []
    for element in elements:
        lines.append("  " * depth + _get_listing_line(element))
        lines.extend(_get_listing_lines(element.children, depth + 1))
    return lines


def get_element_listing_lines(elements: Sequence[StoryboardElement]) -> list[str]:
    """Get the lines that list elements and everything nested in them, from the top level.

    Args:
        elements: The top-level elements, in reading order.

    Returns:
        The lines, each element followed by its children.
    """
    return _get_listing_lines(elements, 0)


def get_document_listing(storyboard: Storyboard) -> list[str]:
    """Get the lines that list one storyboard, headed by its title and revision.

    Args:
        storyboard: The storyboard as it was read.

    Returns:
        The header line, then one line per element.
    """
    header = f'Document {storyboard.document_id} "{storyboard.title}" (revision {storyboard.revision})'
    if storyboard.unaccepted_suggestions:
        header += f", {storyboard.unaccepted_suggestions} unaccepted suggestions left out"
    return [header, *get_element_listing_lines(storyboard.elements)]
