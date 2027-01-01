"""Open edX problem OLX and drag and drop fields built from a resolved problem."""

import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable

import pytest

from sparkth.plugins.openedx.exceptions import ProblemNotBuilt
from sparkth.plugins.openedx.studio import problems
from sparkth.plugins.openedx.studio.problems import (
    OLX_PROBLEM_KINDS,
    SHOW_ANSWER_VALUES,
    DragAndDropFields,
    get_drag_and_drop_fields,
    get_problem_metadata,
    get_problem_olx,
    get_ungradable_reason_or_none,
)
from sparkth.plugins.openedx.tests.helpers import create_problem
from sparkth.plugins.storyboard.lib import ProblemKind, ShowAnswerRule
from sparkth.plugins.storyboard.lib.schemas import (
    ResolvedItem,
    ResolvedOption,
    ResolvedProblem,
    ResolvedZone,
    SourcedNumber,
)


def create_root(problem: ResolvedProblem) -> ET.Element:
    """Create the parsed OLX tree of ``problem``."""
    return ET.fromstring(get_problem_olx(problem))


def test_a_single_select_problem_holds_its_exact_options_answer_and_feedback() -> None:
    root = create_root(
        create_problem(
            ProblemKind.SINGLE_SELECT,
            options=[("Glucose", True, "Right: plants make glucose."), ("Salt", False, None)],
        )
    )

    choices = root.findall("./multiplechoiceresponse/choicegroup/choice")
    assert root.tag == "problem"
    assert root.find("./multiplechoiceresponse/choicegroup").get("type") == "MultipleChoice"  # type: ignore[union-attr]
    assert [(c.get("correct"), c.text) for c in choices] == [("true", "Glucose"), ("false", "Salt")]
    hint = choices[0].find("choicehint")
    assert hint is not None
    assert hint.text == "Right: plants make glucose."
    assert hint.get("selected") is None
    assert choices[1].find("choicehint") is None


def test_a_multiple_select_problem_marks_every_correct_option() -> None:
    root = create_root(
        create_problem(
            ProblemKind.MULTIPLE_SELECT,
            options=[("Oak", True, "Yes, a tree."), ("Rose", False, None), ("Pine", True, None)],
        )
    )

    choices = root.findall("./choiceresponse/checkboxgroup/choice")
    assert [(c.get("correct"), c.text) for c in choices] == [("true", "Oak"), ("false", "Rose"), ("true", "Pine")]
    hint = choices[0].find("choicehint")
    assert hint is not None
    assert (hint.get("selected"), hint.text) == ("true", "Yes, a tree.")


def test_a_dropdown_problem_uses_plain_option_text() -> None:
    problem = ResolvedProblem(
        kind=ProblemKind.DROPDOWN,
        stem_html="<p>Pick one</p>",
        options=[
            ResolvedOption(text="Plain A", html="<b>Rich A</b>", correct=True, feedback_html="Good"),
            ResolvedOption(text="Plain B", html="<b>Rich B</b>", correct=False),
        ],
    )

    options = create_root(problem).findall("./optionresponse/optioninput/option")

    assert [(o.get("correct"), o.text) for o in options] == [("True", "Plain A"), ("False", "Plain B")]
    assert [len(o) for o in options] == [1, 0]
    hint = options[0].find("optionhint")
    assert hint is not None
    assert hint.text == "Good"


def test_a_text_input_problem_accepts_each_answer() -> None:
    root = create_root(create_problem(ProblemKind.TEXT_INPUT, answers=["Paris", "paris, france"]))

    response = root.find("./stringresponse")
    assert response is not None
    assert (response.get("answer"), response.get("type")) == ("Paris", "ci")
    assert [a.get("answer") for a in response.findall("additional_answer")] == ["paris, france"]
    assert response.find("textline").get("size") == "20"  # type: ignore[union-attr]
    assert [child.tag for child in response][-2:] == ["additional_answer", "textline"]


def test_a_numerical_problem_keeps_its_tolerance() -> None:
    root = create_root(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["3.14"], tolerance="0.5%"))

    response = root.find("./numericalresponse")
    assert response is not None
    assert response.get("answer") == "3.14"
    param = response.find("responseparam")
    assert param is not None
    assert (param.get("type"), param.get("default")) == ("tolerance", "0.5%")
    assert response.find("formulaequationinput") is not None


