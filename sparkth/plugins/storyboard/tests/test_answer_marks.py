from typing import Any

import pytest

from sparkth.plugins.storyboard.answer_marks import (
    _get_run_marks,
    get_answer_marks,
    get_answer_tick_indexes,
    get_choice_indexes_leaving_out_tick,
    get_element_without_tick,
    get_elements_without_answer_marks,
    get_marked_text_color_or_none,
    get_marks_singling_out_answers,
    get_stem_kind_or_none,
    has_marked_underline,
    is_answer_from_formatting,
    is_marked_by_bold_or_underline,
)
from sparkth.plugins.storyboard.enums import ElementKind, ProblemKind
from sparkth.plugins.storyboard.lib.schemas import ProblemOption
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.tests.helpers import YELLOW, create_element, create_reference


def _create_elements_by_id(*elements: StoryboardElement) -> dict[str, StoryboardElement]:
    return {element.id: element for element in elements}


def _get_marks(*runs: TextRun) -> frozenset[str]:
    element = create_element("1.1", runs=runs)
    return get_answer_marks(create_reference("1.1"), _create_elements_by_id(element))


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

    assert _get_marks(TextRun("Oxygen", highlight_color=YELLOW, **default)) == {f"highlight {YELLOW}"}
    assert _get_marks(TextRun("Oxygen", bold=True, **default)) == {"bold"}
    assert _get_marks(TextRun("Oxygen", link="https://e.org", underline=True, text_color="#ff0000")) == {
        "colour #ff0000"
    }


def test_the_blue_of_a_link_colour_on_text_that_links_nowhere_is_a_mark() -> None:
    """Only a link's own blue is default: the same colour on plain text is a colour the author chose."""
    assert _get_marks(TextRun("Oxygen", text_color="#1155cc")) == {"colour #1155cc"}


def test_a_highlight_names_its_colour() -> None:
    """FC6: two highlight colours are two marks, so a different colour does not single a choice out."""
    assert _get_marks(TextRun("Oxygen", highlight_color=YELLOW)) == {f"highlight {YELLOW}"}
    assert _get_marks(TextRun("Oxygen", highlight_color="#00ff00")) == {"highlight #00ff00"}


def test_a_text_colour_names_its_colour() -> None:
    assert _get_marks(TextRun("Oxygen", text_color="#ff0000")) == {"colour #ff0000"}


def test_a_mark_on_part_of_a_choice_is_not_a_mark() -> None:
    """FC6, Review Focus 1: bold on one word of two does not single the choice out."""
    assert _get_marks(TextRun("Carbon ", bold=True), TextRun("dioxide")) == frozenset()
    assert _get_marks(TextRun("Carbon ", bold=True), TextRun("dioxide", bold=True)) == {"bold"}


def test_a_highlight_on_trailing_whitespace_alone_is_not_a_mark() -> None:
    """FC6, Review Focus 1: a highlighted space after the choice does not mark it."""
    assert _get_marks(TextRun("Oxygen"), TextRun(" ", highlight_color=YELLOW)) == frozenset()
    assert _get_marks(TextRun("Oxygen", highlight_color=YELLOW), TextRun(" ")) == {f"highlight {YELLOW}"}


def test_a_choice_with_only_whitespace_has_no_marks() -> None:
    assert _get_marks(TextRun("  ", bold=True)) == frozenset()


@pytest.mark.parametrize("tick", ["✓", "✔", "☑", "✅"])
def test_a_ticked_choice_has_the_tick_mark(tick: str) -> None:
    assert _get_marks(TextRun(f"  {tick} Oxygen")) == {"tick"}


@pytest.mark.parametrize("text", ["Oxygen ✓", "Oxygen ✔️", "Oxygen (✓)", "Oxygen [✅]", "Oxygen✓", "  Oxygen ✓  "])
def test_a_choice_that_ends_with_a_tick_has_the_tick_mark(text: str) -> None:
    """R30, FC6: a tick at the end marks the choice like a tick at the start."""
    assert _get_marks(TextRun(text)) == {"tick"}


