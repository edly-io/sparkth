import re
import xml.etree.ElementTree as ET

import pytest

from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.rendering import (
    get_rendered_html,
    get_rendered_inline_html,
    get_youtube_embed_url_or_none,
)
from sparkth.plugins.storyboard.tests.helpers import (
    create_cell,
    create_element,
    create_merged_table,
    create_reference,
)


def _get_html(*elements: StoryboardElement) -> str:
    references = [create_reference(element.id) for element in elements]
    return get_rendered_html(references, {element.id: element for element in elements}).html


def _create_paragraph(*runs: TextRun) -> StoryboardElement:
    return create_element("12.7", runs=runs)


def _create_item(element_id: str, text: str, level: int, ordered: bool) -> StoryboardElement:
    return create_element(element_id, text, ElementKind.LIST_ITEM, level=level, ordered=ordered)


def _create_video(url: str, text: str = "Watch") -> StoryboardElement:
    return create_element("12.7", text, ElementKind.VIDEO_LINK, url=url)


def test_runs_keep_their_formatting_and_links() -> None:
    paragraph = _create_paragraph(TextRun("Plants make "), TextRun("glucose", bold=True, link="https://e.org/g"))

    assert _get_html(paragraph) == '<p>Plants make <a href="https://e.org/g"><strong>glucose</strong></a></p>'


def test_every_formatting_nests_in_a_fixed_order() -> None:
    run = TextRun("x", bold=True, italic=True, underline=True, strikethrough=True, link="https://e.org")

    assert (
        _get_html(_create_paragraph(run))
        == '<p><a href="https://e.org"><strong><em><u><s>x</s></u></em></strong></a></p>'
    )


def test_superscript_and_subscript_are_kept() -> None:
    paragraph = _create_paragraph(
        TextRun("H"), TextRun("2", subscript=True), TextRun("O mc"), TextRun("2", superscript=True)
    )

    assert _get_html(paragraph) == "<p>H<sub>2</sub>O mc<sup>2</sup></p>"


def test_runs_that_share_a_link_sit_in_one_anchor() -> None:
    link = "https://e.org/g"
    paragraph = _create_paragraph(TextRun("big ", link=link), TextRun("glucose", bold=True, link=link))

    assert _get_html(paragraph) == f'<p><a href="{link}">big <strong>glucose</strong></a></p>'


def test_text_is_copied_exactly_apart_from_escaping() -> None:
    text = 'x < 5 & "y" \u2014 caf\u00e9\u00a0\u2019'

    assert _get_html(_create_paragraph(TextRun(text))) == '<p>x &lt; 5 &amp; "y" \u2014 caf\u00e9\u00a0\u2019</p>'


def test_a_line_break_inside_a_run_becomes_a_br() -> None:
    assert _get_html(_create_paragraph(TextRun("a\nb\u000bc"))) == "<p>a<br/>b<br/>c</p>"


def test_a_link_that_is_not_a_web_link_keeps_only_its_text() -> None:
    paragraph = _create_paragraph(TextRun("click", link="javascript:alert(1)"))

    assert _get_html(paragraph) == "<p>click</p>"


@pytest.mark.parametrize("link", ["http://e.org", "https://e.org", "mailto:a@e.org", "HTTPS://e.org"])
def test_a_web_link_stays_a_link(link: str) -> None:
    assert _get_html(_create_paragraph(TextRun("go", link=link))) == f'<p><a href="{link}">go</a></p>'


@pytest.mark.parametrize("link", ["/relative", "ftp://e.org", "data:text/html,x", " javascript:alert(1)"])
def test_a_link_with_another_scheme_loses_its_anchor(link: str) -> None:
    assert _get_html(_create_paragraph(TextRun("go", link=link))) == "<p>go</p>"


def test_a_link_address_is_escaped_in_its_attribute() -> None:
    paragraph = _create_paragraph(TextRun("go", link='https://e.org/?a=1&b="2"'))

    assert _get_html(paragraph) == '<p><a href="https://e.org/?a=1&amp;b=&quot;2&quot;">go</a></p>'


