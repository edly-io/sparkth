"""Renders storyboard elements into LMS-neutral XHTML."""

# This file was generated with LLM assistance.

import itertools
import re
from collections.abc import Callable, Mapping, Sequence
from html import escape
from urllib.parse import parse_qs, urlsplit

from sparkth.plugins.storyboard.constants import COURSE_FILE_PLACEHOLDER_PREFIX
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.schemas import (
    ElementReference,
)
from sparkth.plugins.storyboard.lib.types import RenderedHtml, StoryboardElement, TextRun
from sparkth.plugins.storyboard.references import get_referenced_element, is_storable_run_text

_WEB_LINK_SCHEMES = frozenset({"http", "https", "mailto"})


_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)


_YOUTUBE_SHORT_HOST = "youtu.be"


# The first path segments of a YouTube address that is followed by the video's id.
_YOUTUBE_ID_PATH_KINDS = frozenset({"embed", "shorts", "live", "v"})


_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]+")


_YOUTUBE_EMBED_URL = "https://www.youtube.com/embed/"


# A start time written as seconds (`90`) or as hours, minutes and seconds (`1h2m3s`, `1m30s`, `90s`).
_START_TIME = re.compile(r"(?:(?P<hours>\d+)h)?(?:(?P<minutes>\d+)m)?(?:(?P<seconds>\d+)s?)?")


_IFRAME_WIDTH = 560


_IFRAME_HEIGHT = 315


# The tags of the character styles of a run, outermost first.
_RUN_TAGS = (
    ("bold", "strong"),
    ("italic", "em"),
    ("underline", "u"),
    ("strikethrough", "s"),
    ("superscript", "sup"),
    ("subscript", "sub"),
)


# The characters inside a run that start a new line.
_LINE_BREAKS = ("\n", "\u000b")


# The heading tags a storyboard heading maps to: a title and a first level heading are both h2, the deepest is h6.
_FIRST_HEADING_TAG = 2


_LAST_HEADING_TAG = 6


def is_web_link(link: str) -> bool:
    """Check whether a link is one Sparkth keeps as a link: a web or mail address.

    Args:
        link: The address a run links to.

    Returns:
        True when the address has a scheme Sparkth keeps as a web link, whatever its case; otherwise False.
    """
    try:
        return urlsplit(link.strip()).scheme.lower() in _WEB_LINK_SCHEMES
    except ValueError:
        return False


def _get_run_html(run: TextRun) -> str:
    """Get a run as HTML, with its text escaped and its styles as tags.

    Args:
        run: The run.

    Returns:
        The run's text with each line break as `<br/>`, inside a tag for each style the run has; bold from the
        paragraph's style is bold too.
    """
    text = escape(run.text, quote=False)
    for line_break in _LINE_BREAKS:
        text = text.replace(line_break, "<br/>")
    for field, tag in reversed(_RUN_TAGS):
        if getattr(run, field) or (field == "bold" and run.style_bold):
            text = f"<{tag}>{text}</{tag}>"
    return text


def _get_web_link_or_none(run: TextRun) -> str | None:
    """Get the address a run links to, when Sparkth keeps it.

    Args:
        run: The run.

    Returns:
        The address without surrounding whitespace, or None when the run links nowhere or not to a web address.
    """
    if run.link is None or not is_web_link(run.link):
        return None
    return run.link.strip()


def _get_runs_html(runs: Sequence[TextRun]) -> str:
    """Get runs as HTML, with the neighbours that share a link inside one anchor.

    Args:
        runs: The runs, in order.

    Returns:
        The HTML of the runs.
    """
    parts: list[str] = []
    for link, group in itertools.groupby(runs, _get_web_link_or_none):
        inner = "".join(_get_run_html(run) for run in group)
        parts.append(inner if link is None else f'<a href="{escape(link, quote=True)}">{inner}</a>')
    return "".join(parts)


def _get_start_seconds_or_none(text: str) -> int | None:
    """Get the seconds a YouTube start time names.

    Args:
        text: The time as `90`, `90s`, `1m30s` or `1h2m3s`.

    Returns:
        The seconds, or None when the text is not a time or names no time after the start.
    """
    match = _START_TIME.fullmatch(text)
    if match is None or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (hours * 60 + minutes) * 60 + seconds or None