@pytest.mark.parametrize(
    "text", ["Oxygen ✓.", "Oxygen ✓ !", "Oxygen (✓).", "Oxygen ✓;", "Oxygen \u2714\ufe0e", "Oxygen ✓)"]
)
def test_a_tick_followed_by_punctuation_at_the_end_is_the_tick_mark(text: str) -> None:
    """R30, FC6: a full stop or other punctuation after the tick does not hide that the choice is ticked."""
    assert _get_marks(TextRun(text)) == {"tick"}


@pytest.mark.parametrize("text", ["Oxygen ( ✓", "Oxygen [ ✓", "Oxygen(✓", "Oxygen ( ✓."])
def test_a_tick_after_an_open_bracket_and_space_is_not_the_tick_mark(text: str) -> None:
    """R30: the bracket is open whether or not a space follows it, so the choice would keep half a bracket."""
    assert _get_marks(TextRun(text)) == frozenset()


def test_a_tick_in_the_middle_of_a_choice_is_not_the_tick_mark() -> None:
    """R30: the positive control of the tests above: the same tick with text after it marks nothing."""
    assert _get_marks(TextRun("Press ✓ to confirm")) == frozenset()
    assert _get_marks(TextRun("Oxygen (✓ is right)")) == frozenset()
    assert _get_marks(TextRun("Oxygen ✓")) == {"tick"}


def test_a_tick_in_brackets_that_are_not_closed_is_not_the_tick_mark() -> None:
    assert _get_marks(TextRun("Oxygen (✓")) == frozenset()


def test_a_tick_at_the_end_is_the_mark_when_the_choice_is_several_runs() -> None:
    assert _get_marks(TextRun("Oxygen "), TextRun("(", bold=True), TextRun("✓"), TextRun(")")) == {"tick"}


def test_the_marks_of_an_excerpt_are_those_of_its_runs() -> None:
    """FC6: a reference to an excerpt reads only the runs of that excerpt."""
    element = create_element("1.1", runs=(TextRun("Oxygen", bold=True), TextRun(" or Carbon dioxide")))

    marks = get_answer_marks(create_reference("1.1", "Oxygen"), _create_elements_by_id(element))
    whole = get_answer_marks(create_reference("1.1"), _create_elements_by_id(element))

    assert marks == {"bold"}
    assert whole == frozenset()


def test_the_marks_of_a_choice_in_a_cell_are_those_of_its_paragraph() -> None:
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))

    assert get_answer_marks(create_reference("1.1"), _create_elements_by_id(cell, paragraph)) == {"bold"}


def test_an_excerpt_of_an_element_that_holds_other_elements_has_no_marks() -> None:
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))

    assert get_answer_marks(create_reference("1.1", "Oxygen"), _create_elements_by_id(cell, paragraph)) == frozenset()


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
    elements = _create_elements_by_id(create_element("1.1", "Oxygen"), create_element("1.2", "Water"))

    assert is_answer_from_formatting(_create_option("1.1", "1.1"), elements) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.2"), elements) is False


def test_an_option_citing_its_own_text_by_any_reference_is_answered_from_formatting() -> None:
    """FC6, R7: two references that resolve to the same text are the same text, however they are written."""
    elements = _create_elements_by_id(create_element("1.1", "Oxygen"))

    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "Oxygen"), elements) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen"), elements) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.1", None, "Oxygen"), elements) is True
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "Oxygen "), elements) is True


def test_an_option_citing_other_text_of_its_own_element_is_not_answered_from_formatting() -> None:
    """FC6: the positive control of the test above: an excerpt that is not the choice's text is text evidence."""
    elements = _create_elements_by_id(create_element("1.1", "Oxygen (correct)"))

    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "(correct)"), elements) is False
    assert is_answer_from_formatting(_create_option("1.1", "1.1", "Oxygen", "Oxygen (correct)"), elements) is False


def test_an_option_that_is_not_correct_is_not_answered_from_formatting() -> None:
    elements = _create_elements_by_id(create_element("1.1", "Oxygen"))

    assert is_answer_from_formatting(_create_option("1.1", None), elements) is False


def _create_options(*styles: tuple[bool, dict[str, Any]]) -> tuple[list[ProblemOption], dict[str, StoryboardElement]]:
    """Create choices 1.1, 1.2 ... each correct or not, citing its own element, with the run style given."""
    elements = [
        create_element(f"1.{index}", runs=(TextRun(f"Choice {index}", **style),))
        for index, (_, style) in enumerate(styles, start=1)
    ]
    options = [
        _create_option(f"1.{index}", f"1.{index}" if is_correct else None)
        for index, (is_correct, _) in enumerate(styles, start=1)
    ]
    return options, _create_elements_by_id(*elements)


