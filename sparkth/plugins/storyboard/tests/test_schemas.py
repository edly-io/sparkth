from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from sparkth.plugins.storyboard.enums import FlagKind, FlagSeverity
from sparkth.plugins.storyboard.lib.schemas import (
    AssignmentType,
    CitedDate,
    CourseIdentity,
    CourseOutline,
    ElementReference,
    GradeCutoff,
    ProblemOption,
    ProblemSpec,
    StoryboardFlag,
    Unit,
    VideoComponent,
)
from sparkth.plugins.storyboard.tests.helpers import create_outline_data


def _create_reference(element_id: str) -> dict[str, str]:
    return {"element_id": element_id}


def _create_cited(value: Any, element_id: str = "12.4") -> dict[str, Any]:
    return {"value": value, "source": _create_reference(element_id)}


def _create_unit(key: str, **changes: Any) -> dict[str, Any]:
    return {"key": key, "title": _create_reference("12.2"), "components": [], **changes}


def _create_subsection(key: str, units: list[dict[str, Any]], **changes: Any) -> dict[str, Any]:
    return {"key": key, "title": _create_reference("12.2"), "units": units, **changes}


def _create_section(key: str, subsections: list[dict[str, Any]]) -> dict[str, Any]:
    return {"key": key, "title": _create_reference("12.2"), "subsections": subsections}


def _create_outline(**changes: Any) -> CourseOutline:
    data: dict[str, Any] = {
        "writer": "openedx",
        "storyboard_revisions": [{"document_id": 12, "revision": "rev-1"}],
        "settings": {"title": _create_reference("12.1")},
        "sections": [_create_section("s1", [_create_subsection("ss1", [_create_unit("u1")])])],
        **changes,
    }
    return CourseOutline.model_validate(data)


def _create_problem(**changes: Any) -> dict[str, Any]:
    return {"kind": "single_select", "stem": [_create_reference("12.5")], **changes}


def _create_option(correct: bool, element_id: str = "12.6") -> dict[str, Any]:
    option: dict[str, Any] = {"text": _create_reference(element_id), "correct": correct}
    if correct:
        option["correct_source"] = _create_reference(element_id)
    return option


def _create_zone(key: str) -> dict[str, Any]:
    return {"key": key, "title": _create_reference("12.6")}


def _create_assignment_type(name: str = "Homework", **changes: Any) -> dict[str, Any]:
    return {"name": _create_cited(name), "weight": _create_cited(50), **changes}


def _create_grading(**changes: Any) -> dict[str, Any]:
    return {"assignment_types": [_create_assignment_type()], "cutoffs": [], **changes}


def _get_refusal(validate: Callable[[], object]) -> str:
    with pytest.raises(ValidationError) as raised:
        validate()
    return str(raised.value)


def test_a_component_is_read_by_its_type() -> None:
    unit = Unit.model_validate(
        _create_unit("u1", components=[{"type": "video", "key": "v1", "video": _create_reference("12.9")}])
    )

    assert unit.components[0] == VideoComponent(type="video", key="v1", video=ElementReference(element_id="12.9"))


def test_an_outline_refuses_a_node_key_used_twice() -> None:
    sections = [_create_section("s1", [_create_subsection("ss1", [_create_unit("u1"), _create_unit("u1")])])]

    refusal = _get_refusal(lambda: _create_outline(sections=sections))

    assert "node key 'u1' is used twice" in refusal


def test_an_outline_refuses_a_node_key_used_at_two_levels() -> None:
    component = {"type": "video", "key": "s1", "video": _create_reference("12.9")}
    sections = [_create_section("s1", [_create_subsection("ss1", [_create_unit("u1", components=[component])])])]

    refusal = _get_refusal(lambda: _create_outline(sections=sections))

    assert "node key 's1' is used twice" in refusal


def test_a_flag_must_name_a_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No due date", "node_key": "nowhere"}

    refusal = _get_refusal(lambda: _create_outline(flags=[flag]))

    assert "flag names node key 'nowhere', which the outline does not have" in refusal


def test_a_flag_must_name_a_kept_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No title", "kept_node_key": "nowhere"}

    refusal = _get_refusal(lambda: _create_outline(flags=[flag]))

    assert "flag names kept node key 'nowhere', which the outline does not have" in refusal


def test_a_flag_may_name_a_kept_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No title", "kept_node_key": "u1"}

    outline = _create_outline(flags=[flag])

    assert (outline.flags[0].kept_node_key, outline.flags[0].node_key) == ("u1", None)


