"""Open edX problem OLX and drag and drop fields built from a resolved problem.

Authored with LLM (Claude) assistance.
"""

import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from typing import Any

from sparkth.plugins.openedx.exceptions import ProblemNotBuilt
from sparkth.plugins.storyboard.lib import ProblemKind, ShowAnswerRule
from sparkth.plugins.storyboard.lib.schemas import ResolvedOption, ResolvedProblem

# The kinds that become problem OLX; drag and drop and open response are separate XBlocks with fields of their own.
OLX_PROBLEM_KINDS = frozenset(
    {
        ProblemKind.SINGLE_SELECT,
        ProblemKind.MULTIPLE_SELECT,
        ProblemKind.DROPDOWN,
        ProblemKind.TEXT_INPUT,
        ProblemKind.NUMERICAL_INPUT,
    }
)

# Studio's value of each rule for when a problem shows its answer.
SHOW_ANSWER_VALUES: dict[ShowAnswerRule, str] = {
    ShowAnswerRule.ALWAYS: "always",
    ShowAnswerRule.AFTER_ATTEMPT: "attempted_no_past_due",
    ShowAnswerRule.AFTER_DUE: "past_due",
    ShowAnswerRule.AFTER_ALL_ATTEMPTS: "after_all_attempts",
    ShowAnswerRule.NEVER: "never",
}

# The tag of the one response element each kind of problem holds.
_RESPONSE_TAGS: dict[ProblemKind, str] = {
    ProblemKind.SINGLE_SELECT: "multiplechoiceresponse",
    ProblemKind.MULTIPLE_SELECT: "choiceresponse",
    ProblemKind.DROPDOWN: "optionresponse",
    ProblemKind.TEXT_INPUT: "stringresponse",
    ProblemKind.NUMERICAL_INPUT: "numericalresponse",
}

_INPUT_KINDS = frozenset({ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT})

# Where the first zone of a drag and drop problem sits, the gap between zones, and a zone's size.
_ZONE_ORIGIN = 10
_ZONE_STEP = 210
_ZONE_WIDTH = 200
_ZONE_HEIGHT = 100

# A drag and drop XBlock is graded, and so limits attempts, only in this mode; otherwise it is in the other.
_DRAG_AND_DROP_GRADED_MODE = "assessment"
_DRAG_AND_DROP_UNGRADED_MODE = "standard"

# A numerical range as capa reads it: bounds in brackets (or parentheses), separated by a comma.
_NUMERICAL_RANGE = re.compile(r"^[\[(](?P<low>.+),(?P<high>.+)[\])]$")
# A tolerance capa compares with: a number, optionally a percentage.
_TOLERANCE = re.compile(r"^\s*-?\d+(\.\d+)?\s*%?\s*$")
# An apostrophe capa cannot keep in a dropdown option: one that is not between two ASCII letters.
_UNSAFE_APOSTROPHE = re.compile(r"(?<![A-Za-z])'|'(?![A-Za-z])")


def _parse_fragment(html: str) -> ET.Element:
    """Parse an HTML fragment into a ``div`` that holds its content.

    Raises:
        ProblemNotBuilt: When the fragment is not well-formed markup.
    """
    try:
        return ET.fromstring(f"<div>{html}</div>")
    except ET.ParseError as err:
        raise ProblemNotBuilt(f"Markup is not well formed ({err}): {html!r}") from err


def _append_html(parent: ET.Element, html: str) -> None:
    """Append the content of an HTML fragment to the empty element ``parent``, text and elements unchanged.

    Args:
        parent: The element, with no content yet, that receives the fragment.
        html: The fragment.

    Raises:
        ProblemNotBuilt: When the fragment is not well-formed markup.
    """
    wrapper = _parse_fragment(html)
    parent.text = wrapper.text
    for child in list(wrapper):
        parent.append(child)


def _create_html_element(tag: str, html: str, **attributes: str) -> ET.Element:
    """Create an element named ``tag`` that holds the content of an HTML fragment."""
    element = ET.Element(tag, attributes)
    _append_html(element, html)
    return element