def test_the_marks_that_single_out_the_answers_are_those_only_the_correct_choices_have() -> None:
    """FC6: the one highlighted choice is singled out; highlighting a second choice takes the mark away."""
    options, elements = _create_options((True, {"highlight_color": YELLOW}), (False, {}), (False, {}))
    unsure, elements_unsure = _create_options(
        (True, {"highlight_color": YELLOW}), (False, {"highlight_color": YELLOW}), (False, {})
    )

    assert get_marks_singling_out_answers(options, elements) == {f"highlight {YELLOW}"}
    assert get_marks_singling_out_answers(unsure, elements_unsure) == frozenset()


def test_a_mark_every_choice_has_singles_out_nothing() -> None:
    options, elements = _create_options((True, {"bold": True}), (False, {"bold": True}))

    assert get_marks_singling_out_answers(options, elements) == frozenset()


def test_no_correct_choice_has_nothing_to_single_out() -> None:
    options, elements = _create_options((False, {"bold": True}), (False, {}))

    assert get_marks_singling_out_answers(options, elements) == frozenset()


def test_bold_or_underline_on_some_choices_marks_them() -> None:
    """FC1, R7: the decision follows the marks, so it holds however the answer is cited."""
    bold, bold_elements = _create_options((False, {"bold": True}), (False, {}))
    underline, underline_elements = _create_options((False, {}), (False, {"underline": True}))

    assert is_marked_by_bold_or_underline(bold, bold_elements) is True
    assert is_marked_by_bold_or_underline(underline, underline_elements) is True


def test_bold_on_every_choice_or_none_marks_nothing() -> None:
    """The positive control of the test above: a style every choice has, or none, singles nothing out."""
    every, every_elements = _create_options((False, {"bold": True}), (False, {"bold": True}))
    none, none_elements = _create_options((False, {}), (False, {}))
    highlight, highlight_elements = _create_options((False, {"highlight_color": YELLOW}), (False, {}))

    assert is_marked_by_bold_or_underline(every, every_elements) is False
    assert is_marked_by_bold_or_underline(none, none_elements) is False
    assert is_marked_by_bold_or_underline(highlight, highlight_elements) is False


def _create_ticked_options(*ticked: bool) -> tuple[list[ProblemOption], dict[str, StoryboardElement]]:
    elements = [
        create_element(f"1.{index}", f"✓ Choice {index}" if is_ticked else f"Choice {index}")
        for index, is_ticked in enumerate(ticked, start=1)
    ]
    options = [_create_option(f"1.{index}", f"1.{index}" if t else None) for index, t in enumerate(ticked, start=1)]
    return options, _create_elements_by_id(*elements)


def test_a_tick_that_marks_the_answers_is_found_on_each_ticked_choice() -> None:
    """R30: the tick singles out the correct choices, so each ticked choice is listed by its index."""
    options, elements = _create_ticked_options(True, False, True)

    assert get_answer_tick_indexes(options, elements) == [0, 2]


def test_a_tick_at_the_end_of_a_choice_is_found_on_each_ticked_choice() -> None:
    """R30, FC6: the tick singles out the correct choices wherever it is written."""
    options, elements = _create_ticked_options(False, False, False)
    elements["1.2"] = create_element("1.2", "Choice 2 ✓")

    assert get_answer_tick_indexes(options, elements) == [1]


def test_a_tick_on_every_choice_marks_no_answer() -> None:
    """R30: a tick that every choice has says nothing about the answer, so it stays in the text."""
    options, elements = _create_ticked_options(True, True)
    options[1] = _create_option("1.2", None)

    assert get_answer_tick_indexes(options, elements) == []


def test_a_tick_is_found_whoever_the_answer_is_cited_from() -> None:
    """R30, FC6: what leaks is the tick, so a ticked choice is listed when an answer key is cited."""
    options, elements = _create_ticked_options(True, False)
    options[0] = _create_option("1.1", "1.3")

    assert get_answer_tick_indexes(options, elements) == [0]