def test_a_numerical_problem_without_tolerance_has_no_tolerance_parameter() -> None:
    root = create_root(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["3.14"]))

    assert root.find("./numericalresponse/responseparam") is None
    assert root.find("./numericalresponse/formulaequationinput") is not None


def test_a_one_paragraph_stem_becomes_the_label() -> None:
    problem = create_problem(
        ProblemKind.SINGLE_SELECT,
        options=[("A", True, None)],
        stem_html="<p>What is <em>this</em> thing?</p>",
    )

    label = create_root(problem).find("./multiplechoiceresponse/label")

    assert label is not None
    assert label.text == "What is "
    em = label.find("em")
    assert em is not None
    assert (em.text, em.tail) == ("this", " thing?")
    assert label.find("p") is None


def test_a_longer_stem_is_kept_as_elements_without_a_label() -> None:
    problem = create_problem(
        ProblemKind.SINGLE_SELECT,
        options=[("A", True, None)],
        stem_html="<p>First.</p><p>Second.</p>",
    )

    response = create_root(problem).find("./multiplechoiceresponse")

    assert response is not None
    assert [child.tag for child in response] == ["p", "p", "choicegroup"]
    assert [p.text for p in response.findall("p")] == ["First.", "Second."]


def test_a_stem_with_text_outside_a_paragraph_is_kept_without_a_label() -> None:
    problem = create_problem(ProblemKind.TEXT_INPUT, answers=["x"], stem_html="Say <b>x</b> now")

    response = create_root(problem).find("./stringresponse")

    assert response is not None
    assert response.find("label") is None
    assert response.text == "Say "
    bold = response.find("b")
    assert bold is not None
    assert (bold.text, bold.tail) == ("x", " now")


def test_a_stem_whose_only_element_is_not_a_paragraph_has_no_label() -> None:
    problem = create_problem(ProblemKind.TEXT_INPUT, answers=["x"], stem_html="<div>Boxed</div>")

    response = create_root(problem).find("./stringresponse")

    assert response is not None
    assert response.find("label") is None
    assert response.find("div").text == "Boxed"  # type: ignore[union-attr]


def test_text_after_a_single_paragraph_stem_is_kept_without_a_label() -> None:
    problem = create_problem(ProblemKind.TEXT_INPUT, answers=["x"], stem_html="<p>First.</p> Trailing words")

    response = create_root(problem).find("./stringresponse")

    assert response is not None
    assert response.find("label") is None
    assert response.find("p").tail == " Trailing words"  # type: ignore[union-attr]


def test_hints_and_explanation_are_kept() -> None:
    problem = create_problem(
        ProblemKind.TEXT_INPUT,
        answers=["x"],
        hints_html=["First hint", "Second <i>hint</i>"],
        explanation_html="<p>Because.</p>",
    )

    root = create_root(problem)

    detail = root.find("./stringresponse/solution/div")
    assert detail is not None
    assert detail.get("class") == "detailed-solution"
    assert detail.find("p").text == "Because."  # type: ignore[union-attr]
    hints = root.findall("./demandhint/hint")
    assert [h.text for h in hints] == ["First hint", "Second "]
    assert hints[1].find("i").text == "hint"  # type: ignore[union-attr]
    assert [child.tag for child in root] == ["stringresponse", "demandhint"]


def test_a_problem_without_hints_or_explanation_has_neither() -> None:
    root = create_root(create_problem(ProblemKind.TEXT_INPUT, answers=["x"]))

    assert root.find("demandhint") is None
    assert root.find("./stringresponse/solution") is None


def test_text_with_markup_characters_is_kept_exactly() -> None:
    wording = "x < 5 & y > 2 — café \"quoted\" 'single'"
    problem = ResolvedProblem(
        kind=ProblemKind.SINGLE_SELECT,
        stem_html="<p>Is x &lt; 5 &amp; y &gt; 2 — café?</p>",
        options=[ResolvedOption(text=wording, html="x &lt; 5 &amp; y &gt; 2 — café \"quoted\" 'single'", correct=True)],
        hints_html=["h &lt; 1 — é"],
        explanation_html="<p>e &amp; f — ü</p>",
    )

    root = create_root(problem)

    assert root.find("./multiplechoiceresponse/choicegroup/choice").text == wording  # type: ignore[union-attr]
    assert root.find("./multiplechoiceresponse/label").text == "Is x < 5 & y > 2 — café?"  # type: ignore[union-attr]
    assert root.find("./demandhint/hint").text == "h < 1 — é"  # type: ignore[union-attr]
    assert root.find(".//div[@class='detailed-solution']/p").text == "e & f — ü"  # type: ignore[union-attr]


