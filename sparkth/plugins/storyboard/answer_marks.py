"""Reads what a select problem's choices and stem say about its answer.

The formatting and the tick that mark a choice as correct are read and taken off the choice. The words of a stem that
say how many choices to pick name the kind of select problem.
"""

# This file was generated with LLM assistance.

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from sparkth.plugins.storyboard.constants import LINK_TEXT_COLOR
from sparkth.plugins.storyboard.enums import ProblemKind
from sparkth.plugins.storyboard.lib.schemas import ElementReference, ProblemOption
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.references import (
    get_element_or_raise,
    get_excerpt_span,
    get_normalised_text,
    get_reference_text,
    get_referenced_element,
    get_self_and_descendants,
)

# The characters a choice starts with when the author ticks it.
_TICKS = ("✓", "✔", "☑", "✅")

# What follows a tick and goes with it: whitespace and the variation selector that makes a tick an emoji.
_AFTER_TICK = re.compile(r"^[\s\ufe0f]+")

# The mark of a choice that starts with a tick.
_TICK_MARK = "tick"

# The marks that bold and underline give, which the author's text shows to learners.
_STYLE_MARKS = ("bold", "underline")


# The words of a stem that ask for every correct choice.
_ASKS_FOR_ALL = re.compile(
    r"\b(?:(?:select|choose|pick|check|mark|tick)\s+all|all\s+(?:that|which)\s+apply|all\s+(?:of\s+)?the\s+correct"
    r"|all\s+correct)\b",
    re.IGNORECASE,
)

# The words of a stem that ask for one choice.
_ASKS_FOR_ONE = re.compile(
    r"\b(?:(?:select|choose|pick|check|mark|tick)\s+(?:only\s+)?(?:one|1)"
    r"|(?:select|choose|pick)\s+the\s+(?:single\s+)?(?:best|correct|right)\s+(?:answer|option|choice|response)"
    r"|only\s+one|one\s+correct)\b",
    re.IGNORECASE,
)


def _get_all_runs(element: StoryboardElement) -> tuple[TextRun, ...]:
    """Get the runs of an element, or of the elements inside it, in reading order.

    Args:
        element: The element.

    Returns:
        The element's own runs; for an element that holds only other elements, theirs.
    """
    if element.runs or not element.children:
        return element.runs
    return tuple(run for child in element.children for run in _get_all_runs(child))