def test_a_flag_refuses_both_a_node_key_and_a_kept_node_key() -> None:
    flag = {"kind": "missing", "message": "No", "node_key": "u1", "kept_node_key": "s1"}

    refusal = _get_refusal(lambda: _create_outline(flags=[flag]))

    assert "set node_key or kept_node_key, not both" in refusal


def test_a_flag_may_name_a_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No due date", "node_key": "u1"}

    assert _create_outline(flags=[flag]).flags[0].node_key == "u1"


def test_a_flag_without_a_severity_is_reviewed_later() -> None:
    flag = StoryboardFlag.model_validate({"kind": "ambiguous", "message": "Unclear unit."})

    assert flag.severity == FlagSeverity.REVIEW_LATER


def test_a_flag_can_be_critical() -> None:
    flag = StoryboardFlag(kind=FlagKind.AMBIGUOUS, message="Two orders.", severity=FlagSeverity.CRITICAL)

    assert flag.severity == FlagSeverity.CRITICAL


@pytest.mark.parametrize("kind", ["conflict", "destructive"])
def test_a_conflict_or_destructive_flag_without_a_severity_is_critical(kind: str) -> None:
    assert StoryboardFlag.model_validate({"kind": kind, "message": "m"}).severity == FlagSeverity.CRITICAL


@pytest.mark.parametrize("kind", ["conflict", "destructive"])
def test_a_conflict_or_destructive_flag_reviewed_later_is_refused(kind: str) -> None:
    refusal = _get_refusal(
        lambda: StoryboardFlag.model_validate({"kind": kind, "message": "m", "severity": "review_later"})
    )

    assert "a conflict or destructive flag is always critical" in refusal


def test_an_outline_saved_before_severities_existed_still_loads() -> None:
    flag = {"kind": "missing", "message": "No title.", "kept_node_key": "u1"}

    assert _create_outline(flags=[flag]).flags[0].severity == FlagSeverity.REVIEW_LATER


def test_a_node_must_cite_an_instruction_the_outline_lists() -> None:
    sections = [_create_section("s1", [_create_subsection("ss1", [_create_unit("u1", instruction_id="12.8")])])]

    refusal = _get_refusal(lambda: _create_outline(sections=sections))

    assert "node 'u1' cites instruction '12.8', which the outline does not list" in refusal


def test_a_node_may_cite_an_instruction_the_outline_lists() -> None:
    sections = [_create_section("s1", [_create_subsection("ss1", [_create_unit("u1", instruction_id="12.8")])])]
    instructions = [{"element_id": "12.8", "instructs": "Reuse the first unit"}]

    outline = _create_outline(sections=sections, instructions=instructions)

    assert outline.sections[0].subsections[0].units[0].instruction_id == "12.8"


def test_a_subsection_must_be_graded_as_an_assignment_type_the_grading_defines() -> None:
    graded = _create_subsection("ss1", [_create_unit("u1")], graded_as=_create_cited("Quiz"))

    refusal = _get_refusal(
        lambda: _create_outline(sections=[_create_section("s1", [graded])], grading=_create_grading())
    )

    assert "subsection 'ss1' is graded as 'Quiz', which the grading policy does not define" in refusal


def test_a_graded_subsection_needs_a_grading_policy() -> None:
    graded = _create_subsection("ss1", [_create_unit("u1")], graded_as=_create_cited("Homework"))

    refusal = _get_refusal(lambda: _create_outline(sections=[_create_section("s1", [graded])]))

    assert "subsection 'ss1' is graded as 'Homework', which the grading policy does not define" in refusal


def test_a_subsection_may_be_graded_as_a_defined_assignment_type() -> None:
    graded = _create_subsection("ss1", [_create_unit("u1")], graded_as=_create_cited("Homework"))

    outline = _create_outline(sections=[_create_section("s1", [graded])], grading=_create_grading())

    assert outline.sections[0].subsections[0].graded_as is not None


def test_a_unit_needs_a_title_or_a_placeholder_title() -> None:
    refusal = _get_refusal(lambda: Unit.model_validate({"key": "u1", "components": []}))

    assert "give a title from the storyboard or a placeholder title" in refusal


def test_a_unit_cannot_have_both_a_title_and_a_placeholder_title() -> None:
    unit = _create_unit("u1", placeholder_title="Unit 1")

    refusal = _get_refusal(lambda: Unit.model_validate(unit))

    assert "give a title from the storyboard or a placeholder title, not both" in refusal