def test_a_tick_is_found_when_the_problem_has_no_correct_choice() -> None:
    """R30, FC6: a problem built with no answer must not show which choice the storyboard ticked."""
    options, elements = _create_ticked_options(True, False)
    options[0] = _create_option("1.1", None)

    assert get_answer_tick_indexes(options, elements) == [0]


def test_a_tick_is_found_when_only_the_tick_is_cited_as_the_source() -> None:
    """R30, FC6: the excerpt "✓" is not the choice's text, yet the ticked choice is still found."""
    options, elements = _create_ticked_options(True, False)
    options[0] = _create_option("1.1", "1.1", None, "✓")

    assert get_answer_tick_indexes(options, elements) == [0]


def test_a_choice_placed_without_its_tick_is_found_when_the_tick_comes_before_the_excerpt() -> None:
    """R30, F6: a ticked choice placed as an excerpt that leaves out its tick is named, so the agent places it whole."""
    options, elements = _create_ticked_options(True, False)
    options[0] = _create_option("1.1", "1.1", "Choice 1")

    assert get_choice_indexes_leaving_out_tick(options, elements) == [0]


@pytest.mark.parametrize("excerpt", ["Choice 1", "Choice 1 "])
def test_a_choice_placed_without_its_trailing_tick_is_found(excerpt: str) -> None:
    """R30, F6: a choice placed as an excerpt that leaves out the tick after it is named."""
    options, elements = _create_ticked_options(True, False)
    elements["1.1"] = create_element("1.1", "Choice 1 (✓)")
    options[0] = _create_option("1.1", "1.1", excerpt)

    assert get_choice_indexes_leaving_out_tick(options, elements) == [0]


def test_a_choice_placed_without_a_tick_followed_by_punctuation_is_found() -> None:
    options, elements = _create_ticked_options(True, False)
    elements["1.1"] = create_element("1.1", "Choice 1 ✓.")
    options[0] = _create_option("1.1", "1.1", "Choice 1")

    assert get_choice_indexes_leaving_out_tick(options, elements) == [0]


def test_a_choice_placed_without_what_follows_an_open_bracket_leaves_out_no_tick() -> None:
    """The positive control of the test above: there the tick is not one, so nothing is left out."""
    options, elements = _create_ticked_options(True, False)
    elements["1.1"] = create_element("1.1", "Choice 1 ( ✓")
    options[0] = _create_option("1.1", "1.1", "Choice 1 (")

    assert get_choice_indexes_leaving_out_tick(options, elements) == []


def test_a_choice_placed_with_its_trailing_tick_or_with_text_after_its_excerpt_does_not_leave_out_a_tick() -> None:
    """R30, F6: the positive control of the test above."""
    options, elements = _create_ticked_options(True, False)
    elements["1.1"] = create_element("1.1", "Choice 1 ✓")
    elements["1.2"] = create_element("1.2", "Choice 1 is right")
    whole = [_create_option("1.1", "1.1", "Choice 1 ✓"), _create_option("1.2", None, "Choice 1")]

    assert get_choice_indexes_leaving_out_tick(whole, elements) == []


def test_a_choice_placed_whole_or_with_text_before_its_excerpt_does_not_leave_out_a_tick() -> None:
    """R30, F6: the positive control of the test above."""
    options, elements = _create_ticked_options(True, False)
    elements["1.2"] = create_element("1.2", "Is Choice 1 right?")
    whole = [options[0], _create_option("1.2", None, "Choice 1")]

    assert get_choice_indexes_leaving_out_tick(whole, elements) == []


def test_an_element_without_its_tick_keeps_its_text_and_styles() -> None:
    """R30, FC1: only the tick and the whitespace after it go; the runs keep their styles."""
    element = create_element("1.1", runs=(TextRun("  ✔️ Car", bold=True), TextRun("bon", italic=True)))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.id == "1.1#0"
    assert stripped.runs == (TextRun("Car", bold=True), TextRun("bon", italic=True))


def test_a_tick_with_no_space_after_it_leaves_the_spaces_of_the_text_alone() -> None:
    element = create_element("1.1", "✓Carbon dioxide")

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.text == "Carbon dioxide"


def test_an_element_whose_tick_is_a_run_of_its_own_loses_that_run() -> None:
    element = create_element("1.1", runs=(TextRun("✓", text_color="#00ff00"), TextRun(" Oxygen")))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.runs == (TextRun("Oxygen"),)


