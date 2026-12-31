from typing import Any

import pytest

from sparkth.plugins.storyboard.answer_marks import (
    get_answer_marks,
    get_elements_without_answer_marks,
    is_answer_from_formatting,
)
from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.schemas import ProblemOption
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.tests.helpers import create_element, create_reference

_YELLOW = "#ffff00"


def _index(*elements: StoryboardElement) -> dict[str, StoryboardElement]:
    return {element.id: element for element in elements}


def _get_marks(*runs: TextRun) -> frozenset[str]:
    element = create_element("1.1", runs=runs)
    return get_answer_marks(create_reference("1.1"), _index(element))


def test_a_bold_choice_has_the_bold_mark() -> None:
    """FC6: bold on the whole choice is a mark; the same choice unstyled has none."""
    assert _get_marks(TextRun("Oxygen", bold=True)) == {"bold"}
    assert _get_marks(TextRun("Oxygen")) == frozenset()


def test_an_underlined_choice_has_the_underline_mark() -> None:
    assert _get_marks(TextRun("Oxygen", underline=True)) == {"underline"}


def test_the_default_style_of_a_link_is_not_a_mark() -> None:
    """FC6: Google Docs stores underline and the blue link colour on every link, so they say nothing."""
    link = TextRun("Oxygen", link="https://e.org", underline=True, text_color="#1155cc")

    assert _get_marks(link) == frozenset()


def test_a_link_with_formatting_beyond_its_default_style_has_that_mark() -> None:
    """The positive control of the test above: what differs from a plain link still marks the choice."""
    default: dict[str, Any] = {"link": "https://e.org", "underline": True, "text_color": "#1155cc"}

    assert _get_marks(TextRun("Oxygen", highlight_color=_YELLOW, **default)) == {f"highlight {_YELLOW}"}
    assert _get_marks(TextRun("Oxygen", bold=True, **default)) == {"bold"}
    assert _get_marks(TextRun("Oxygen", link="https://e.org", underline=True, text_color="#ff0000")) == {
        "colour #ff0000"
    }


def test_the_blue_of_a_link_colour_on_text_that_links_nowhere_is_a_mark() -> None:
    """Only a link's own blue is default: the same colour on plain text is a colour the author chose."""
    assert _get_marks(TextRun("Oxygen", text_color="#1155cc")) == {"colour #1155cc"}


def test_a_highlight_names_its_colour() -> None:
    """FC6: two highlight colours are two marks, so a different colour does not single a choice out."""
    assert _get_marks(TextRun("Oxygen", highlight_color=_YELLOW)) == {f"highlight {_YELLOW}"}
    assert _get_marks(TextRun("Oxygen", highlight_color="#00ff00")) == {"highlight #00ff00"}


def test_a_text_colour_names_its_colour() -> None:
    assert _get_marks(TextRun("Oxygen", text_color="#ff0000")) == {"colour #ff0000"}


def test_a_mark_on_part_of_a_choice_is_not_a_mark() -> None:
    """FC6, Review Focus 1: bold on one word of two does not single the choice out."""
    assert _get_marks(TextRun("Carbon ", bold=True), TextRun("dioxide")) == frozenset()
    assert _get_marks(TextRun("Carbon ", bold=True), TextRun("dioxide", bold=True)) == {"bold"}


def test_a_highlight_on_trailing_whitespace_alone_is_not_a_mark() -> None:
    """FC6, Review Focus 1: a highlighted space after the choice does not mark it."""
    assert _get_marks(TextRun("Oxygen"), TextRun(" ", highlight_color=_YELLOW)) == frozenset()
    assert _get_marks(TextRun("Oxygen", highlight_color=_YELLOW), TextRun(" ")) == {f"highlight {_YELLOW}"}


def test_a_choice_with_only_whitespace_has_no_marks() -> None:
    assert _get_marks(TextRun("  ", bold=True)) == frozenset()


@pytest.mark.parametrize("tick", ["✓", "✔", "☑", "✅"])
def test_a_ticked_choice_has_the_tick_mark(tick: str) -> None:
    assert _get_marks(TextRun(f"  {tick} Oxygen")) == {"tick"}


def test_a_tick_inside_a_choice_is_not_the_tick_mark() -> None:
    assert _get_marks(TextRun("Oxygen ✓")) == frozenset()


def test_the_marks_of_an_excerpt_are_those_of_its_runs() -> None:
    """FC6: a reference to an excerpt reads only the runs of that excerpt."""
    element = create_element("1.1", runs=(TextRun("Oxygen", bold=True), TextRun(" or Carbon dioxide")))

    marks = get_answer_marks(create_reference("1.1", "Oxygen"), _index(element))
    whole = get_answer_marks(create_reference("1.1"), _index(element))

    assert marks == {"bold"}
    assert whole == frozenset()


def test_the_marks_of_a_choice_in_a_cell_are_those_of_its_paragraph() -> None:
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))

    assert get_answer_marks(create_reference("1.1"), _index(cell, paragraph)) == {"bold"}


def test_an_excerpt_of_an_element_that_holds_other_elements_has_no_marks() -> None:
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))

    assert get_answer_marks(create_reference("1.1", "Oxygen"), _index(cell, paragraph)) == frozenset()


def test_an_unknown_element_has_no_marks_to_read() -> None:
    with pytest.raises(ValueError) as raised:
        get_answer_marks(create_reference("9.9"), {})

    assert "9.9" in str(raised.value)


def _create_option(
    text_id: str, source_id: str | None, text_excerpt: str | None = None, source_excerpt: str | None = None
) -> ProblemOption:
    source = None if source_id is None else create_reference(source_id, source_excerpt)
    return ProblemOption(
        text=create_reference(text_id, text_excerpt), correct=source is not None, correct_source=source
    )


def test_an_option_citing_its_own_element_is_answered_from_formatting() -> None:
    """FC6: the option's own element is the source, so the answer comes from how the element looks."""
    assert is_answer_from_formatting(_create_option("1.1", "1.1")) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.2")) is False


def test_an_option_citing_its_own_excerpt_or_its_whole_element_is_answered_from_formatting() -> None:
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "Oxygen")) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen")) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "Water")) is False


def test_an_option_that_is_not_correct_is_not_answered_from_formatting() -> None:
    assert is_answer_from_formatting(_create_option("1.1", None)) is False


def test_the_elements_without_answer_marks_lose_bold_and_underline() -> None:
    """FC1: only bold and underline are dropped; the text and the other styles stay."""
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True, underline=True, italic=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))
    other = create_element("1.2", runs=(TextRun("Water", bold=True),))
    elements = _index(cell, paragraph, other)

    stripped = get_elements_without_answer_marks(elements, ["1.1"])

    assert stripped["1.1.p"].runs == (TextRun("Oxygen", italic=True),)
    assert stripped["1.1"].children[0].runs == (TextRun("Oxygen", italic=True),)
    assert stripped["1.2"] == other
    assert elements["1.1.p"].runs[0].bold is True