@pytest.mark.parametrize(
    ("level", "tag"), [(None, "h2"), (0, "h2"), (1, "h2"), (2, "h3"), (4, "h5"), (5, "h6"), (6, "h6")]
)
def test_a_heading_level_maps_to_an_h_tag(level: int | None, tag: str) -> None:
    heading = create_element("12.7", "Title", ElementKind.HEADING, level=level)

    assert _get_html(heading) == f"<{tag}>Title</{tag}>"


def test_a_horizontal_rule_is_a_self_closed_hr() -> None:
    assert _get_html(create_element("12.7", kind=ElementKind.HORIZONTAL_RULE)) == "<hr/>"


def test_nested_lists_keep_their_numbering_and_levels() -> None:
    items = [
        _create_item("12.7", "one", 0, False),
        _create_item("12.8", "one.a", 1, True),
        _create_item("12.9", "one.b", 1, True),
        _create_item("12.10", "two", 0, False),
    ]

    assert _get_html(*items) == ("<ul><li>one<ol><li>one.a</li><li>one.b</li></ol></li><li>two</li></ul>")


def test_a_list_changing_between_bullets_and_numbers_starts_a_new_list() -> None:
    items = [_create_item("12.7", "a", 0, False), _create_item("12.8", "b", 0, True)]

    assert _get_html(*items) == "<ul><li>a</li></ul><ol><li>b</li></ol>"


def test_a_paragraph_between_two_lists_splits_them() -> None:
    items = [_create_item("12.7", "a", 0, False), create_element("12.8", "mid"), _create_item("12.9", "b", 0, False)]

    assert _get_html(*items) == "<ul><li>a</li></ul><p>mid</p><ul><li>b</li></ul>"


def test_a_list_that_starts_deeper_than_level_zero_still_opens_one_list() -> None:
    assert _get_html(_create_item("12.7", "a", 2, False)) == "<ul><li>a</li></ul>"


def test_a_table_keeps_its_rows_and_cells() -> None:
    cells = (
        create_cell("12.8", 0, 0, "A"),
        create_cell("12.9", 0, 1, "B"),
        create_cell("12.10", 1, 0, "C", column_span=2),
    )
    table = create_element("12.7", kind=ElementKind.TABLE, children=cells)

    assert _get_html(table) == (
        "<table><tbody><tr><td><p>A</p></td><td><p>B</p></td></tr>"
        '<tr><td colspan="2"><p>C</p></td></tr></tbody></table>'
    )


def _get_table_rows(table: StoryboardElement) -> list[list[tuple[str | None, str | None, str]]]:
    """Get each `tr` of a rendered table as its cells' rowspan, colspan and text."""
    root = ET.fromstring(f"<div>{_get_html(table)}</div>")
    return [
        [(td.get("rowspan"), td.get("colspan"), "".join(td.itertext())) for td in row.iter("td")]
        for row in root.iter("tr")
    ]


def test_a_table_with_merged_cells_renders_one_cell_per_grid_position() -> None:
    """FC2, FC3: a merged table has no cell for a covered position, so no text appears twice."""
    assert _get_table_rows(create_merged_table()) == [[(None, "2", "Header")], [(None, None, "A"), (None, None, "B")]]


def test_a_fully_covered_row_keeps_its_place_so_later_cells_stay_in_their_columns() -> None:
    """FC2, FC4: no cell starts in the row a merge covers, yet it keeps its `tr` so the next row sits below it."""
    cells = (
        create_cell("12.8", 0, 0, "Group", row_span=2, column_span=2),
        create_cell("12.9", 2, 0, "Left"),
        create_cell("12.10", 2, 1, "Right"),
    )
    table = create_element("12.7", kind=ElementKind.TABLE, children=cells)

    assert _get_table_rows(table) == [
        [("2", "2", "Group")],
        [],
        [(None, None, "Left"), (None, None, "Right")],
    ]


