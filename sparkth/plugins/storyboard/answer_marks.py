"""Reads the formatting that marks a choice of a select problem as correct."""

# This file was generated with LLM assistance.

from collections.abc import Collection, Mapping
from dataclasses import replace

from sparkth.plugins.storyboard.constants import LINK_TEXT_COLOR
from sparkth.plugins.storyboard.lib.schemas import ElementReference, ProblemOption
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.references import get_element_or_raise, get_referenced_element

# The characters a choice starts with when the author ticks it.
_TICKS = ("✓", "✔", "☑", "✅")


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
    if run.underline and run.link is None:
        marks.add("underline")
    if run.highlight_color is not None:
        marks.add(f"highlight {run.highlight_color}")
    if run.text_color is not None and not (run.link is not None and run.text_color == LINK_TEXT_COLOR):
        marks.add(f"colour {run.text_color}")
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
        marks |= {"tick"}
    return marks


def is_answer_from_formatting(option: ProblemOption) -> bool:
    """Check whether a choice is correct because of how its own text looks.

    Args:
        option: The choice.

    Returns:
        True when the choice is correct and the element that says so is its own text, whole or the same excerpt.
    """
    source = option.correct_source
    if not option.correct or source is None:
        return False
    return source.element_id == option.text.element_id and source.excerpt in (option.text.excerpt, None)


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


def _get_nested_elements(element: StoryboardElement) -> list[StoryboardElement]:
    """Get an element followed by everything nested in it.

    Args:
        element: The element.

    Returns:
        The element and the elements inside it, depth first.
    """
    return [element, *(nested for child in element.children for nested in _get_nested_elements(child))]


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
            for nested in _get_nested_elements(_get_element_without_answer_marks(elements[element_id])):
                copy[nested.id] = nested
    return copy
