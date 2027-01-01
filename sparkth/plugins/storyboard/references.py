"""Finds the storyboard text that element references name."""

# This file was generated with LLM assistance.

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import replace

from sparkth.plugins.storyboard.lib.schemas import (
    ElementReference,
)
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement, TextRun

# The characters XML 1.0 cannot hold, even as character references.
_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
# A vertical tab, which a run turns into a line break and so can hold.
_LINE_BREAK = "\u000b"


def is_storable_text(text: str) -> bool:
    """Check whether a plain text holds only characters an XML document can store.

    Args:
        text: The text to check.

    Returns:
        False when the text holds a control character, a vertical tab included, that XML cannot hold; otherwise True.
    """
    return _XML_INVALID.search(text) is None


def is_storable_run_text(text: str) -> bool:
    """Check whether the text of a run can be stored once its line breaks are marked up.

    Args:
        text: The text of a run.

    Returns:
        False when the text holds a control character other than a vertical tab that XML cannot hold; otherwise True.
    """
    return is_storable_text(text.replace(_LINE_BREAK, ""))


def get_normalised_text(text: str) -> str:
    """Get text with only its whitespace and its Unicode form normalised.

    Args:
        text: The text to normalise.

    Returns:
        The text in Unicode form NFC, with every run of whitespace turned into one space and the ends stripped.
    """
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def _get_clusters(text: str) -> list[tuple[int, int]]:
    """Get the offsets of each character of a text together with the combining marks that follow it.

    Args:
        text: The text to split.

    Returns:
        The start and end offset of each cluster, in order.
    """
    clusters: list[tuple[int, int]] = []
    for index, character in enumerate(text):
        if clusters and unicodedata.combining(character):
            clusters[-1] = (clusters[-1][0], index + 1)
        else:
            clusters.append((index, index + 1))
    return clusters


def _get_normalised_with_offsets(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Get the normalised text with, for each of its characters, the offsets it covers in the original.

    Args:
        text: The text to normalise.

    Returns:
        The normalised text, and the start and end offset in `text` of each of its characters.
    """
    characters: list[str] = []
    offsets: list[tuple[int, int]] = []
    for start, end in _get_clusters(text):
        cluster = unicodedata.normalize("NFC", text[start:end])
        if not cluster.isspace():
            characters.extend(cluster)
            offsets.extend([(start, end)] * len(cluster))
        elif characters and characters[-1] == " ":
            offsets[-1] = (offsets[-1][0], end)
        elif characters:
            characters.append(" ")
            offsets.append((start, end))
    if characters and characters[-1] == " ":
        characters.pop()
        offsets.pop()
    return "".join(characters), offsets


def get_excerpt_span(text: str, excerpt: str) -> tuple[int, int] | None:
    """Get where an excerpt sits in a text, ignoring whitespace and Unicode form differences.

    Args:
        text: The text that should hold the excerpt.
        excerpt: The part of the text to find.

    Returns:
        The start and end offset of the excerpt in `text`, or None when the text does not hold it.
    """
    needle = get_normalised_text(excerpt)
    if not needle:
        return None
    normalised, offsets = _get_normalised_with_offsets(text)
    index = normalised.find(needle)
    if index < 0:
        return None
    return offsets[index][0], offsets[index + len(needle) - 1][1]


def get_elements_by_id(storyboards: Sequence[Storyboard]) -> dict[str, StoryboardElement]:
    """Get every element of the storyboards, nested ones included, by its id.

    Args:
        storyboards: The storyboards to index.

    Returns:
        The elements keyed by id.
    """
    return {element.id: element for storyboard in storyboards for element in storyboard.all_elements}


def get_element_or_raise(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> StoryboardElement:
    """Get the element a reference names.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The whole element, whatever the reference's excerpt.

    Raises:
        ValueError: No element has the reference's id.
    """
    element = elements.get(reference.element_id)
    if element is None:
        raise ValueError(f"Element {reference.element_id} does not exist.")
    return element


def get_self_and_descendants(element: StoryboardElement) -> list[StoryboardElement]:
    """Get an element followed by everything nested in it, depth first.

    Args:
        element: The element.

    Returns:
        The element, then everything nested in it.
    """
    found = [element]
    for child in element.children:
        found.extend(get_self_and_descendants(child))
    return found


def _get_sliced_runs(runs: tuple[TextRun, ...], start: int, end: int) -> tuple[TextRun, ...]:
    """Get the part of some runs between two offsets of their joined text, keeping each run's style.

    Args:
        runs: The runs.
        start: The offset of the first character to keep.
        end: The offset after the last character to keep.

    Returns:
        The runs cut to the range, without the runs left empty.
    """
    sliced: list[TextRun] = []
    position = 0
    for run in runs:
        run_start, position = position, position + len(run.text)
        low, high = max(start, run_start), min(end, position)
        if low < high:
            sliced.append(replace(run, text=run.text[low - run_start : high - run_start]))
    return tuple(sliced)


def get_referenced_element(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> StoryboardElement:
    """Get the element a reference names, cut to its excerpt when it has one.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The element, or a copy of it holding only the runs of the excerpt.

    Raises:
        ValueError: No element has the reference's id, or the element's text does not hold the excerpt.
    """
    element = get_element_or_raise(reference, elements)
    if reference.excerpt is None:
        return element
    span = get_excerpt_span(element.text, reference.excerpt)
    if span is None:
        raise ValueError(f"The excerpt of element {element.id} is not its exact text.")
    return replace(element, runs=_get_sliced_runs(element.runs, *span))


def get_element_text(element: StoryboardElement) -> str:
    """Get an element's text; for an element that holds only other elements, theirs joined by spaces.

    Args:
        element: The element.

    Returns:
        The text.
    """
    if element.runs or not element.children:
        return element.text
    return " ".join(text for text in (get_element_text(child) for child in element.children) if text)


def get_reference_text(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> str:
    """Get the plain text a reference names, copied exactly from the element.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The element's text, or the part of it the excerpt covers, without any markup; a soft line break becomes a
        space, because plain text holds no line break.

    Raises:
        ValueError: No element has the reference's id, the element's text does not hold the excerpt, or the text holds
            another character an XML document cannot store.
    """
    element = get_element_or_raise(reference, elements)
    text = get_element_text(element)
    if reference.excerpt is not None:
        span = get_excerpt_span(text, reference.excerpt)
        if span is None:
            raise ValueError(f"The excerpt of element {element.id} is not its exact text.")
        text = text[span[0] : span[1]]
    text = text.replace(_LINE_BREAK, " ")
    if not is_storable_text(text):
        raise ValueError(f"Element {element.id} holds a character the LMS cannot store.")
    return text