def _append_stem(response: ET.Element, stem_html: str) -> None:
    """Append the question to a response: as its label when it is one paragraph, else as its elements.

    Args:
        response: The response element that receives the question.
        stem_html: The question's HTML.

    Raises:
        ProblemNotBuilt: When the question is not well-formed markup.
    """
    wrapper = _parse_fragment(stem_html)
    only_paragraph = len(wrapper) == 1 and wrapper[0].tag == "p" and not (wrapper.text or "").strip()
    if only_paragraph and not (wrapper[0].tail or "").strip():
        label = ET.SubElement(response, "label")
        label.text = wrapper[0].text
        for child in list(wrapper[0]):
            label.append(child)
        return
    _append_html(response, stem_html)


def _create_response_root(problem: ResolvedProblem, **response_attributes: str) -> tuple[ET.Element, ET.Element]:
    """Create the problem root and the response element of the problem's kind, holding the question.

    Args:
        problem: The resolved problem.
        **response_attributes: The attributes of the response element.

    Returns:
        The root and its response element.

    Raises:
        ProblemNotBuilt: When the question is not well-formed markup.
    """
    root = ET.Element("problem")
    response = ET.SubElement(root, _RESPONSE_TAGS[problem.kind], response_attributes)
    _append_stem(response, problem.stem_html)
    return root, response


def _finish_problem(root: ET.Element, response: ET.Element, problem: ResolvedProblem) -> ET.Element:
    """Finish the problem: put its explanation in the response and its hints after it.

    Args:
        root: The problem element.
        response: The response element of the problem, which receives the explanation.
        problem: The resolved problem.

    Returns:
        The root.

    Raises:
        ProblemNotBuilt: When the explanation or a hint is not well-formed markup.
    """
    if problem.explanation_html is not None:
        solution = ET.SubElement(response, "solution")
        solution.append(_create_html_element("div", problem.explanation_html, **{"class": "detailed-solution"}))
    if problem.hints_html:
        demand_hint = ET.SubElement(root, "demandhint")
        for hint_html in problem.hints_html:
            demand_hint.append(_create_html_element("hint", hint_html))
    return root


def _create_choice(option: ResolvedOption, hint_attributes: dict[str, str]) -> ET.Element:
    """Create a choice holding the option's HTML, with its feedback as a hint when it has any.

    Args:
        option: The resolved option.
        hint_attributes: The attributes of the hint that holds the option's feedback.

    Returns:
        The choice element.

    Raises:
        ProblemNotBuilt: When the option or its feedback is not well-formed markup.
    """
    choice = _create_html_element("choice", option.html, correct="true" if option.correct else "false")
    if option.feedback_html is not None:
        choice.append(_create_html_element("choicehint", option.feedback_html, **hint_attributes))
    return choice