def test_a_unit_refuses_an_empty_placeholder_title() -> None:
    unit = {"key": "u1", "placeholder_title": "", "components": []}

    refusal = _get_refusal(lambda: Unit.model_validate(unit))

    assert "placeholder_title" in refusal


def test_a_node_refuses_an_empty_key() -> None:
    refusal = _get_refusal(lambda: Unit.model_validate(_create_unit("")))

    assert "key" in refusal


def test_a_reference_refuses_an_empty_excerpt() -> None:
    refusal = _get_refusal(lambda: ElementReference.model_validate({"element_id": "12.4", "excerpt": ""}))

    assert "excerpt" in refusal


def test_a_flag_refuses_an_empty_message() -> None:
    flag = {"kind": "missing", "message": ""}

    refusal = _get_refusal(lambda: _create_outline(flags=[flag]))

    assert "message" in refusal


def test_an_instruction_refuses_empty_instructs() -> None:
    instruction = {"element_id": "12.8", "instructs": ""}

    refusal = _get_refusal(lambda: _create_outline(instructions=[instruction]))

    assert "instructs" in refusal


def test_a_component_may_have_no_title() -> None:
    unit = Unit.model_validate(
        _create_unit("u1", components=[{"type": "video", "key": "v1", "video": _create_reference("12.9")}])
    )

    assert unit.components[0].title is None


def test_options_belong_only_to_select_and_dropdown_problems() -> None:
    problem = _create_problem(kind="text_input", options=[_create_option(True)])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "options belong only to single_select, multiple_select and dropdown problems" in refusal


def test_a_select_problem_keeps_its_options() -> None:
    problem = ProblemSpec.model_validate(_create_problem(options=[_create_option(True)]))

    assert problem.options[0].correct


def test_answers_belong_only_to_input_problems() -> None:
    problem = _create_problem(answers=[{"text": _create_reference("12.6")}])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "answers belong only to text_input and numerical_input problems" in refusal


def test_a_tolerance_belongs_only_to_numerical_input_problems() -> None:
    problem = _create_problem(kind="text_input", tolerance=_create_cited("5"))

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "a tolerance belongs only to numerical_input problems" in refusal


def test_zones_belong_only_to_drag_and_drop_problems() -> None:
    problem = _create_problem(zones=[_create_zone("z1")])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "zones and items belong only to drag_and_drop problems" in refusal


def test_items_belong_only_to_drag_and_drop_problems() -> None:
    problem = _create_problem(items=[{"text": _create_reference("12.7"), "zone_keys": ["z1"]}])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "zones and items belong only to drag_and_drop problems" in refusal


def test_a_drag_and_drop_item_must_name_a_zone_of_the_problem() -> None:
    item = {"text": _create_reference("12.7"), "zone_keys": ["z2"]}
    problem = _create_problem(kind="drag_and_drop", zones=[_create_zone("z1")], items=[item])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "item names zone key 'z2', which the problem does not have" in refusal


def test_a_drag_and_drop_item_must_name_a_zone() -> None:
    item = {"text": _create_reference("12.7"), "zone_keys": []}
    problem = _create_problem(kind="drag_and_drop", zones=[_create_zone("z1")], items=[item])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "zone_keys" in refusal


def test_a_problem_refuses_a_zone_key_used_twice() -> None:
    problem = _create_problem(kind="drag_and_drop", zones=[_create_zone("z1"), _create_zone("z1")])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "zone key 'z1' is used twice" in refusal


@pytest.mark.parametrize("kind", ["single_select", "dropdown"])
def test_a_single_answer_problem_refuses_two_correct_options(kind: str) -> None:
    problem = _create_problem(kind=kind, options=[_create_option(True, "12.6"), _create_option(True, "12.7")])

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "a single_select or dropdown problem has one correct option" in refusal


def test_a_multiple_select_problem_keeps_two_correct_options() -> None:
    options = [_create_option(True, "12.6"), _create_option(True, "12.7")]

    problem = ProblemSpec.model_validate(_create_problem(kind="multiple_select", options=options))

    assert len(problem.options) == 2


def test_a_problem_refuses_an_empty_stem() -> None:
    refusal = _get_refusal(lambda: ProblemSpec.model_validate(_create_problem(stem=[])))

    assert "stem" in refusal


def test_a_correct_option_must_cite_where_it_is_marked_correct() -> None:
    option = {"text": _create_reference("12.6"), "correct": True}

    refusal = _get_refusal(lambda: ProblemOption.model_validate(option))

    assert "cite the element that marks this option correct" in refusal


def test_an_incorrect_option_needs_no_citation() -> None:
    assert not ProblemOption.model_validate(_create_option(False)).correct