def test_markup_characters_in_a_dropdown_text_and_an_answer_are_kept_exactly() -> None:
    text = 'a < b & "c" — ñ'
    dropdown = ResolvedProblem(
        kind=ProblemKind.DROPDOWN,
        stem_html="<p>q</p>",
        options=[ResolvedOption(text=text, html="x", correct=True)],
    )
    typed = create_problem(ProblemKind.TEXT_INPUT, answers=[text, text + "2"])

    assert create_root(dropdown).find(".//option").text == text  # type: ignore[union-attr]
    response = create_root(typed).find("stringresponse")
    assert response is not None
    assert response.get("answer") == text
    assert response.find("additional_answer").get("answer") == text + "2"  # type: ignore[union-attr]


def test_a_fragment_that_is_not_well_formed_is_not_built() -> None:
    problem = create_problem(ProblemKind.SINGLE_SELECT, options=[("A", True, None)], stem_html="<p>Open")

    with pytest.raises(ProblemNotBuilt):
        get_problem_olx(problem)


def test_a_single_select_problem_with_no_correct_option_marks_every_choice_incorrect() -> None:
    root = create_root(create_problem(ProblemKind.SINGLE_SELECT, options=[("A", False, None), ("B", False, None)]))

    choices = root.findall("./multiplechoiceresponse/choicegroup/choice")
    assert [(c.get("correct"), c.text) for c in choices] == [("false", "A"), ("false", "B")]


def test_a_multiple_select_problem_with_no_correct_option_is_built() -> None:
    root = create_root(create_problem(ProblemKind.MULTIPLE_SELECT, options=[("A", False, None), ("B", False, None)]))

    choices = root.findall("./choiceresponse/checkboxgroup/choice")
    assert [(c.get("correct"), c.text) for c in choices] == [("false", "A"), ("false", "B")]


def test_a_dropdown_problem_with_no_correct_option_is_built() -> None:
    root = create_root(create_problem(ProblemKind.DROPDOWN, options=[("A", False, None), ("B", False, None)]))

    options = root.findall("./optionresponse/optioninput/option")
    assert [(o.get("correct"), o.text) for o in options] == [("False", "A"), ("False", "B")]


@pytest.mark.parametrize("kind", [ProblemKind.SINGLE_SELECT, ProblemKind.MULTIPLE_SELECT, ProblemKind.DROPDOWN])
def test_a_select_problem_with_a_correct_option_is_built(kind: ProblemKind) -> None:
    """Positive control of the test above: marking one option correct is the only difference."""
    assert get_problem_olx(create_problem(kind, options=[("A", False, None), ("B", True, None)]))


@pytest.mark.parametrize("kind", [ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT])
def test_an_input_problem_without_an_answer_is_not_built(kind: ProblemKind) -> None:
    with pytest.raises(ProblemNotBuilt):
        get_problem_olx(create_problem(kind))


@pytest.mark.parametrize("kind", [ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT])
def test_an_input_problem_with_an_answer_is_built(kind: ProblemKind) -> None:
    """Positive control of the test above: giving one answer is the only difference."""
    assert get_problem_olx(create_problem(kind, answers=["1"]))


def test_a_drag_and_drop_problem_has_no_olx() -> None:
    problem = create_problem(ProblemKind.DRAG_AND_DROP)

    assert ProblemKind.DRAG_AND_DROP not in OLX_PROBLEM_KINDS
    with pytest.raises(ProblemNotBuilt):
        get_problem_olx(problem)


def test_an_open_response_problem_has_no_olx() -> None:
    """FC5: the guard refuses a kind with no OLX, so the writer never reaches a missing builder."""
    problem = create_problem(ProblemKind.OPEN_RESPONSE)

    assert ProblemKind.OPEN_RESPONSE not in OLX_PROBLEM_KINDS
    with pytest.raises(ProblemNotBuilt) as raised:
        get_problem_olx(problem)
    assert "has no problem OLX" in str(raised.value)


