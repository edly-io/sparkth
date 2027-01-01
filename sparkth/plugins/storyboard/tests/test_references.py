import pytest

from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import TextRun
from sparkth.plugins.storyboard.references import (
    get_elements_by_id,
    get_excerpt_span,
    get_normalised_text,
    get_reference_text,
    get_self_and_descendants,
)
from sparkth.plugins.storyboard.tests.helpers import (
    create_cell,
    create_element,
    create_reference,
    create_storyboard,
)


def test_a_normalised_text_collapses_whitespace_strips_and_composes() -> None:
    assert get_normalised_text("  a \n\t b\u00a0 c  ") == "a b c"
    assert get_normalised_text("e\u0301") == "\u00e9"


def test_an_excerpt_span_holds_the_offsets_of_the_excerpt_in_the_text() -> None:
    assert get_excerpt_span("Plants make glucose.", "make glucose") == (7, 19)


def test_an_excerpt_span_matches_across_a_whitespace_difference() -> None:
    text = "Plants   make\nglucose."

    assert get_excerpt_span(text, "Plants make glucose") == (0, 21)
    assert get_excerpt_span("Plants make glucose.", "Plants  make\tglucose") == (0, 19)


def test_an_excerpt_span_matches_across_a_unicode_form_difference() -> None:
    assert get_excerpt_span("caf\u00e9 au lait", "cafe\u0301") == (0, 4)
    assert get_excerpt_span("cafe\u0301 au lait", "caf\u00e9") == (0, 5)


def test_an_excerpt_span_is_none_when_the_text_does_not_hold_the_excerpt() -> None:
    assert get_excerpt_span("Plants make glucose.", "make sugar") is None
    assert get_excerpt_span("Plants make glucose.", "   ") is None
    assert get_excerpt_span("", "x") is None


def test_a_reference_text_is_the_elements_text_or_its_excerpt_copied_exactly() -> None:
    paragraph = create_element("12.7", runs=(TextRun("Plants  make "), TextRun("glucose", bold=True), TextRun(".")))
    elements = {"12.7": paragraph}

    assert get_reference_text(create_reference("12.7"), elements) == "Plants  make glucose."
    assert get_reference_text(create_reference("12.7", "make glucose"), elements) == "make glucose"
    assert get_reference_text(create_reference("12.7", "make  glucose"), elements) == "make glucose"


def test_a_reference_text_of_a_table_joins_its_cells() -> None:
    cells = (create_cell("12.8", 0, 0, "A"), create_cell("12.9", 0, 1, "B"))
    table = create_element("12.7", kind=ElementKind.TABLE, children=cells)

    assert get_reference_text(create_reference("12.7"), {"12.7": table}) == "A B"


def test_elements_by_id_cover_every_nested_element_of_every_storyboard() -> None:
    cell = create_cell("13.2", 0, 0, "A")
    other = create_storyboard(document_id=13)
    first = create_storyboard(create_element("12.9", kind=ElementKind.TABLE, children=(cell,)))

    assert {"12.9", "13.2", "13.2.p", "12.1", "13.1"} <= set(get_elements_by_id([first, other]))


@pytest.mark.parametrize("character", ["\x00", "\x08", "\x0c", "\x1f", "\ufffe", "\uffff"])
def test_a_reference_text_with_a_character_xml_cannot_hold_is_refused(character: str) -> None:
    element = create_element("12.7", f"Page{character}break")

    with pytest.raises(ValueError, match="12.7 holds a character the LMS cannot store"):
        get_reference_text(create_reference("12.7"), {"12.7": element})


def test_a_soft_line_break_in_a_reference_text_becomes_a_space() -> None:
    """A title from Google Docs can hold a soft line break, which plain text stores as a space, keeping every word."""
    element = create_element("12.7", "Plant\x0bbiology")

    assert get_reference_text(create_reference("12.7"), {"12.7": element}) == "Plant biology"


def test_a_reference_text_with_a_tab_and_a_newline_is_kept() -> None:
    element = create_element("12.7", "a\tb\nc")

    assert get_reference_text(create_reference("12.7"), {"12.7": element}) == "a\tb\nc"


def test_an_excerpt_that_avoids_the_character_xml_cannot_hold_is_kept() -> None:
    element = create_element("12.7", "Page\x0cbreak and more")

    assert get_reference_text(create_reference("12.7", "and more"), {"12.7": element}) == "and more"


def test_an_element_and_everything_nested_in_it_are_listed_depth_first() -> None:
    first = create_element("1.1.a", "First")
    second = create_element("1.1.b", "Second")
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(first, second))

    assert [element.id for element in get_self_and_descendants(cell)] == ["1.1", "1.1.a", "1.1.b"]
    assert [element.id for element in get_self_and_descendants(first)] == ["1.1.a"]