def _create_single_select(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem with one correct choice."""
    root, response = _create_response_root(problem)
    group = ET.SubElement(response, "choicegroup", {"type": "MultipleChoice"})
    for option in problem.options:
        group.append(_create_choice(option, {}))
    return _finish_problem(root, response, problem)


def _create_multiple_select(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem with checkboxes."""
    root, response = _create_response_root(problem)
    group = ET.SubElement(response, "checkboxgroup")
    for option in problem.options:
        group.append(_create_choice(option, {"selected": "true"}))
    return _finish_problem(root, response, problem)


def _create_dropdown(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a dropdown problem, whose options hold plain text."""
    root, response = _create_response_root(problem)
    input_ = ET.SubElement(response, "optioninput")
    for option in problem.options:
        element = ET.SubElement(input_, "option", {"correct": "True" if option.correct else "False"})
        element.text = option.text
        if option.feedback_html is not None:
            element.append(_create_html_element("optionhint", option.feedback_html))
    return _finish_problem(root, response, problem)


def _create_text_input(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem answered with text, that accepts each of its answers."""
    first, *others = problem.answers
    root, response = _create_response_root(problem, answer=first.text, type="ci")
    for answer in others:
        ET.SubElement(response, "additional_answer", {"answer": answer.text})
    ET.SubElement(response, "textline", {"size": "20"})
    return _finish_problem(root, response, problem)


def _create_numerical_input(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem answered with a number, within its tolerance when it has one."""
    first, *others = problem.answers
    root, response = _create_response_root(problem, answer=first.text)
    for answer in others:
        ET.SubElement(response, "additional_answer", {"answer": answer.text})
    if problem.tolerance is not None:
        ET.SubElement(response, "responseparam", {"type": "tolerance", "default": problem.tolerance})
    ET.SubElement(response, "formulaequationinput")
    return _finish_problem(root, response, problem)


_ROOT_BUILDERS: dict[ProblemKind, Callable[[ResolvedProblem], ET.Element]] = {
    ProblemKind.SINGLE_SELECT: _create_single_select,
    ProblemKind.MULTIPLE_SELECT: _create_multiple_select,
    ProblemKind.DROPDOWN: _create_dropdown,
    ProblemKind.TEXT_INPUT: _create_text_input,
    ProblemKind.NUMERICAL_INPUT: _create_numerical_input,
}


def _check_dropdown_options_survive_capa(problem: ResolvedProblem) -> None:
    """Check that capa keeps each dropdown option's text whole when it reads the option list.

    Raises:
        ProblemNotBuilt: When an option has an apostrophe that is not between two ASCII letters.
    """
    for option in problem.options:
        if _UNSAFE_APOSTROPHE.search(option.text):
            raise ProblemNotBuilt(f"The dropdown option {option.text!r} has an apostrophe capa cannot keep")


def _is_number_or_range(answer: str) -> bool:
    """Check whether capa can read the answer as a number, or as a range whose bounds are numbers."""
    bounds = _NUMERICAL_RANGE.match(answer.strip())
    texts = [bounds["low"], bounds["high"]] if bounds else [answer]
    try:
        for text in texts:
            complex(text)
    except ValueError:
        return False
    return True


def _get_numerical_reason_or_none(problem: ResolvedProblem) -> str | None:
    """Get why capa cannot grade a numerical problem's answers or tolerance, or None when it can."""
    for answer in problem.answers:
        if not _is_number_or_range(answer.text):
            return f"its answer {answer.text!r} is not a number or a range of numbers"
    if problem.tolerance is not None and not _TOLERANCE.match(problem.tolerance):
        return f"its tolerance {problem.tolerance!r} is not a number or a percentage"
    return None


def get_ungradable_reason_or_none(problem: ResolvedProblem) -> str | None:
    """Get why capa cannot grade an input problem, or None when it can.

    - A text or numerical input problem with no answer cannot be graded.
    - A numerical problem whose answer or tolerance capa cannot read as a number cannot be graded.
    - Every other problem, select and drag and drop problems included, has nothing capa refuses.

    Args:
        problem: The resolved problem.

    Returns:
        The reason, or None when the problem is gradable or is not an input problem.
    """
    if problem.kind in _INPUT_KINDS and not problem.answers:
        return "it has no answer"
    if problem.kind == ProblemKind.NUMERICAL_INPUT:
        return _get_numerical_reason_or_none(problem)
    return None


def _check_problem_has_what_its_kind_needs(problem: ResolvedProblem) -> None:
    """Check that the problem has an Open edX problem OLX and holds what its kind needs.

    A select problem needs no correct option: capa accepts a problem with none marked.

    Raises:
        ProblemNotBuilt: When the kind has no OLX, or capa cannot grade an input problem.
    """
    if problem.kind not in OLX_PROBLEM_KINDS:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem has no problem OLX")
    reason = get_ungradable_reason_or_none(problem)
    if reason is not None:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem cannot be graded: {reason}")
    if problem.kind == ProblemKind.DROPDOWN:
        _check_dropdown_options_survive_capa(problem)


def _check_root(root: ET.Element, kind: ProblemKind) -> None:
    """Check that the root is a problem holding exactly one response element of the kind's tag.

    Raises:
        ProblemNotBuilt: When it is not.
    """
    if root.tag != "problem":
        raise ProblemNotBuilt(f"The root is <{root.tag}>, not <problem>")
    responses = root.findall(_RESPONSE_TAGS[kind])
    if len(responses) != 1:
        raise ProblemNotBuilt(
            f"A {kind.value} problem needs exactly one <{_RESPONSE_TAGS[kind]}>, found {len(responses)}"
        )


def get_problem_olx(problem: ResolvedProblem) -> str:
    """Get the OLX of a problem, with every part of the storyboard's wording kept as written.

    Args:
        problem: The resolved problem.

    Returns:
        The problem's OLX, with text and attribute values XML-escaped.

    Raises:
        ProblemNotBuilt: When the kind has no OLX, the problem lacks what its kind needs, or a
            markup fragment is not well formed.
    """
    _check_problem_has_what_its_kind_needs(problem)
    root = _ROOT_BUILDERS[problem.kind](problem)
    _check_root(root, problem.kind)
    return ET.tostring(root, encoding="unicode")


def get_problem_metadata(problem: ResolvedProblem) -> dict[str, Any]:
    """Get the Studio settings of a problem that its storyboard set: weight, attempts and show-answer rule.

    Args:
        problem: The resolved problem.

    Returns:
        The ``weight``, ``max_attempts`` and ``showanswer`` the storyboard set; the rest are left out.
    """
    metadata: dict[str, Any] = {}
    if problem.weight is not None:
        metadata["weight"] = float(problem.weight.value)
    if problem.attempts is not None:
        metadata["max_attempts"] = int(problem.attempts.value)
    if problem.show_answer is not None:
        metadata["showanswer"] = SHOW_ANSWER_VALUES[problem.show_answer]
    return metadata


@dataclass(frozen=True)
class DragAndDropFields:
    """The fields of a drag and drop XBlock that a problem sets.

    Attributes:
        question_text: The question's HTML, as the XBlock's ``question_text`` field.
        mode: The XBlock's ``mode``: ``assessment`` when the problem limits attempts, else ``standard``.
        data: The XBlock's ``data`` field: zones, items, explanation, feedback and the target image.
    """

    question_text: str
    mode: str
    data: dict[str, Any]


def _create_blank_target_image(zone_count: int) -> str:
    """Create a blank SVG data URI as wide and tall as the row of ``zone_count`` zones, plus its margins."""
    width = 2 * _ZONE_ORIGIN + zone_count * _ZONE_STEP
    height = 2 * _ZONE_ORIGIN + _ZONE_HEIGHT
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width), "height": str(height)})
    return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(ET.tostring(svg, encoding="unicode"))