def _get_youtube_id_or_none(url: str) -> tuple[str, dict[str, list[str]]] | None:
    """Get the id of the video a YouTube address names, with the address's query.

    Args:
        url: The address.

    Returns:
        The video id and the parsed query, or None when the address is not a YouTube video.
    """
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    segments = [segment for segment in parts.path.split("/") if segment]
    query = parse_qs(parts.query)
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    if host == _YOUTUBE_SHORT_HOST and segments:
        candidate = segments[0]
    elif host in _YOUTUBE_HOSTS and segments[:1] == ["watch"]:
        candidate = query.get("v", [""])[0]
    elif host in _YOUTUBE_HOSTS and len(segments) >= 2 and segments[0] in _YOUTUBE_ID_PATH_KINDS:
        candidate = segments[1]
    else:
        return None
    return (candidate, query) if _YOUTUBE_ID.fullmatch(candidate) else None


def get_youtube_embed_url_or_none(url: str) -> str | None:
    """Get the address that embeds a YouTube video, keeping the time the link starts at.

    Args:
        url: A YouTube address, such as a watch, short, shorts or embed address.

    Returns:
        The embed address, with `?start=<seconds>` when the link names a start time, or None when the address is
        not a YouTube video.
    """
    found = _get_youtube_id_or_none(url)
    if found is None:
        return None
    video_id, query = found
    embed_url = f"{_YOUTUBE_EMBED_URL}{video_id}"
    times = query.get("t", []) + query.get("start", [])
    start = _get_start_seconds_or_none(times[0]) if times else None
    return embed_url if start is None else f"{embed_url}?start={start}"


def get_video_url_or_none(element: StoryboardElement) -> str | None:
    """Get the address a video link element points to.

    Args:
        element: The video link element.

    Returns:
        The element's address, else the first address a run links to, else None.
    """
    if element.url is not None:
        return element.url
    return next((run.link for run in element.runs if run.link is not None), None)


def get_video_embed_url_or_none(element: StoryboardElement) -> str | None:
    """Get the address that embeds the YouTube video of a video link element.

    Args:
        element: The element.

    Returns:
        The embed address when the element is a video link whose address is a YouTube video; otherwise None.
    """
    url = get_video_url_or_none(element) if element.kind == ElementKind.VIDEO_LINK else None
    return None if url is None else get_youtube_embed_url_or_none(url)


# The YouTube video a proof of concept embeds in place of a video link that is not a YouTube video: Big Buck Bunny,
# published by the Blender Foundation.
PLACEHOLDER_VIDEO_EMBED_URL = "https://www.youtube.com/embed/aqz-KE-bpKQ"


def get_video_embed_url_or_placeholder(element: StoryboardElement) -> str | None:
    """Get the address that embeds the YouTube video an element links to, or the placeholder for another web link.

    Args:
        element: The element.

    Returns:
        The YouTube embed address; the placeholder's for a web link that is not a YouTube video; None for an element
        with no web link.
    """
    url = get_video_url_or_none(element)
    if url is None or not is_web_link(url):
        return None
    return get_youtube_embed_url_or_none(url) or PLACEHOLDER_VIDEO_EMBED_URL


def _get_image_html(element: StoryboardElement) -> str:
    """Get an image element as an `img` whose `src` is the placeholder of its file.

    Args:
        element: The image element.

    Returns:
        The self-closed `img` tag.
    """
    source = escape(f"{COURSE_FILE_PLACEHOLDER_PREFIX}{element.id}", quote=True)
    return f'<img src="{source}" alt="{escape(element.alt_text or "", quote=True)}"/>'


def get_video_iframe_html(embed_url: str, title: str) -> str:
    """Get the embedded player of a video.

    Args:
        embed_url: The address that embeds the video.
        title: The player's title, for screen readers.

    Returns:
        The `iframe`.
    """
    return (
        f'<iframe src="{escape(embed_url, quote=True)}" title="{escape(title, quote=True)}" '
        f'width="{_IFRAME_WIDTH}" height="{_IFRAME_HEIGHT}" allowfullscreen="allowfullscreen"></iframe>'
    )