def test_only_the_select_dropdown_and_input_kinds_build_olx() -> None:
    assert OLX_PROBLEM_KINDS == {
        ProblemKind.SINGLE_SELECT,
        ProblemKind.MULTIPLE_SELECT,
        ProblemKind.DROPDOWN,
        ProblemKind.TEXT_INPUT,
        ProblemKind.NUMERICAL_INPUT,
    }


@pytest.mark.parametrize(
    "create_response",
    [
        lambda: ET.Element("somethingelse"),
        lambda: ET.Element("problem"),
        lambda: _create_two_responses(),
    ],
    ids=["wrong root", "no response", "two responses"],
)
def test_a_tree_without_exactly_one_response_of_the_kinds_tag_is_not_built(
    monkeypatch: pytest.MonkeyPatch, create_response: Callable[[], ET.Element]
) -> None:
    monkeypatch.setitem(problems._ROOT_BUILDERS, ProblemKind.TEXT_INPUT, lambda _problem: create_response())

    with pytest.raises(ProblemNotBuilt):
        get_problem_olx(create_problem(ProblemKind.TEXT_INPUT, answers=["x"]))


def _create_two_responses() -> ET.Element:
    root = ET.Element("problem")
    ET.SubElement(root, "stringresponse")
    ET.SubElement(root, "stringresponse")
    return root


def test_problem_metadata_holds_only_the_values_the_storyboard_set() -> None:
    problem = create_problem(
        ProblemKind.TEXT_INPUT,
        answers=["x"],
        weight=SourcedNumber(value=2, source_text="2 points"),
        attempts=SourcedNumber(value=3, source_text="3 tries"),
        show_answer=ShowAnswerRule.AFTER_DUE,
    )

    metadata = get_problem_metadata(problem)

    assert metadata == {"weight": 2.0, "max_attempts": 3, "showanswer": "past_due"}
    assert isinstance(metadata["max_attempts"], int)


def test_problem_metadata_is_empty_when_the_storyboard_set_nothing() -> None:
    assert get_problem_metadata(create_problem(ProblemKind.TEXT_INPUT, answers=["x"])) == {}


def test_each_value_of_the_metadata_is_left_out_when_unset() -> None:
    only_weight = create_problem(ProblemKind.TEXT_INPUT, weight=SourcedNumber(value=1.5, source_text="w"))
    only_rule = create_problem(ProblemKind.TEXT_INPUT, show_answer=ShowAnswerRule.NEVER)

    assert get_problem_metadata(only_weight) == {"weight": 1.5}
    assert get_problem_metadata(only_rule) == {"showanswer": "never"}


def test_every_show_answer_rule_maps_to_studios_value() -> None:
    assert SHOW_ANSWER_VALUES == {
        ShowAnswerRule.ALWAYS: "always",
        ShowAnswerRule.AFTER_ATTEMPT: "attempted_no_past_due",
        ShowAnswerRule.AFTER_DUE: "past_due",
        ShowAnswerRule.AFTER_ALL_ATTEMPTS: "after_all_attempts",
        ShowAnswerRule.NEVER: "never",
    }


def create_drag_and_drop_problem(**fields: object) -> ResolvedProblem:
    """Create a resolved drag and drop problem with two zones and three items, with ``fields`` set on it."""
    problem = create_problem(
        ProblemKind.DRAG_AND_DROP,
        zones=[ResolvedZone(key="z1", title="Mammals"), ResolvedZone(key="z2", title="Birds")],
        items=[
            ResolvedItem(text="Dog", zone_keys=["z1"]),
            ResolvedItem(text="Owl", zone_keys=["z2"]),
            ResolvedItem(text="Bat", zone_keys=["z1", "z2"]),
        ],
    )
    return problem.model_copy(update=fields)


