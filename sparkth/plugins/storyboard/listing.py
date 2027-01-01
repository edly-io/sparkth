"""Lists the elements of a storyboard, and the nodes that failed, as the lines the agent reads."""

# This file was generated with LLM assistance.

from collections.abc import Sequence

from sparkth.plugins.storyboard.answer_marks import get_marked_text_color_or_none, has_marked_underline
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.schemas import FailedNode
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.references import get_element_text, get_self_and_descendants
from sparkth.plugins.storyboard.types import ChunkRanges

# The most characters of an element's text that a line of the course map or of the module list shows.
_MAP_TEXT_LIMIT = 80

# How many top-level elements open a storyboard as its front matter, whose tables the course map lists in full.
_FRONT_MATTER_SIZE = 10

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


def _get_document_header(storyboard: Storyboard) -> str:
    """Get the line that heads a storyboard's listing: its document, title and revision.

    Args:
        storyboard: The storyboard as it was read.

    Returns:
        The header line, which also names the unaccepted suggestions left out, when there are any.
    """
    header = f'Document {storyboard.document_id} "{storyboard.title}" (revision {storyboard.revision})'
    if storyboard.unaccepted_suggestions:
        header += f", {storyboard.unaccepted_suggestions} unaccepted suggestions left out"
    return header


def _get_short_text(element: StoryboardElement) -> str:
    """Get the start of an element's text on one line.

    Args:
        element: The element.

    Returns:
        The element's text, or the text of what it holds, with its whitespace collapsed and cut at the limit.
    """
    return " ".join(get_element_text(element).split())[:_MAP_TEXT_LIMIT]


def _get_course_map_line(element: StoryboardElement) -> str:
    """Get the line of the course map that shows one element.

    Args:
        element: The element.

    Returns:
        A heading as its listing line, which is not cut; any other element as `[<id>] <kind>: <the start of its text>`.
    """
    if element.kind == ElementKind.HEADING:
        return _get_listing_line(element)
    kind = element.kind.value.replace("_", " ")
    return f"[{element.id}] {kind}: {_get_short_text(element)}".rstrip()


def _get_course_map_lines(storyboard: Storyboard) -> list[str]:
    """Get the lines of one storyboard's part of the course map, after its header.

    A table of the front matter is listed in full, each cell with its id, because the course's title and details are
    often in one, and the agent cites the cell that holds each.

    Args:
        storyboard: The storyboard as it was read.

    Returns:
        A line for the first element of the storyboard, for each heading at any depth and for each top-level table, in
        reading order; each table of the front matter with every element it holds.
    """
    top_level_ids = {element.id for element in storyboard.elements}
    first_id = storyboard.elements[0].id if storyboard.elements else None
    front_tables = [
        element for element in storyboard.elements[:_FRONT_MATTER_SIZE] if element.kind == ElementKind.TABLE
    ]
    in_front_tables = {part.id for table in front_tables for part in get_self_and_descendants(table)}
    lines: list[str] = []
    for element in storyboard.all_elements:
        if element in front_tables:
            lines.extend(get_element_listing_lines([element]))
        elif element.id not in in_front_tables and (
            element.id == first_id
            or element.kind == ElementKind.HEADING
            or (element.kind == ElementKind.TABLE and element.id in top_level_ids)
        ):
            lines.append(_get_course_map_line(element))
    return lines


def get_course_map_lines(storyboards: Sequence[Storyboard]) -> list[str]:
    """Get the lines that map the storyboards: where each heading and each table is.

    Args:
        storyboards: The storyboards as they were read, in attachment order.

    Returns:
        For each storyboard its header line, then a line for its first element, for each heading at any depth, without
        its children, and for each top-level table with the start of its whole text; a table of the front matter is
        listed in full.
    """
    return [
        line
        for storyboard in storyboards
        for line in (_get_document_header(storyboard), *_get_course_map_lines(storyboard))
    ]


def get_module_list_lines(ranges: ChunkRanges) -> list[str]:
    """Get the lines that list the modules of a course, each named by its first element.

    Args:
        ranges: The top-level elements of each chunk; the first chunk is the course settings and is not listed.

    Returns:
        One line per module, `Module <n>: [<id>] <the start of the first element's text>`.
    """
    return [
        f"Module {number}: [{chunk[0].id}] {_get_short_text(chunk[0])}"
        for number, chunk in enumerate(ranges.chunks[1:], start=1)
    ]


def join_with_reasons(nodes: Sequence[FailedNode], budget: int) -> str:
    """Join failed nodes, each followed by its reason while the reasons fit in the space left.

    Args:
        nodes: The failed nodes.
        budget: How many characters the reasons may add to the keys.

    Returns:
        The keys, with the reasons that fit; a reason that does not fit is left out.
    """
    parts: list[str] = []
    for node in nodes:
        part = node.key
        if node.reason and len(node.reason) + 2 <= budget:
            part = f"{node.key}: {node.reason}"
            budget -= len(node.reason) + 2
        parts.append(part)
    return ", ".join(parts)