def _get_number_text(value: float) -> str:
    """Get a number rounded to two decimals, without trailing zeros.

    Args:
        value: The number.

    Returns:
        The number as text, such as `8`, `8.5` or `1.16`.
    """
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _get_style_attribute(element: StoryboardElement) -> str:
    """Get the `style` attribute that gives an element the spacing its document sets.

    Args:
        element: The paragraph, heading or list item element.

    Returns:
        The attribute with a leading space, holding only the spacing the element has; empty when it has none.
    """
    declarations = []
    if element.space_above is not None:
        declarations.append(f"margin-top: {_get_number_text(element.space_above)}pt")
    if element.space_below is not None:
        declarations.append(f"margin-bottom: {_get_number_text(element.space_below)}pt")
    if element.line_spacing is not None:
        declarations.append(f"line-height: {_get_number_text(element.line_spacing / 100)}")
    return f' style="{"; ".join(declarations)}"' if declarations else ""


def _get_video_html(element: StoryboardElement) -> str:
    """Get a video link element as an embedded player, or as a paragraph holding the link.

    Args:
        element: The video link element.

    Returns:
        An `iframe` for a YouTube video; otherwise a paragraph with the link.
    """
    url = get_video_url_or_none(element)
    embed_url = get_video_embed_url_or_none(element)
    if embed_url is not None:
        return get_video_iframe_html(embed_url, element.text)
    text = escape(element.text or url or "", quote=False)
    if url is not None and is_web_link(url):
        return f'<p><a href="{escape(url.strip(), quote=True)}">{text}</a></p>'
    return f"<p>{text}</p>"


def _get_heading_html(element: StoryboardElement) -> str:
    """Get a heading element as an `h` tag; a title and a first level heading are both `h2`, the rest one level below.

    Args:
        element: The heading element.

    Returns:
        The heading tag with the element's runs.
    """
    level = element.level or 0
    tag = f"h{min(max(level + 1, _FIRST_HEADING_TAG), _LAST_HEADING_TAG)}"
    return f"<{tag}{_get_style_attribute(element)}>{_get_runs_html(element.runs)}</{tag}>"


def _get_list_html(items: Sequence[StoryboardElement]) -> str:
    """Get consecutive list items as one list, nested by each item's level.

    Args:
        items: The list items, in order.

    Returns:
        The `ul` and `ol` lists with their items.
    """
    parts: list[str] = []
    open_lists: list[str] = []
    for item in items:
        tag = "ol" if item.ordered else "ul"
        depth = min((item.level or 0) + 1, len(open_lists) + 1)
        while len(open_lists) > depth:
            parts.append(f"</li></{open_lists.pop()}>")
        if len(open_lists) == depth and open_lists[-1] != tag:
            parts.append(f"</li></{open_lists.pop()}>")
        if len(open_lists) == depth:
            parts.append("</li>")
        else:
            parts.append(f"<{tag}>")
            open_lists.append(tag)
        parts.append(f"<li{_get_style_attribute(item)}>{_get_runs_html(item.runs)}")
    parts.extend(f"</li></{open_lists.pop()}>" for _ in range(len(open_lists)))
    return "".join(parts)


def _get_table_html(table: StoryboardElement) -> str:
    """Get a table element as a table of its rows and cells.

    Args:
        table: The table element, whose children are its cells.

    Returns:
        The `table` tag; a cell that spans several rows or columns keeps its span. A row that no cell starts in,
        because a cell above it spans it, is an empty `tr`, so the rows after it stay in place.
    """
    cells = sorted(table.children, key=lambda cell: (cell.row or 0, cell.column or 0))
    cells_by_row = {row: list(group) for row, group in itertools.groupby(cells, lambda cell: cell.row or 0)}
    row_count = max(((cell.row or 0) + cell.row_span for cell in cells), default=0)
    rows = [
        "<tr>" + "".join(_get_cell_html(cell) for cell in cells_by_row.get(row, [])) + "</tr>"
        for row in range(row_count)
    ]
    return f"<table><tbody>{''.join(rows)}</tbody></table>"


def _get_cell_html(cell: StoryboardElement) -> str:
    """Get a table cell as a `td` holding its children.

    Args:
        cell: The table cell element.

    Returns:
        The `td` tag, with a `rowspan` or `colspan` when the cell spans more than one.
    """
    spans = ""
    if cell.row_span > 1:
        spans += f' rowspan="{cell.row_span}"'
    if cell.column_span > 1:
        spans += f' colspan="{cell.column_span}"'
    return f"<td{spans}>{_get_elements_html(cell.children)}</td>"


