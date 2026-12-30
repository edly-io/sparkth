"""Open edX problem OLX and drag and drop fields built from a resolved problem.

Authored with LLM (Claude) assistance.
"""

import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

from sparkth.plugins.openedx.exceptions import ProblemNotBuilt
from sparkth.plugins.storyboard.lib import ProblemKind, ShowAnswerRule
from sparkth.plugins.storyboard.lib.schemas import ResolvedOption, ResolvedProblem

# The kinds that become problem OLX; drag and drop is a separate XBlock with fields of its own.
OLX_PROBLEM_KINDS = frozenset(kind for kind in ProblemKind if kind != ProblemKind.DRAG_AND_DROP)

# Studio's value of each rule for when a problem shows its answer.
SHOW_ANSWER_VALUES: dict[ShowAnswerRule, str] = {
    ShowAnswerRule.ALWAYS: "always",
    ShowAnswerRule.AFTER_ATTEMPT: "attempted",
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

_SELECT_KINDS = frozenset({ProblemKind.SINGLE_SELECT, ProblemKind.MULTIPLE_SELECT, ProblemKind.DROPDOWN})
_INPUT_KINDS = frozenset({ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT})

# Where the first zone of a drag and drop problem sits, the gap between zones, and a zone's size.
_ZONE_ORIGIN = 10
_ZONE_STEP = 210
_ZONE_WIDTH = 200
_ZONE_HEIGHT = 100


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
    """Write the content of an HTML fragment into the empty element ``parent``, text and elements unchanged.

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
    """Write the question into a response: as its label when it is one paragraph, else as its elements."""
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
    """Create the problem root and the response element of the problem's kind, holding the question."""
    root = ET.Element("problem")
    response = ET.SubElement(root, _RESPONSE_TAGS[problem.kind], response_attributes)
    _append_stem(response, problem.stem_html)
    return root, response


def _finish_problem(root: ET.Element, problem: ResolvedProblem) -> ET.Element:
    """Add the explanation to the response and the hints after it, then return the root."""
    if problem.explanation_html is not None:
        solution = ET.SubElement(root[0], "solution")
        solution.append(_create_html_element("div", problem.explanation_html, **{"class": "detailed-solution"}))
    if problem.hints_html:
        demand_hint = ET.SubElement(root, "demandhint")
        for hint_html in problem.hints_html:
            demand_hint.append(_create_html_element("hint", hint_html))
    return root


def _create_choice(option: ResolvedOption, selected_hint: bool) -> ET.Element:
    """Create a choice holding the option's HTML, with its feedback as a hint when it has any."""
    choice = _create_html_element("choice", option.html, correct="true" if option.correct else "false")
    if option.feedback_html is not None:
        attributes = {"selected": "true"} if selected_hint else {}
        choice.append(_create_html_element("choicehint", option.feedback_html, **attributes))
    return choice


def _create_single_select(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem with one correct choice."""
    root, response = _create_response_root(problem)
    group = ET.SubElement(response, "choicegroup", {"type": "MultipleChoice"})
    for option in problem.options:
        group.append(_create_choice(option, selected_hint=False))
    return _finish_problem(root, problem)


def _create_multiple_select(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem with checkboxes."""
    root, response = _create_response_root(problem)
    group = ET.SubElement(response, "checkboxgroup")
    for option in problem.options:
        group.append(_create_choice(option, selected_hint=True))
    return _finish_problem(root, problem)


def _create_dropdown(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a dropdown problem, whose options hold plain text."""
    root, response = _create_response_root(problem)
    input_ = ET.SubElement(response, "optioninput")
    for option in problem.options:
        element = ET.SubElement(input_, "option", {"correct": "True" if option.correct else "False"})
        element.text = option.text
        if option.feedback_html is not None:
            element.append(_create_html_element("optionhint", option.feedback_html))
    return _finish_problem(root, problem)


def _create_text_input(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem answered with text, that accepts each of its answers."""
    first, *others = problem.answers
    root, response = _create_response_root(problem, answer=first.text, type="ci")
    for answer in others:
        ET.SubElement(response, "additional_answer", {"answer": answer.text})
    ET.SubElement(response, "textline", {"size": "20"})
    return _finish_problem(root, problem)


def _create_numerical_input(problem: ResolvedProblem) -> ET.Element:
    """Create the OLX of a problem answered with a number, within its tolerance when it has one."""
    root, response = _create_response_root(problem, answer=problem.answers[0].text)
    if problem.tolerance is not None:
        ET.SubElement(response, "responseparam", {"type": "tolerance", "default": problem.tolerance})
    ET.SubElement(response, "formulaequationinput")
    return _finish_problem(root, problem)


_ROOT_BUILDERS: dict[ProblemKind, Callable[[ResolvedProblem], ET.Element]] = {
    ProblemKind.SINGLE_SELECT: _create_single_select,
    ProblemKind.MULTIPLE_SELECT: _create_multiple_select,
    ProblemKind.DROPDOWN: _create_dropdown,
    ProblemKind.TEXT_INPUT: _create_text_input,
    ProblemKind.NUMERICAL_INPUT: _create_numerical_input,
}


def _check_problem_has_what_its_kind_needs(problem: ResolvedProblem) -> None:
    """Check that the problem has an Open edX problem OLX and holds what its kind needs.

    Raises:
        ProblemNotBuilt: When the kind has no OLX, a select problem has no correct option, or an
            input problem has no answer.
    """
    if problem.kind not in OLX_PROBLEM_KINDS:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem has no problem OLX")
    if problem.kind in _SELECT_KINDS and not any(option.correct for option in problem.options):
        raise ProblemNotBuilt(f"A {problem.kind.value} problem needs at least one correct option")
    if problem.kind in _INPUT_KINDS and not problem.answers:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem needs an answer")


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
    """Return the OLX of a problem, with every part of the storyboard's wording kept as written.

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
    """Return the Studio settings of a problem that its storyboard set: weight, attempts and show-answer rule.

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


def get_drag_and_drop_fields(problem: ResolvedProblem) -> dict[str, Any]:
    """Return the ``data`` field of a drag and drop XBlock: a row of zones and the items that belong in them.

    Args:
        problem: The resolved drag and drop problem.

    Returns:
        The XBlock's zones, items and the empty feedback and image fields it expects.
    """
    zones = [
        {
            "uid": zone.key,
            "title": zone.title,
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
            "displayName": item.text,
            "zones": item.zone_keys,
            "feedback": {"correct": "", "incorrect": ""},
            "imageURL": "",
        }
        for index, item in enumerate(problem.items)
    ]
    return {
        "zones": zones,
        "items": items,
        "feedback": {"start": "", "finish": ""},
        "targetImg": "",
        "targetImgDescription": "",
        "displayLabels": True,
    }