def test_drag_and_drop_fields_place_each_item_in_its_zones() -> None:
    fields = get_drag_and_drop_fields(create_drag_and_drop_problem())

    assert fields.data["zones"] == [
        {"uid": "z1", "title": "Mammals", "description": "", "x": 10, "y": 10, "width": 200, "height": 100},
        {"uid": "z2", "title": "Birds", "description": "", "x": 220, "y": 10, "width": 200, "height": 100},
    ]
    assert fields.data["items"] == [
        {
            "id": i,
            "displayName": name,
            "zones": zones,
            "feedback": {"correct": "", "incorrect": ""},
            "imageURL": "",
        }
        for i, (name, zones) in enumerate([("Dog", ["z1"]), ("Owl", ["z2"]), ("Bat", ["z1", "z2"])])
    ]
    assert fields.data["feedback"] == {"start": "", "finish": ""}
    assert fields.data["displayLabels"] is True
    assert "explanation" not in fields.data


def test_drag_and_drop_fields_keep_the_question_and_the_explanation() -> None:
    problem = create_drag_and_drop_problem(
        stem_html="<p>Sort <b>these</b> animals</p>", explanation_html="<p>Because &amp; so.</p>"
    )

    fields = get_drag_and_drop_fields(problem)

    assert fields.question_text == "<p>Sort <b>these</b> animals</p>"
    assert fields.data["explanation"] == "<p>Because &amp; so.</p>"


def test_drag_and_drop_fields_use_assessment_mode_only_when_attempts_are_set() -> None:
    with_attempts = create_drag_and_drop_problem(attempts=SourcedNumber(value=2, source_text="2 tries"))

    assert get_drag_and_drop_fields(with_attempts).mode == "assessment"
    assert get_drag_and_drop_fields(create_drag_and_drop_problem()).mode == "standard"


def test_drag_and_drop_fields_replace_the_default_image_with_a_blank_one_that_fits_the_zones() -> None:
    target = get_drag_and_drop_fields(create_drag_and_drop_problem()).data["targetImg"]

    prefix = "data:image/svg+xml;charset=utf-8,"
    assert target.startswith(prefix)
    svg = ET.fromstring(urllib.parse.unquote(target.removeprefix(prefix)))
    assert svg.tag == "{http://www.w3.org/2000/svg}svg"
    assert (svg.get("width"), svg.get("height")) == (str(2 * 10 + 2 * 210), str(2 * 10 + 100))
    assert len(svg) == 0


def test_drag_and_drop_hints_are_not_built() -> None:
    """The XBlock has no place for hints, so they are refused rather than dropped."""
    with pytest.raises(ProblemNotBuilt):
        get_drag_and_drop_fields(create_drag_and_drop_problem(hints_html=["Try again"]))


def test_drag_and_drop_fields_of_another_kind_are_not_built() -> None:
    with pytest.raises(ProblemNotBuilt):
        get_drag_and_drop_fields(create_problem(ProblemKind.TEXT_INPUT, answers=["x"]))


def test_drag_and_drop_text_is_escaped_for_the_xblock_that_renders_it_as_html() -> None:
    problem = create_problem(
        ProblemKind.DRAG_AND_DROP,
        zones=[ResolvedZone(key="z1", title="a <b>c</b> & d")],
        items=[
            ResolvedItem(text="Dog <&>", zone_keys=["z1"]),
            ResolvedItem(text="x <y and z> 'q' \"r\"", zone_keys=["z1"]),
        ],
    )

    data = get_drag_and_drop_fields(problem).data

    assert data["zones"][0]["title"] == "a &lt;b&gt;c&lt;/b&gt; &amp; d"
    assert [item["displayName"] for item in data["items"]] == ["Dog &lt;&amp;&gt;", "x &lt;y and z&gt; 'q' \"r\""]


def test_a_drag_and_drop_result_holds_every_field_of_the_xblock() -> None:
    fields = get_drag_and_drop_fields(create_drag_and_drop_problem())

    assert isinstance(fields, DragAndDropFields)
    assert set(vars(fields)) == {"question_text", "mode", "data"}


def test_a_numerical_problem_accepts_each_answer() -> None:
    root = create_root(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["0.5", "5e-1"], tolerance="1%"))

    response = root.find("./numericalresponse")
    assert response is not None
    assert response.get("answer") == "0.5"
    assert [a.get("answer") for a in response.findall("additional_answer")] == ["5e-1"]
    assert [child.tag for child in response] == ["label", "additional_answer", "responseparam", "formulaequationinput"]