def test_a_merge_that_ends_a_table_keeps_the_rows_it_covers() -> None:
    """FC2: the last row of a table can be a covered one."""
    table = create_element("12.7", kind=ElementKind.TABLE, children=(create_cell("12.8", 0, 0, "A", row_span=3),))

    assert _get_table_rows(table) == [[("3", None, "A")], [], []]


def test_a_cell_spanning_rows_keeps_its_rowspan() -> None:
    table = create_element("12.7", kind=ElementKind.TABLE, children=(create_cell("12.8", 0, 0, "A", row_span=2),))

    assert _get_html(table) == '<table><tbody><tr><td rowspan="2"><p>A</p></td></tr><tr></tr></tbody></table>'


def test_a_table_cell_referenced_alone_renders_its_children_without_a_table() -> None:
    assert _get_html(create_cell("12.8", 0, 0, "A")) == "<p>A</p>"


def test_a_cell_holding_a_list_groups_its_items() -> None:
    items = (_create_item("12.9", "a", 0, False), _create_item("12.10", "b", 0, False))
    cell = create_element("12.8", kind=ElementKind.TABLE_CELL, children=items, row=0, column=0)
    table = create_element("12.7", kind=ElementKind.TABLE, children=(cell,))

    assert _get_html(table) == "<table><tbody><tr><td><ul><li>a</li><li>b</li></ul></td></tr></tbody></table>"


def test_an_image_becomes_a_file_placeholder() -> None:
    image = create_element("12.9", kind=ElementKind.IMAGE, alt_text="Leaf diagram", url="https://x/y.png")
    rendered = get_rendered_html([create_reference("12.9")], {"12.9": image})

    assert rendered.html == '<img src="sparkth-file:12.9" alt="Leaf diagram"/>'
    assert rendered.file_element_ids == ("12.9",)


def test_an_image_without_a_description_has_an_empty_alt() -> None:
    assert _get_html(create_element("12.9", kind=ElementKind.IMAGE)) == '<img src="sparkth-file:12.9" alt=""/>'


def test_an_alt_text_is_escaped_in_its_attribute() -> None:
    image = create_element("12.9", kind=ElementKind.IMAGE, alt_text='a "b" & <c>')

    assert _get_html(image) == '<img src="sparkth-file:12.9" alt="a &quot;b&quot; &amp; &lt;c&gt;"/>'


def test_images_inside_a_table_are_listed_once_each_in_order() -> None:
    first = create_element("12.8", kind=ElementKind.IMAGE)
    second = create_element("12.9", kind=ElementKind.IMAGE)
    cell = create_element("12.10", kind=ElementKind.TABLE_CELL, children=(first, second), row=0, column=0)
    table = create_element("12.7", kind=ElementKind.TABLE, children=(cell,))
    elements = {e.id: e for e in (table, cell, first, second)}
    references = [create_reference("12.7"), create_reference("12.9")]

    assert get_rendered_html(references, elements).file_element_ids == ("12.8", "12.9")


def test_text_alone_lists_no_files() -> None:
    assert get_rendered_html([create_reference("12.7")], {"12.7": create_element("12.7", "x")}).file_element_ids == ()


def test_a_youtube_link_becomes_an_embed_iframe_keeping_its_start() -> None:
    video = _create_video("https://youtu.be/abc123?t=1m30s", "Watch the leaf")

    assert _get_html(video) == (
        '<iframe src="https://www.youtube.com/embed/abc123?start=90" title="Watch the leaf" '
        'width="560" height="315" allowfullscreen="allowfullscreen"></iframe>'
    )


@pytest.mark.parametrize(
    ("url", "embed"),
    [
        ("https://youtu.be/abc123", "https://www.youtube.com/embed/abc123"),
        ("https://youtu.be/abc123?t=90", "https://www.youtube.com/embed/abc123?start=90"),
        ("https://www.youtube.com/watch?v=abc123&t=90s", "https://www.youtube.com/embed/abc123?start=90"),
        ("https://youtube.com/watch?v=abc123&start=45", "https://www.youtube.com/embed/abc123?start=45"),
        ("https://m.youtube.com/watch?v=abc_-1", "https://www.youtube.com/embed/abc_-1"),
        ("https://www.youtube.com/embed/abc123", "https://www.youtube.com/embed/abc123"),
        ("https://www.youtube.com/shorts/abc123", "https://www.youtube.com/embed/abc123"),
        ("https://www.youtube.com/watch?v=abc123&t=1h2m3s", "https://www.youtube.com/embed/abc123?start=3723"),
        ("https://www.youtube.com/watch?v=abc123&t=soon", "https://www.youtube.com/embed/abc123"),
    ],
)
def test_a_youtube_address_gives_its_embed_url(url: str, embed: str) -> None:
    assert get_youtube_embed_url_or_none(url) == embed