def get_drag_and_drop_fields(problem: ResolvedProblem) -> DragAndDropFields:
    """Get the fields of a drag and drop XBlock for a problem: its question, mode and ``data``.

    The zones sit in one row on a blank image, and the text of zones and items is HTML-escaped, because
    the XBlock renders it as HTML.

    Args:
        problem: The resolved drag and drop problem.

    Returns:
        The question, the mode and the ``data`` with the zones, the items, the explanation when the problem
        has one, and the empty feedback and image-description fields the XBlock expects.

    Raises:
        ProblemNotBuilt: When the problem is not a drag and drop problem, or has hints, which the XBlock cannot hold.
    """
    if problem.kind != ProblemKind.DRAG_AND_DROP:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem is not a drag and drop problem")
    if problem.hints_html:
        raise ProblemNotBuilt("A drag and drop problem cannot hold hints")
    zones = [
        {
            "uid": zone.key,
            "title": escape(zone.title, quote=False),
            "description": "",
            "x": _ZONE_ORIGIN + index * _ZONE_STEP,
            "y": _ZONE_ORIGIN,
            "width": _ZONE_WIDTH,
            "height": _ZONE_HEIGHT,
        }
        for index, zone in enumerate(problem.zones)
    ]
    items = [
        {
            "id": index,
            "displayName": escape(item.text, quote=False),
            "zones": item.zone_keys,
            "feedback": {"correct": "", "incorrect": ""},
            "imageURL": "",
        }
        for index, item in enumerate(problem.items)
    ]
    data: dict[str, Any] = {
        "zones": zones,
        "items": items,
        "feedback": {"start": "", "finish": ""},
        "targetImg": _create_blank_target_image(len(zones)),
        "targetImgDescription": "",
        "displayLabels": True,
    }
    if problem.explanation_html is not None:
        data["explanation"] = problem.explanation_html
    mode = _DRAG_AND_DROP_GRADED_MODE if problem.attempts is not None else _DRAG_AND_DROP_UNGRADED_MODE
    return DragAndDropFields(problem.stem_html, mode, data)