@pytest.mark.parametrize("answer", ["3.14 m", "about 5", "", "1,5", "[1, x]", "(a, 2)", "[1 2]"])
def test_a_numerical_answer_that_capa_cannot_parse_is_not_built(answer: str) -> None:
    with pytest.raises(ProblemNotBuilt, match="answer"):
        get_problem_olx(create_problem(ProblemKind.NUMERICAL_INPUT, answers=[answer]))


def test_a_numerical_answer_that_is_not_the_first_is_checked_too() -> None:
    with pytest.raises(ProblemNotBuilt, match="answer"):
        get_problem_olx(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["1", "about 5"]))


@pytest.mark.parametrize("answer", ["3.14", "-2", "1e3", "2+3j", " 7 ", "[1, 2]", "(0.5, 1.5)", "[ -1 ,2.5 ]"])
def test_a_numerical_answer_that_capa_can_parse_is_built(answer: str) -> None:
    """Positive control of the tests above: a number or a range of numbers is the only difference."""
    assert get_problem_olx(create_problem(ProblemKind.NUMERICAL_INPUT, answers=[answer]))


@pytest.mark.parametrize("tolerance", ["±0.5", "abc", "", "1.", "5 %%", "--1", "1e3"])
def test_a_numerical_tolerance_that_capa_cannot_compare_with_is_not_built(tolerance: str) -> None:
    with pytest.raises(ProblemNotBuilt, match="tolerance"):
        get_problem_olx(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["1"], tolerance=tolerance))


@pytest.mark.parametrize("tolerance", ["0.5", "5%", " 5 % ", "-1", "10", "0.25 %"])
def test_a_numerical_tolerance_of_a_number_or_a_percentage_is_built(tolerance: str) -> None:
    """Positive control of the test above."""
    assert get_problem_olx(create_problem(ProblemKind.NUMERICAL_INPUT, answers=["1"], tolerance=tolerance))


@pytest.mark.parametrize("text", ["Students' notes", "'90s", "5 ft 3'"])
def test_a_dropdown_option_with_an_apostrophe_capa_cannot_parse_is_not_built(text: str) -> None:
    problem = create_problem(ProblemKind.DROPDOWN, options=[("Fine", False, None), (text, True, None)])

    with pytest.raises(ProblemNotBuilt, match="option"):
        get_problem_olx(problem)


def test_a_dropdown_option_with_an_apostrophe_between_letters_is_built() -> None:
    """Positive control of the test above: capa keeps an apostrophe between two letters."""
    root = create_root(create_problem(ProblemKind.DROPDOWN, options=[("don't", True, None), ("it's", False, None)]))

    assert [o.text for o in root.findall(".//option")] == ["don't", "it's"]


@pytest.mark.parametrize("kind", [ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT])
def test_an_input_problem_without_an_answer_cannot_be_graded(kind: ProblemKind) -> None:
    assert get_ungradable_reason_or_none(create_problem(kind)) == "it has no answer"


@pytest.mark.parametrize("answer", ["3.14 m", "about 5", "", "[1, x]"])
def test_a_numerical_answer_that_is_not_a_number_cannot_be_graded(answer: str) -> None:
    reason = get_ungradable_reason_or_none(create_problem(ProblemKind.NUMERICAL_INPUT, answers=[answer]))

    assert reason == f"its answer {answer!r} is not a number or a range of numbers"


def test_a_numerical_tolerance_that_is_not_a_number_cannot_be_graded() -> None:
    problem = create_problem(ProblemKind.NUMERICAL_INPUT, answers=["1"], tolerance="abc")

    assert "tolerance" in str(get_ungradable_reason_or_none(problem))


@pytest.mark.parametrize(
    "problem",
    [
        create_problem(ProblemKind.TEXT_INPUT, answers=["x"]),
        create_problem(ProblemKind.NUMERICAL_INPUT, answers=["1", "[1, 2]"], tolerance="5%"),
        create_problem(ProblemKind.SINGLE_SELECT, options=[("A", False, None)]),
        create_problem(ProblemKind.DRAG_AND_DROP),
    ],
)
def test_a_problem_with_an_answer_can_be_graded(problem: ResolvedProblem) -> None:
    """Positive control of the tests above: a problem capa can grade, or that has no answer to grade."""
    assert get_ungradable_reason_or_none(problem) is None