def test_an_excerpt_without_its_tick_leaves_the_rest_of_the_element_out() -> None:
    element = create_element("1.1", "✓ Oxygen or Water")

    stripped = get_element_without_tick(create_reference("1.1", "✓ Oxygen"), _create_elements_by_id(element), "1.1#0")

    assert stripped.text == "Oxygen"


def test_a_cell_without_its_tick_loses_it_from_its_paragraph() -> None:
    paragraph = create_element("1.1.p", "✓ Oxygen")
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(cell, paragraph), "1.1#0")

    assert [child.text for child in stripped.children] == ["Oxygen"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Oxygen ✓", "Oxygen"),
        ("Oxygen (✓)", "Oxygen"),
        ("Oxygen [✔️]  ", "Oxygen"),
        ("Oxygen✓", "Oxygen"),
        ("Oxygen ✓.", "Oxygen."),
        ("Oxygen (✓)!", "Oxygen!"),
        ("Oxygen ✓!?", "Oxygen!?"),
        ("Oxygen ✓ 😀", "Oxygen 😀"),
        ("H₂O ✓…", "H₂O…"),
        ("Oxygen \u2714\ufe0e", "Oxygen"),
        ("Oxygen ( ✓", "Oxygen ( ✓"),
    ],
)
def test_an_element_without_its_trailing_tick_keeps_the_text_before_it(text: str, expected: str) -> None:
    """R30, FC1: the tick, its brackets and the space before it go; the text around it is as written."""
    element = create_element("1.1", text)

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.text == expected


def test_an_element_without_its_trailing_tick_keeps_the_styles_of_its_runs() -> None:
    element = create_element("1.1", runs=(TextRun("Car", bold=True), TextRun("bon ", italic=True), TextRun("✓ ")))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.runs == (TextRun("Car", bold=True), TextRun("bon", italic=True))


def test_the_punctuation_after_a_trailing_tick_keeps_its_style() -> None:
    """R30: the full stop after the tick is the author's text, so it stays, in the run it was written in."""
    element = create_element("1.1", runs=(TextRun("Oxygen ✓"), TextRun(".", bold=True)))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.runs == (TextRun("Oxygen"), TextRun(".", bold=True))


def test_a_trailing_tick_split_over_runs_loses_every_run_of_it() -> None:
    element = create_element("1.1", runs=(TextRun("Oxygen "), TextRun("(", bold=True), TextRun("✓"), TextRun(")")))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.runs == (TextRun("Oxygen"),)


def test_an_excerpt_without_its_trailing_tick_leaves_the_rest_of_the_element_out() -> None:
    element = create_element("1.1", "Water or Oxygen ✓")

    stripped = get_element_without_tick(create_reference("1.1", "Oxygen ✓"), _create_elements_by_id(element), "1.1#0")

    assert stripped.text == "Oxygen"


def test_a_cell_without_its_trailing_tick_loses_it_from_its_last_paragraph() -> None:
    first, last = create_element("1.1.p", "Oxygen"), create_element("1.1.q", "is a gas ✓")
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(first, last))

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(cell, first, last), "1.1#0")

    assert [child.text for child in stripped.children] == ["Oxygen", "is a gas"]


def test_a_tick_that_starts_and_ends_a_text_goes_from_both_ends() -> None:
    element = create_element("1.1", "✓ Oxygen ✓")

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.text == "Oxygen"


def test_a_text_that_has_no_tick_at_its_start_or_end_is_left_as_it_is() -> None:
    """The positive control of the tests above."""
    element = create_element("1.1", "Press ✓ to confirm")

    stripped = get_element_without_tick(create_reference("1.1"), _create_elements_by_id(element), "1.1#0")

    assert stripped.runs == element.runs


def test_a_link_underline_and_a_text_colour_are_marks_only_beyond_a_links_default() -> None:
    """FC6: one rule says what a mark is, for the check and for the listing the agent reads."""
    link = TextRun("Oxygen", link="https://e.org", underline=True, text_color="#1155cc")

    assert has_marked_underline(TextRun("Oxygen", underline=True)) is True
    assert has_marked_underline(link) is False
    assert get_marked_text_color_or_none(TextRun("Oxygen", text_color="#1155cc")) == "#1155cc"
    assert get_marked_text_color_or_none(link) is None
    assert get_marked_text_color_or_none(TextRun("Oxygen", link="https://e.org", text_color="#ff0000")) == "#ff0000"
    assert get_marked_text_color_or_none(TextRun("Oxygen")) is None