def _get_referenced_runs(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> tuple[TextRun, ...]:
    """Get the runs of the text a reference names.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The runs of the excerpt, or of the whole element; none for an excerpt of an element that holds other elements.

    Raises:
        ValueError: No element has the reference's id, or the element's text does not hold the excerpt.
    """
    element = get_element_or_raise(reference, elements)
    if element.runs or not element.children:
        return get_referenced_element(reference, elements).runs
    return () if reference.excerpt is not None else _get_all_runs(element)


def get_stem_kind_or_none(
    stem: Sequence[ElementReference], elements: Mapping[str, StoryboardElement]
) -> ProblemKind | None:
    """Get the kind of select problem a stem names by saying how many choices to pick.

    Args:
        stem: The references to the elements holding the question.
        elements: The elements by id.

    Returns:
        A multiple select when the stem asks for every correct choice, a single select when it asks for one choice,
        and none when it says neither or says both.

    Raises:
        ValueError: No element has a reference's id, or an element's text does not hold the excerpt.
    """
    text = " ".join(get_reference_text(reference, elements) for reference in stem)
    asks_for_all, asks_for_one = _ASKS_FOR_ALL.search(text), _ASKS_FOR_ONE.search(text)
    if asks_for_all and not asks_for_one:
        return ProblemKind.MULTIPLE_SELECT
    if asks_for_one and not asks_for_all:
        return ProblemKind.SINGLE_SELECT
    return None


def has_marked_underline(run: TextRun) -> bool:
    """Check whether a run's underline is one the author chose.

    Args:
        run: The run.

    Returns:
        True when the run is underlined and is not a link, because Google Docs underlines every link.
    """
    return run.underline and run.link is None


def get_marked_text_color_or_none(run: TextRun) -> str | None:
    """Get the text colour of a run when the author chose it.

    Args:
        run: The run.

    Returns:
        The colour, or None when the run has none or has the blue Google Docs gives every link.
    """
    if run.text_color is None or (run.link is not None and run.text_color == LINK_TEXT_COLOR):
        return None
    return run.text_color


def _get_run_marks(run: TextRun) -> frozenset[str]:
    """Get the formatting of a run that can mark a choice.

    Args:
        run: The run.

    Returns:
        The marks of the run. A link's underline and blue text colour are not marks, because every link has them.
    """
    marks = set()
    if run.bold:
        marks.add("bold")
    if has_marked_underline(run):
        marks.add("underline")
    if run.highlight_color is not None:
        marks.add(f"highlight {run.highlight_color}")
    text_color = get_marked_text_color_or_none(run)
    if text_color is not None:
        marks.add(f"colour {text_color}")
    return frozenset(marks)


def get_answer_marks(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> frozenset[str]:
    """Get the formatting that covers every character of the text a reference names, apart from whitespace.

    A mark on part of the text, or on whitespace alone, is not a mark of the text.

    Args:
        reference: The reference to a choice's text.
        elements: The elements by id.

    Returns:
        `bold`, `underline`, `highlight <colour>` and `colour <colour>` when every run with text has it, and `tick`
        when the text starts with a tick; none when the text is only whitespace.

    Raises:
        ValueError: No element has the reference's id, or the element's text does not hold the excerpt.
    """
    runs = _get_referenced_runs(reference, elements)
    written = [run for run in runs if run.text.strip()]
    if not written:
        return frozenset()
    marks = frozenset.intersection(*(_get_run_marks(run) for run in written))
    if "".join(run.text for run in runs).strip().startswith(_TICKS):
        marks |= {_TICK_MARK}
    return marks


def is_answer_from_formatting(option: ProblemOption, elements: Mapping[str, StoryboardElement]) -> bool:
    """Check whether a choice is correct because of how its own text looks.

    Args:
        option: The choice.
        elements: The elements by id.

    Returns:
        True when the choice is correct and its source is its own element: whole, or text the same as the choice's.

    Raises:
        ValueError: The source and the choice are excerpts of one element, and one of the excerpts is not in its text.
    """
    source = option.correct_source
    if not option.correct or source is None or source.element_id != option.text.element_id:
        return False
    if source.excerpt is None:
        return True
    shown = get_normalised_text(get_reference_text(option.text, elements))
    return get_normalised_text(get_reference_text(source, elements)) == shown


def _get_option_marks(
    options: Sequence[ProblemOption], elements: Mapping[str, StoryboardElement]
) -> list[frozenset[str]]:
    """Get the marks of each choice's text.

    Args:
        options: The choices of a problem.
        elements: The elements by id.

    Returns:
        The marks of each choice, in order.

    Raises:
        ValueError: A choice's element is unknown or its excerpt is not in its text.
    """
    return [get_answer_marks(option.text, elements) for option in options]


def get_marks_singling_out_answers(
    options: Sequence[ProblemOption], elements: Mapping[str, StoryboardElement]
) -> frozenset[str]:
    """Get the marks that every correct choice has and no other choice has.

    Args:
        options: The choices of a problem.
        elements: The elements by id.

    Returns:
        The marks; none when no choice is correct or no mark tells the correct choices from the others.

    Raises:
        ValueError: A choice's element is unknown or its excerpt is not in its text.
    """
    marks = _get_option_marks(options, elements)
    correct = [mark for option, mark in zip(options, marks, strict=True) if option.correct]
    others = [mark for option, mark in zip(options, marks, strict=True) if not option.correct]
    if not correct:
        return frozenset()
    return frozenset.intersection(*correct) - frozenset().union(*others)


def is_marked_by_bold_or_underline(options: Sequence[ProblemOption], elements: Mapping[str, StoryboardElement]) -> bool:
    """Check whether bold or underline sets some choices apart from the others.

    Args:
        options: The choices of a problem.
        elements: The elements by id.

    Returns:
        True when some choice has the bold or underline mark and not every choice does.

    Raises:
        ValueError: A choice's element is unknown or its excerpt is not in its text.
    """
    marks = _get_option_marks(options, elements)
    return any(
        any(style in mark for mark in marks) and not all(style in mark for mark in marks) for style in _STYLE_MARKS
    )


def get_answer_tick_indexes(options: Sequence[ProblemOption], elements: Mapping[str, StoryboardElement]) -> list[int]:
    """Get the position of each choice whose tick marks it as a correct answer.

    A tick marks the answer when some choices have it and others do not, whoever the answer is cited from. A tick that
    every choice has says nothing about the answer.

    Args:
        options: The choices of a problem.
        elements: The elements by id.

    Returns:
        The positions of the ticked choices, in order; none when no choice is ticked or every choice is.

    Raises:
        ValueError: A choice's element is unknown or its excerpt is not in its text.
    """
    ticked = [index for index, marks in enumerate(_get_option_marks(options, elements)) if _TICK_MARK in marks]
    return [] if len(ticked) == len(options) else ticked


def get_choice_indexes_leaving_out_tick(
    options: Sequence[ProblemOption], elements: Mapping[str, StoryboardElement]
) -> list[int]:
    """Get the position of each choice that is placed as an excerpt that leaves out the tick before it.

    Args:
        options: The choices of a problem.
        elements: The elements by id.

    Returns:
        The positions, in order; none when every choice is placed whole or its excerpt has other text before it.

    Raises:
        ValueError: A choice's element is unknown or its excerpt is not in its text.
    """
    indexes = []
    for index, option in enumerate(options):
        if option.text.excerpt is None:
            continue
        text = get_reference_text(ElementReference(element_id=option.text.element_id), elements)
        span = get_excerpt_span(text, option.text.excerpt)
        if span is not None and text[: span[0]].strip().rstrip("\ufe0f") in _TICKS:
            indexes.append(index)
    return indexes


def _get_runs_without_tick(runs: tuple[TextRun, ...]) -> tuple[TextRun, ...]:
    """Get runs without the tick their text starts with, nor the whitespace around it.

    Args:
        runs: The runs.

    Returns:
        The runs with the leading whitespace, the tick and the whitespace after it taken off; a run left empty is
        dropped and every style stays.
    """
    kept: list[TextRun] = []
    looking = True
    for run in runs:
        if not looking:
            kept.append(run)
            continue
        text = run.text.lstrip()
        if text.startswith(_TICKS):
            text = _AFTER_TICK.sub("", text[1:])
            looking = not text
        elif text:
            looking = False
        if text:
            kept.append(replace(run, text=text))
    return tuple(kept)


def _get_element_without_tick(element: StoryboardElement) -> StoryboardElement:
    """Get an element without the tick its text starts with.

    Args:
        element: The element.

    Returns:
        A copy of the element; for an element that holds other elements, the tick goes from the first one with text.
    """
    if element.runs or not element.children:
        return replace(element, runs=_get_runs_without_tick(element.runs))
    children = list(element.children)
    for index, child in enumerate(children):
        if child.text.strip():
            children[index] = _get_element_without_tick(child)
            break
    return replace(element, children=tuple(children))


def get_element_without_tick(
    reference: ElementReference, elements: Mapping[str, StoryboardElement], element_id: str
) -> StoryboardElement:
    """Get the element a reference names, cut to its excerpt, without the tick its text starts with.

    Args:
        reference: The reference to a choice's text.
        elements: The elements by id.
        element_id: The id the copy takes, so it can sit beside the element it comes from.

    Returns:
        The copy, with every other character and style as written.

    Raises:
        ValueError: No element has the reference's id, or the element's text does not hold the excerpt.
    """
    return replace(_get_element_without_tick(get_referenced_element(reference, elements)), id=element_id)


def _get_element_without_answer_marks(element: StoryboardElement) -> StoryboardElement:
    """Get an element, and the elements inside it, with every run neither bold nor underlined.

    Args:
        element: The element.

    Returns:
        A copy of the element.
    """
    return replace(
        element,
        runs=tuple(replace(run, bold=False, underline=False) for run in element.runs),
        children=tuple(_get_element_without_answer_marks(child) for child in element.children),
    )


def get_elements_without_answer_marks(
    elements: Mapping[str, StoryboardElement], element_ids: Collection[str]
) -> dict[str, StoryboardElement]:
    """Get the elements with the bold and underline taken off the named elements and everything nested in them.

    Args:
        elements: The elements by id.
        element_ids: The ids of the elements to take bold and underline off; an id no element has is skipped.

    Returns:
        A copy of the elements. The others are as they were, and so is every run's text.
    """
    copy = dict(elements)
    for element_id in element_ids:
        if element_id in elements:
            for nested in get_self_and_descendants(_get_element_without_answer_marks(elements[element_id])):
                copy[nested.id] = nested
    return copy