@pytest.mark.parametrize("attempts", [0, 2.5])
def test_attempts_are_a_whole_number_of_at_least_one(attempts: float) -> None:
    problem = _create_problem(attempts=_create_cited(attempts))

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "attempts must be a whole number of at least 1" in refusal


def test_a_problem_weight_cannot_be_negative() -> None:
    problem = _create_problem(weight=_create_cited(-3))

    refusal = _get_refusal(lambda: ProblemSpec.model_validate(problem))

    assert "weight must be at least 0" in refusal


@pytest.mark.parametrize("weight", [-1, 101])
def test_an_assignment_type_weight_is_a_percentage(weight: float) -> None:
    assignment_type = _create_assignment_type(weight=_create_cited(weight))

    refusal = _get_refusal(lambda: AssignmentType.model_validate(assignment_type))

    assert "weight must be between 0 and 100" in refusal


@pytest.mark.parametrize("drop_count", [-1, 1.5])
def test_an_assignment_type_drops_a_whole_number_of_scores(drop_count: float) -> None:
    assignment_type = _create_assignment_type(drop_count=_create_cited(drop_count))

    refusal = _get_refusal(lambda: AssignmentType.model_validate(assignment_type))

    assert "drop_count must be a whole number of at least 0" in refusal


@pytest.mark.parametrize("minimum", [-1, 250])
def test_a_grade_cutoff_minimum_is_a_percentage(minimum: float) -> None:
    cutoff = {"label": _create_cited("Pass"), "minimum": _create_cited(minimum)}

    refusal = _get_refusal(lambda: GradeCutoff.model_validate(cutoff))

    assert "minimum must be between 0 and 100" in refusal


def test_an_outline_refuses_a_field_it_does_not_define() -> None:
    refusal = _get_refusal(lambda: _create_outline(colour="blue"))

    assert "colour" in refusal


def test_a_course_identity_refuses_a_space_in_its_org() -> None:
    with pytest.raises(ValidationError) as raised:
        CourseIdentity.model_validate({"org": "My Org", "number": "101", "run": "2027"})

    assert raised.value.errors()[0]["loc"] == ("org",)


def test_a_date_without_a_time_zone_is_kept_naive() -> None:
    cited = CitedDate.model_validate(_create_cited("2027-01-10T09:00"))

    assert isinstance(cited.value, datetime) and cited.value.tzinfo is None


def test_a_date_without_a_time_is_kept_as_a_date() -> None:
    cited = CitedDate.model_validate(_create_cited("2026-07-06"))

    assert cited.value == date(2026, 7, 6)
    assert not isinstance(cited.value, datetime)


def test_a_date_with_a_time_is_kept_as_a_date_and_time() -> None:
    cited = CitedDate.model_validate(_create_cited("2026-07-06T00:00:00"))

    assert cited.value == datetime(2026, 7, 6, 0, 0)


def test_a_date_without_a_time_is_still_a_date_after_the_outline_is_stored() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-06"
    outline = CourseOutline.model_validate(data)

    stored = CourseOutline.model_validate(outline.model_dump(mode="json"))

    assert stored.sections[0].start is not None
    assert stored.sections[0].start.value == date(2026, 7, 6)
    assert not isinstance(stored.sections[0].start.value, datetime)


def test_the_agent_may_give_a_date_without_a_time() -> None:
    schema = CitedDate.model_json_schema()["properties"]["value"]

    assert {"type": "string", "format": "date"} in schema["anyOf"]
    assert {"type": "string", "format": "date-time"} in schema["anyOf"]  # positive control


def test_an_outline_stored_without_an_author_time_zone_loads_without_one() -> None:
    data = create_outline_data()
    assert "author_time_zone" not in data

    assert CourseOutline.model_validate(data).author_time_zone is None


def test_the_agent_is_not_shown_the_author_time_zone_field() -> None:
    assert "author_time_zone" not in CourseOutline.model_json_schema()["properties"]
    assert "writer" in CourseOutline.model_json_schema()["properties"]  # positive control


def test_a_date_given_as_a_number_is_refused() -> None:
    refusal = _get_refusal(lambda: CitedDate.model_validate(_create_cited(1700000000)))

    assert "give the date as ISO 8601 text" in refusal


@pytest.mark.parametrize("number", [float("inf"), float("nan")])
def test_a_cited_number_refuses_infinity_and_nan(number: float) -> None:
    problem = _create_problem(attempts=_create_cited(number))

    with pytest.raises(ValidationError):
        ProblemSpec.model_validate(problem)