@pytest.mark.parametrize(
    "url",
    [
        "https://vimeo.com/123",
        "https://youtube.com.evil.example/watch?v=abc123",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=a<b",
        "javascript:alert(1)",
        "not a url",
    ],
)
def test_an_address_that_is_not_a_youtube_video_has_no_embed_url(url: str) -> None:
    assert get_youtube_embed_url_or_none(url) is None


def test_a_video_title_is_escaped_in_its_attribute() -> None:
    video = _create_video("https://youtu.be/abc123", 'a "b" & c')

    assert 'title="a &quot;b&quot; &amp; c"' in _get_html(video)


def test_a_video_link_that_is_not_youtube_renders_as_a_paragraph_holding_the_link() -> None:
    video = _create_video("https://vimeo.com/123", "Watch")

    assert _get_html(video) == '<p><a href="https://vimeo.com/123">Watch</a></p>'


def test_an_excerpt_renders_only_its_part_with_its_formatting() -> None:
    paragraph = _create_paragraph(TextRun("Plants make "), TextRun("glucose", bold=True), TextRun(" in light."))
    reference = create_reference("12.7", "make glucose in")

    rendered = get_rendered_html([reference], {"12.7": paragraph})

    assert rendered.html == "<p>make <strong>glucose</strong> in</p>"


def test_an_excerpt_matches_across_a_whitespace_difference() -> None:
    paragraph = _create_paragraph(TextRun("Plants  make\nglucose."))
    reference = create_reference("12.7", "make glucose")

    assert get_rendered_html([reference], {"12.7": paragraph}).html == "<p>make\nglucose</p>".replace("\n", "<br/>")


def test_an_excerpt_keeps_the_block_tag_of_its_element() -> None:
    heading = create_element("12.7", "Light and dark", ElementKind.HEADING, level=2)

    assert get_rendered_html([create_reference("12.7", "Light")], {"12.7": heading}).html == "<h3>Light</h3>"


def test_an_excerpt_that_is_not_in_its_element_cannot_be_rendered() -> None:
    paragraph = _create_paragraph(TextRun("Plants make glucose."))

    with pytest.raises(ValueError, match="12.7"):
        get_rendered_html([create_reference("12.7", "make sugar")], {"12.7": paragraph})


def test_an_element_that_is_not_known_cannot_be_rendered() -> None:
    with pytest.raises(ValueError, match="12.9"):
        get_rendered_html([create_reference("12.9")], {})


def test_inline_html_holds_the_runs_without_a_block_tag() -> None:
    paragraph = _create_paragraph(TextRun("x "), TextRun("<y>", bold=True))

    assert get_rendered_inline_html(create_reference("12.7"), {"12.7": paragraph}) == "x <strong>&lt;y&gt;</strong>"


def test_inline_html_of_a_cell_joins_its_children_with_a_br() -> None:
    assert get_rendered_inline_html(create_reference("12.8"), {"12.8": _create_two_paragraph_cell()}) == "A<br/>B"


def _create_two_paragraph_cell() -> StoryboardElement:
    paragraphs = (create_element("12.9", "A"), create_element("12.10", "B"))
    return create_element("12.8", kind=ElementKind.TABLE_CELL, children=paragraphs, row=0, column=0)


def test_inline_html_of_an_excerpt_holds_only_the_excerpt() -> None:
    paragraph = _create_paragraph(TextRun("Plants make glucose."))

    assert get_rendered_inline_html(create_reference("12.7", "make"), {"12.7": paragraph}) == "make"