def test_the_elements_without_answer_marks_lose_bold_and_underline() -> None:
    """FC1: only bold and underline are dropped; the text and the other styles stay."""
    paragraph = create_element("1.1.p", runs=(TextRun("Oxygen", bold=True, underline=True, italic=True),))
    cell = create_element("1.1", kind=ElementKind.TABLE_CELL, children=(paragraph,))
    other = create_element("1.2", runs=(TextRun("Water", bold=True),))
    elements = _create_elements_by_id(cell, paragraph, other)

    stripped = get_elements_without_answer_marks(elements, ["1.1"])

    assert stripped["1.1.p"].runs == (TextRun("Oxygen", italic=True),)
    assert stripped["1.1"].children[0].runs == (TextRun("Oxygen", italic=True),)
    assert stripped["1.2"] == other
    assert elements["1.1.p"].runs[0].bold is True


def _get_stem_kind(*texts: str) -> ProblemKind | None:
    elements = [create_element(f"1.{index}", text) for index, text in enumerate(texts)]
    return get_stem_kind_or_none([create_reference(e.id) for e in elements], _create_elements_by_id(*elements))


@pytest.mark.parametrize(
    "text",
    [
        "Which of these are noble gases? Select all that apply.",
        "Choose all correct statements.",
        "Check all the correct options.",
        "Pick all that apply",
        "Select one or more correct answers.",
        "Choose one or more answers.",
        "Pick one or more.",
        "Select the correct answer(s).",
        "There may be more than one correct answer.",
        "Select the correct option(s).",
        "Select the correct choice(s).",
        "Select the correct response(s).",
        "Select one or two answers.",
        "Choose one or two.",
        "Pick one or two of the following.",
        "Choose one (or more).",
        "Choose one, or more.",
        "Select one answer or more.",
        "Select two or more.",
    ],
)
def test_a_stem_that_asks_for_all_the_correct_choices_names_a_multiple_select(text: str) -> None:
    """FC5, R31: the words of the stem decide the kind, whatever the formatting singles out."""
    assert _get_stem_kind(text) == ProblemKind.MULTIPLE_SELECT


@pytest.mark.parametrize(
    "text",
    [
        "Choose one.",
        "Pick the best answer.",
        "Select the correct answer.",
        "Select only one of the following.",
        "Select one correct answer.",
        "There is one correct answer.",
        "There is no more than one correct answer.",
        "Select no more than one.",
        "Not more than one answer is correct.",
        "Select at most one.",
        "Select one answer, or skip it.",
    ],
)
def test_a_stem_that_asks_for_one_choice_names_a_single_select(text: str) -> None:
    assert _get_stem_kind(text) == ProblemKind.SINGLE_SELECT


@pytest.mark.parametrize(
    "texts",
    [
        ("Which gas do plants take in?",),
        ("Which of these are gases?",),
        ("Choose one.", "Select all that apply."),
        ("Choose the correct answers.",),
        ("At least one correct answer is a gas.",),
        ("In one or two words, which gas is most common in air?",),
        ("Spend one or two minutes on the chart. Which line rises fastest?",),
    ],
    ids=["no words", "plural question", "both kinds", "plural answers", "at least one", "words", "minutes"],
)
def test_a_stem_that_does_not_say_how_many_to_pick_names_no_kind(texts: tuple[str, ...]) -> None:
    """The positive control of the tests above: a stem without the words, with both, or with another "one or two"."""
    assert _get_stem_kind(*texts) is None


def test_the_words_of_every_stem_element_count() -> None:
    assert _get_stem_kind("A question.", "Select all that apply.") == ProblemKind.MULTIPLE_SELECT


def test_bold_from_a_paragraph_style_never_marks_a_choice() -> None:
    """FC3: every run of a bold style shares that bold, so it singles out no answer."""
    assert _get_run_marks(TextRun("Paris", style_bold=True)) == frozenset()
    assert _get_run_marks(TextRun("Paris", bold=True)) == frozenset({"bold"})  # positive control