def _get_paragraph_html(element: StoryboardElement) -> str:
    """Get a paragraph element, or the children of a table cell referenced on its own, as HTML.

    Args:
        element: A paragraph or table cell element.

    Returns:
        A `p` tag holding the runs, or the cell's children rendered one after the other.
    """
    if element.kind == ElementKind.TABLE_CELL:
        return _get_elements_html(element.children)
    return f"<p{_get_style_attribute(element)}>{_get_runs_html(element.runs)}</p>"


_BLOCK_HTML_GETTERS: dict[ElementKind, Callable[[StoryboardElement], str]] = {
    ElementKind.HEADING: _get_heading_html,
    ElementKind.PARAGRAPH: _get_paragraph_html,
    ElementKind.TABLE_CELL: _get_paragraph_html,
    ElementKind.LIST_ITEM: lambda element: _get_list_html([element]),
    ElementKind.TABLE: _get_table_html,
    ElementKind.IMAGE: _get_image_html,
    ElementKind.VIDEO_LINK: _get_video_html,
    ElementKind.HORIZONTAL_RULE: lambda element: "<hr/>",
}


def _get_elements_html(elements: Sequence[StoryboardElement]) -> str:
    """Get elements as HTML blocks, with each run of consecutive list items as one list.

    Args:
        elements: The elements, in order.

    Returns:
        The HTML of the elements.
    """
    parts: list[str] = []
    for is_item, group in itertools.groupby(elements, lambda element: element.kind == ElementKind.LIST_ITEM):
        members = list(group)
        parts.append(_get_list_html(members) if is_item else "".join(_BLOCK_HTML_GETTERS[e.kind](e) for e in members))
    return "".join(parts)


def _get_inline_html(element: StoryboardElement) -> str:
    """Get an element as HTML without a block tag; an element that holds only others has theirs joined by `<br/>`.

    Args:
        element: The element.

    Returns:
        The HTML of the element's runs, or its image tag.
    """
    if element.kind == ElementKind.IMAGE:
        return _get_image_html(element)
    if element.kind == ElementKind.HORIZONTAL_RULE:
        return ""
    if element.runs or not element.children:
        return _get_runs_html(element.runs)
    return "<br/>".join(part for part in (_get_inline_html(child) for child in element.children) if part)


def get_file_element_ids(elements: Sequence[StoryboardElement]) -> tuple[str, ...]:
    """Get the ids of the images in elements and in everything nested in them.

    Args:
        elements: The elements to search.

    Returns:
        The image element ids, in reading order, each once.
    """
    found: list[str] = []
    for element in elements:
        if element.kind == ElementKind.IMAGE:
            found.append(element.id)
        found.extend(get_file_element_ids(element.children))
    return tuple(dict.fromkeys(found))


def _check_storable(elements: Sequence[StoryboardElement]) -> None:
    """Check that no text an element renders holds a character an XML document cannot store.

    Args:
        elements: The elements to check, with everything nested in them.

    Raises:
        ValueError: A run or an image description holds such a character.
    """
    for element in elements:
        texts = [*(run.text for run in element.runs), element.alt_text or ""]
        if not all(is_storable_run_text(text) for text in texts):
            raise ValueError(f"Element {element.id} holds a character the LMS cannot store.")
        _check_storable(element.children)


def get_rendered_html(
    references: Sequence[ElementReference], elements: Mapping[str, StoryboardElement]
) -> RenderedHtml:
    """Get referenced elements as XHTML blocks.

    - An excerpt renders only the runs it covers, in its element's block tag.
    - An image renders as a placeholder `src` and its element id is listed as a file.

    Args:
        references: The references to render, in order.
        elements: The elements by id.

    Returns:
        The HTML, and the ids of the image elements it holds placeholders for.

    Raises:
        ValueError: A reference names no element, an excerpt is not in its element's text, or the text holds a
            character an XML document cannot store.
    """
    views = [get_referenced_element(reference, elements) for reference in references]
    _check_storable(views)
    return RenderedHtml(_get_elements_html(views), get_file_element_ids(views))


def get_rendered_inline_html(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> str:
    """Get a referenced element as XHTML without a block tag, for an option or a feedback.

    Args:
        reference: The reference to render.
        elements: The elements by id.

    Returns:
        The HTML of the element's runs; for an element of other elements, theirs joined by `<br/>`.

    Raises:
        ValueError: The reference names no element, its excerpt is not in the element's text, or the text holds a
            character an XML document cannot store.
    """
    view = get_referenced_element(reference, elements)
    _check_storable([view])
    return _get_inline_html(view)