def test_inline_html_of_an_image_is_its_placeholder() -> None:
    image = create_element("12.9", kind=ElementKind.IMAGE, alt_text="Leaf")

    assert (
        get_rendered_inline_html(create_reference("12.9"), {"12.9": image})
        == '<img src="sparkth-file:12.9" alt="Leaf"/>'
    )


def _create_every_kind_of_fragment() -> list[StoryboardElement]:
    image = create_element("12.30", kind=ElementKind.IMAGE, alt_text='A "leaf" & <more>')
    cell = create_element(
        "12.31",
        kind=ElementKind.TABLE_CELL,
        children=(create_element("12.32", "c\u00a0\u00e9 & <d>"), image),
        row=0,
        column=0,
    )
    return [
        create_element("12.20", "Title & \u201cquotes\u201d \u2014 \u00a0 \u00e9", ElementKind.HEADING, level=2),
        create_element("12.21", runs=(TextRun("a\nb<br>", bold=True, italic=True, link="https://e.org/?a=1&b='2'"),)),
        create_element("12.22", runs=(TextRun("H"), TextRun("2", subscript=True), TextRun("x", superscript=True))),
        _create_item("12.23", "one", 0, False),
        _create_item("12.24", "one.a", 1, True),
        create_element("12.25", kind=ElementKind.HORIZONTAL_RULE),
        _create_video("https://youtu.be/abc123?t=5", 'A "video" & more'),
        create_element("12.26", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/1?a=1&b=2"),
        create_element("12.27", kind=ElementKind.TABLE, children=(cell,)),
        image,
    ]


def _get_xml_root(html: str) -> ET.Element:
    return ET.fromstring(f"<div>{html}</div>")


def test_every_fragment_kind_parses_as_xml() -> None:
    for element in _create_every_kind_of_fragment():
        html = get_rendered_html([create_reference(element.id)], {element.id: element}).html
        _get_xml_root(html)


def test_a_fragment_of_every_kind_together_parses_and_keeps_the_text() -> None:
    elements = _create_every_kind_of_fragment()
    mapping: dict[str, StoryboardElement] = {}
    for element in elements:
        mapping[element.id] = element
        for child in element.children:
            mapping[child.id] = child
    html = get_rendered_html([create_reference(e.id) for e in elements], mapping).html

    root = _get_xml_root(html)

    assert "Title & \u201cquotes\u201d \u2014 \u00a0 \u00e9" in "".join(root.itertext())


def test_inline_html_parses_as_xml() -> None:
    elements = {"12.7": _create_paragraph(TextRun("x<y & \u00e9\n", bold=True)), "12.8": _create_two_paragraph_cell()}

    for element_id in elements:
        _get_xml_root(get_rendered_inline_html(create_reference(element_id), elements))


def test_the_html_uses_no_named_entity_beyond_the_five_of_xml() -> None:
    elements = _create_every_kind_of_fragment()
    mapping = {element.id: element for element in elements}
    html = get_rendered_html([create_reference(e.id) for e in elements], mapping).html

    assert re.findall(r"&(?!(?:amp|lt|gt|quot|apos);|#)\w+;", html) == []
    assert "&nbsp;" not in html


def test_the_html_quotes_every_attribute_and_closes_every_void_element() -> None:
    elements = _create_every_kind_of_fragment()
    mapping = {element.id: element for element in elements}
    html = get_rendered_html([create_reference(e.id) for e in elements], mapping).html

    assert re.findall(r"\s[\w-]+=(?!\")", html) == []
    assert re.findall(r"<(?:br|hr|img)\b[^>]*[^/]>", html) == []
    assert "<br/>" in html and "<hr/>" in html and "<img " in html


@pytest.mark.parametrize("character", ["\x00", "\x0c", "\x1f", "\ufffe"])
def test_a_run_with_a_character_xml_cannot_hold_is_refused(character: str) -> None:
    paragraph = _create_paragraph(TextRun(f"Page{character}break"))
    elements = {"12.7": paragraph}

    with pytest.raises(ValueError, match="12.7 holds a character the LMS cannot store"):
        get_rendered_html([create_reference("12.7")], elements)
    with pytest.raises(ValueError, match="12.7 holds a character the LMS cannot store"):
        get_rendered_inline_html(create_reference("12.7"), elements)


def test_an_alt_text_with_a_character_xml_cannot_hold_is_refused() -> None:
    image = create_element("12.7", kind=ElementKind.IMAGE, alt_text="a\x0cb")

    with pytest.raises(ValueError, match="12.7 holds a character the LMS cannot store"):
        get_rendered_html([create_reference("12.7")], {"12.7": image})


def test_a_character_xml_cannot_hold_inside_a_table_cell_is_refused() -> None:
    cell = create_cell("12.8", 0, 0, "a\x0cb")
    table = create_element("12.7", kind=ElementKind.TABLE, children=(cell,))

    with pytest.raises(ValueError, match="holds a character the LMS cannot store"):
        get_rendered_html([create_reference("12.7")], {"12.7": table})


def test_tabs_and_newlines_stay_and_the_fragment_parses() -> None:
    html = _get_html(_create_paragraph(TextRun("a\tb"), TextRun(" c")))

    assert _get_xml_root(html).findtext("p") == "a\tb c"


def test_a_run_bold_through_its_paragraph_style_is_rendered_bold() -> None:
    runs = (TextRun("This module marks the "), TextRun("beginning of your journey", style_bold=True))
    paragraph = create_element("12.5", runs=runs)

    assert _get_html(paragraph) == "<p>This module marks the <strong>beginning of your journey</strong></p>"


def test_a_paragraph_renders_the_spacing_it_has_as_an_inline_style() -> None:
    paragraph = create_element("12.7", "Gap", space_above=8, space_below=17, line_spacing=116.25)

    assert _get_html(paragraph) == '<p style="margin-top: 8pt; margin-bottom: 17pt; line-height: 1.16">Gap</p>'


def test_only_the_spacing_that_is_set_is_rendered() -> None:
    assert _get_html(create_element("12.7", "Below", space_below=8)) == '<p style="margin-bottom: 8pt">Below</p>'
    assert _get_html(create_element("12.8", "Tight", line_spacing=100)) == '<p style="line-height: 1">Tight</p>'


def test_a_spacing_of_zero_is_rendered() -> None:
    assert _get_html(create_element("12.7", "Flush", space_above=0)) == '<p style="margin-top: 0pt">Flush</p>'


def test_spacing_numbers_have_no_trailing_zeros() -> None:
    paragraph = create_element("12.7", "x", space_above=8.5, space_below=12.0, line_spacing=115)

    assert _get_html(paragraph) == '<p style="margin-top: 8.5pt; margin-bottom: 12pt; line-height: 1.15">x</p>'


def test_an_element_without_spacing_has_no_style_attribute() -> None:
    assert _get_html(create_element("12.7", "Plain")) == "<p>Plain</p>"


def test_a_heading_and_a_list_item_render_their_spacing() -> None:
    heading = create_element("12.7", "Week 1", ElementKind.HEADING, level=1, space_above=16)
    item = create_element("12.8", "Item", ElementKind.LIST_ITEM, level=0, space_below=2)

    assert (
        _get_html(heading, item)
        == '<h2 style="margin-top: 16pt">Week 1</h2><ul><li style="margin-bottom: 2pt">Item</li></ul>'
    )


def test_an_excerpt_keeps_the_spacing_of_its_paragraph() -> None:
    paragraph = create_element("12.7", "Plants make glucose", space_below=8)
    reference = create_reference("12.7", excerpt="glucose")

    html = get_rendered_html([reference], {paragraph.id: paragraph}).html

    assert html == '<p style="margin-bottom: 8pt">glucose</p>'


def test_a_rendered_paragraph_with_spacing_is_well_formed_xml() -> None:
    paragraph = create_element("12.7", "x", space_above=8, space_below=17, line_spacing=116.25)

    ET.fromstring(f"<root>{_get_html(paragraph)}</root>")
