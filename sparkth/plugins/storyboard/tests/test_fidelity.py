import dataclasses
import re
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from sparkth.plugins.storyboard.changes import get_section_changes
from sparkth.plugins.storyboard.enums import ElementKind, FlagKind, FlagSeverity, ProblemKind
from sparkth.plugins.storyboard.fidelity import _create_context, get_fidelity_report, get_referenced_element_ids
from sparkth.plugins.storyboard.lib.hooks import CourseWriter
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    ElementReference,
    ProblemComponent,
    ProblemOption,
    ResolvedProblem,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import FidelityReport, Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.tests.helpers import (
    YELLOW,
    create_cited_data,
    create_element,
    create_merged_table,
    create_open_response_elements,
    create_open_response_outline_data,
    create_open_response_step_data,
    create_outline,
    create_outline_data,
    create_problem_data,
    create_problem_elements,
    create_reference_data,
    create_storyboard,
    create_stub_course_writer,
    get_first_component,
    get_first_unit,
    get_open_response_data,
)
from sparkth.plugins.storyboard.types import ChunkScope

_ALL_KINDS = frozenset(ProblemKind)
_NUMERICAL_RANGE = re.compile(r"[\[(](?P<low>.+),(?P<high>.+)[\])]")


def _is_number_or_range(text: str) -> bool:
    bounds = _NUMERICAL_RANGE.fullmatch(text.strip())
    try:
        return all(complex(part) is not None for part in ([bounds["low"], bounds["high"]] if bounds else [text]))
    except ValueError:
        return False


def _get_stub_reason_or_none(problem: ResolvedProblem) -> str | None:
    """Get why a stub LMS builds only the question of an input problem, as an LMS that grades by number does."""
    if problem.kind in {ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT} and not problem.answers:
        return "it has no answer"
    for answer in problem.answers:
        if problem.kind == ProblemKind.NUMERICAL_INPUT and not _is_number_or_range(answer.text):
            return f"its answer {answer.text!r} is not a number or a range of numbers"
    if problem.tolerance is not None and not _is_number_or_range(problem.tolerance.rstrip("% ")):
        return f"its tolerance {problem.tolerance!r} is not a number or a percentage"
    return None


def _create_writer(
    kinds: frozenset[ProblemKind] = _ALL_KINDS, get_reason: Callable[[ResolvedProblem], str | None] | None = None
) -> CourseWriter:
    return create_stub_course_writer("stub", kinds, get_reason or _get_stub_reason_or_none)


def _get_report(
    data: dict[str, Any] | None = None,
    *extra: StoryboardElement,
    storyboards: Sequence[Storyboard] | None = None,
    kinds: frozenset[ProblemKind] = _ALL_KINDS,
    writer: CourseWriter | None = None,
    scope: ChunkScope | None = None,
) -> FidelityReport:
    outline = create_outline(data)
    storyboards = [create_storyboard(*extra)] if storyboards is None else storyboards
    return get_fidelity_report(outline, storyboards, writer or _create_writer(kinds), scope)


def _create_storyboard_dating(text: str) -> Storyboard:
    """Create the plants storyboard with `text` as the sentence that dates the section."""
    storyboard = create_storyboard()
    elements = tuple(create_element(e.id, text) if e.id == "12.6" else e for e in storyboard.elements)
    return dataclasses.replace(storyboard, elements=elements)


def _set_date(data: dict[str, Any], setting: str, value: str) -> None:
    scope, name = setting.split(".")
    cited = {"value": value, "source": create_reference_data("12.6")}
    if scope == "section":
        data["sections"][0][name] = cited
    elif scope == "subsection":
        data["sections"][0]["subsections"][0][name] = cited
    else:
        data["settings"][name] = cited


def _use_problem(data: dict[str, Any], problem: dict[str, Any]) -> None:
    get_first_unit(data)["components"].append(problem)


def _create_problem_with(**problem_fields: Any) -> dict[str, Any]:
    component = create_problem_data()
    component["problem"].update(problem_fields)
    return component


def _create_unit_data(key: str, title: str, content: str) -> dict[str, Any]:
    return {
        "key": key,
        "title": create_reference_data(title),
        "components": [{"key": f"{key}-text", "type": "text", "content": [create_reference_data(content)]}],
    }


def _create_link_paragraph(element_id: str) -> StoryboardElement:
    runs = (TextRun("Read the "), TextRun("guide", link="https://e.org/g"), TextRun(" first."))
    return create_element(element_id, runs=runs)


# --- the faithful outline -------------------------------------------------------------------------------------------


def test_a_faithful_outline_has_no_errors_and_no_flags() -> None:
    assert _get_report() == FidelityReport((), ())


def test_a_faithful_outline_with_a_problem_has_no_errors_and_no_flags() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())

    assert _get_report(data, *create_problem_elements()) == FidelityReport((), ())


def test_the_check_never_changes_the_outline() -> None:
    outline = create_outline()
    before = outline.model_dump()

    get_fidelity_report(outline, [create_storyboard()], _create_writer())

    assert outline.model_dump() == before


# --- rule 1: revisions ---------------------------------------------------------------------------------------------


def test_a_storyboard_read_at_another_revision_is_an_error() -> None:
    data = create_outline_data()
    data["storyboard_revisions"][0]["revision"] = "rev-0"

    assert _get_report(data).errors == ("Read the storyboards again: document 12 is now at another revision.",)


def test_a_stale_read_is_the_first_error_before_any_error_about_the_outline_built_on_it() -> None:
    data = create_outline_data()
    data["storyboard_revisions"][0]["revision"] = "rev-0"
    data["flags"] = [{"kind": "missing", "message": "No unit.", "node_key": "unit-1"}]

    errors = _get_report(data).errors

    assert len(errors) > 1
    assert errors[0].startswith("Read the storyboards again")


def test_a_storyboard_the_outline_did_not_read_is_an_error() -> None:
    data = create_outline_data()
    data["storyboard_revisions"] = []

    assert _get_report(data).errors == ("Read the storyboards again: document 12 is now at another revision.",)


def test_a_revision_of_a_document_that_is_not_attached_is_an_error() -> None:
    data = create_outline_data()
    data["storyboard_revisions"].append({"document_id": 99, "revision": "rev-1"})

    assert _get_report(data).errors == ("Read the storyboards again: document 99 is now at another revision.",)


def test_storyboards_read_in_another_order_are_an_error() -> None:
    other = create_storyboard(document_id=13)
    data = create_outline_data()
    data["storyboard_revisions"] = [
        {"document_id": 13, "revision": "rev-1"},
        {"document_id": 12, "revision": "rev-1"},
    ]
    errors = _get_report(data, storyboards=[create_storyboard(), other]).errors

    assert errors[0].startswith("Read the storyboards again")


# --- rule 2: elements exist ----------------------------------------------------------------------------------------


def test_an_unknown_element_is_an_error() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.99"))

    assert _get_report(data).errors == ("Element 12.99 does not exist.",)


def test_an_unknown_element_named_twice_is_reported_once() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data("12.99"), create_reference_data("12.99")]

    assert _get_report(data).errors == ("Element 12.99 does not exist.",)


def test_an_unknown_element_in_a_cited_source_a_flag_or_an_instruction_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["source"] = create_reference_data("12.91")
    data["flags"] = [{"kind": "missing", "message": "No", "references": [create_reference_data("12.92")]}]
    data["instructions"] = [{"element_id": "12.93", "instructs": "Reuse"}]
    get_first_component(data)["instruction_id"] = "12.93"

    errors = _get_report(data).errors

    assert {"Element 12.91 does not exist.", "Element 12.92 does not exist.", "Element 12.93 does not exist."} <= set(
        errors
    )


# --- rule 3: excerpts ----------------------------------------------------------------------------------------------


def test_an_excerpt_that_is_not_verbatim_is_an_error() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [{"element_id": "12.5", "excerpt": "Plants make sugar"}]

    errors = _get_report(data).errors

    assert errors[0] == "The excerpt of element 12.5 is not its exact text: copy it exactly."


def test_an_excerpt_differing_only_in_whitespace_passes() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [{"element_id": "12.5", "excerpt": "Plants  make\nglucose."}]

    assert _get_report(data).errors == ()


def test_an_excerpt_of_an_element_with_no_text_is_an_error() -> None:
    image = create_element("12.7", kind=ElementKind.IMAGE)
    data = create_outline_data()
    get_first_component(data)["content"].append({"element_id": "12.7", "excerpt": "x"})

    assert "The excerpt of element 12.7 is not its exact text: copy it exactly." in _get_report(data, image).errors


# --- rule 4: cited values ------------------------------------------------------------------------------------------


def _use_grading(data: dict[str, Any], name: Any, weight: Any, source: str = "12.5") -> None:
    data["grading"] = {
        "assignment_types": [
            {
                "name": {"value": name, "source": create_reference_data(source)},
                "weight": {"value": weight, "source": create_reference_data(source)},
            }
        ],
        "cutoffs": [],
    }


def test_a_cited_value_must_be_written_in_its_source() -> None:
    data = create_outline_data()
    _use_grading(data, "Homework", 40)

    assert _get_report(data).errors == (
        "Homework is not written in element 12.5.",
        "40 is not written in element 12.5.",
    )


def test_a_cited_text_written_in_its_source_passes_across_whitespace() -> None:
    data = create_outline_data()
    _use_grading(data, "make   glucose", 100, "12.8")

    assert _get_report(data, create_element("12.8", "Plants make\nglucose, worth 100%.")).errors == ()


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("Worth 40%.", 40),
        ("Worth 40.5 points.", 40.5),
        ("Worth 1,000 points.", 1000),
        ("Worth 10-20 points.", 20),
        ("Worth .5 points.", 0.5),
    ],
)
def test_a_cited_number_written_in_its_source_passes(written: str, value: float) -> None:
    data = create_outline_data()
    component = create_problem_data()
    component["problem"]["weight"]["value"] = value
    _use_problem(data, component)
    elements = [e for e in create_problem_elements() if e.id != "12.12"] + [create_element("12.12", written)]

    assert _get_report(data, *elements).errors == ()


def test_a_cited_number_that_is_not_written_in_a_source_with_other_numbers_is_an_error() -> None:
    data = create_outline_data()
    component = create_problem_data()
    component["problem"]["weight"]["value"] = 20
    _use_problem(data, component)
    elements = [e for e in create_problem_elements() if e.id != "12.12"] + [create_element("12.12", "Worth 2 of 200.")]

    assert _get_report(data, *elements).errors == ("20 is not written in element 12.12.",)


def test_a_cited_date_whose_year_day_month_and_time_the_source_writes_passes() -> None:
    assert _get_report().errors == ()  # the section starts on 1 March 2026 at 00:00, written in 12.6


def test_a_cited_date_whose_year_the_source_does_not_write_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2031-03-01T00:00:00+00:00"

    assert _get_report(data).errors == ("2031-03-01T00:00:00+00:00 is not written in element 12.6.",)


def test_a_cited_date_whose_day_the_source_does_not_write_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-25T00:00:00+00:00"

    assert _get_report(data).errors == ("2026-03-25T00:00:00+00:00 is not written in element 12.6.",)


def test_a_cited_date_without_a_time_zone_is_checked_against_its_source_too() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2031-03-01T00:00:00"

    assert _get_report(data).errors == ("2031-03-01T00:00:00 is not written in element 12.6.",)


def test_a_cited_date_whose_month_the_source_does_not_write_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-01"
    storyboard = _create_storyboard_dating("Week 1 starts on 1 March 2026.")

    assert _get_report(data, storyboards=[storyboard]).errors == ("2026-07-01 is not written in element 12.6.",)


@pytest.mark.parametrize(
    ("written", "date_value"),
    [
        ("Week 1 starts on 1 March 2026.", "2026-03-01"),
        ("Week 1 starts on 1st of March, 2026.", "2026-03-01"),
        ("Week 1 starts on 1 Mar 2026.", "2026-03-01"),
        ("Week 1 starts on MARCH 1, 2026.", "2026-03-01"),
        ("Week 1 starts on 1 Sept 2026.", "2026-09-01"),
        ("Week 1 starts on 01/03/2026.", "2026-03-01"),
        ("Week 1 starts on 3/1/2026.", "2026-03-01"),
        ("Week 1 starts on 2026-03-01.", "2026-03-01"),
    ],
)
def test_a_cited_date_whose_month_the_source_writes_as_a_name_an_abbreviation_or_a_number_passes(
    written: str, date_value: str
) -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = date_value

    assert _get_report(data, storyboards=[_create_storyboard_dating(written)]).errors == ()


def test_a_cited_date_in_iso_form_with_its_day_and_month_swapped_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-01-03"
    storyboard = _create_storyboard_dating("Week 1 starts on 2026-03-01.")

    assert _get_report(data, storyboards=[storyboard]).errors == ("2026-01-03 is not written in element 12.6.",)


def test_a_cited_date_alone_whose_source_writes_one_time_is_an_error_that_asks_for_that_time() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"
    storyboard = _create_storyboard_dating("Due on 1 March 2026, 11:59 PM.")

    errors = _get_report(data, storyboards=[storyboard]).errors

    assert len(errors) == 1
    assert "2026-03-01 gives only the date, but element 12.6 writes the time 23:59" in errors[0]
    assert "give the date and that time" in errors[0]


def test_a_cited_date_alone_is_not_an_error_when_its_source_writes_no_time_or_two_times() -> None:
    """The positive control: no time to give, or two times so that none can be told to belong to the date."""
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"

    for written in (
        "Week 1 starts on 1 March 2026.",
        "Opens 1 March 2026 at 9:00 AM and closes 8 March 2026 at 5:00 PM.",
    ):
        assert _get_report(data, storyboards=[_create_storyboard_dating(written)]).errors == ()


@pytest.mark.parametrize(
    "written",
    [
        "Starts 1 March 2026. Video length 25:30.",
        "Starts 1 March 2026, 9:75 marks.",
        "Starts 1 March 2026, 9.75 pm marks.",
    ],
)
def test_a_time_out_of_range_in_the_source_is_not_a_time(written: str) -> None:
    """FC7: a number that looks like a time but is not one is ignored, and never crashes the check."""
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"

    assert _get_report(data, storyboards=[_create_storyboard_dating(written)]).errors == ()


def test_a_time_in_range_in_the_source_is_still_a_time() -> None:
    """The positive control of the test above: the same sentence with a real time asks for it."""
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"
    storyboard = _create_storyboard_dating("Starts 1 March 2026 at 14:30.")

    errors = _get_report(data, storyboards=[storyboard]).errors

    assert len(errors) == 1 and "writes the time 14:30" in errors[0]


def test_the_time_of_another_date_in_the_source_is_not_asked_for() -> None:
    """FC7: the one time belongs to the second date, so the first is not forced to take it."""
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"
    storyboard = _create_storyboard_dating("Opens 1 March 2026; closes 8 March 2026 at 5:00 PM.")

    assert _get_report(data, storyboards=[storyboard]).errors == ()


def test_the_error_for_a_date_alone_names_the_excerpt_that_leaves_the_time_out() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"
    storyboard = _create_storyboard_dating("Due on 1 March 2026, 11:59 PM.")

    errors = _get_report(data, storyboards=[storyboard]).errors

    assert "or cite an excerpt that holds only this date if the time belongs to something else." in errors[0]


def test_a_cited_date_whose_numbers_the_source_writes_apart_from_a_date_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-06"
    storyboard = _create_storyboard_dating("Week 7 starts on 6 2026.")

    assert _get_report(data, storyboards=[storyboard]).errors == ("2026-07-06 is not written in element 12.6.",)


def test_a_day_the_source_writes_only_as_an_hour_is_not_written() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-11T23:59:00+05:00"
    storyboard = _create_storyboard_dating("Due at 11:59 PM in July 2026.")

    assert _get_report(data, storyboards=[storyboard]).errors == (
        "2026-07-11T23:59:00+05:00 is not written in element 12.6.",
    )


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("Due on 1 March 2026, 11:59 PM.", "2026-03-01T23:59:00+05:00"),
        ("Due on 1 March 2026 at 23:59.", "2026-03-01T23:59:00+05:00"),
        ("Due on March 1, 2026 11:59pm.", "2026-03-01T23:59:00+05:00"),
        ("Due on 1 Mar 2026 11:59 p.m.", "2026-03-01T23:59:00+05:00"),
        ("Due on 1 March 2026 by 11 PM.", "2026-03-01T23:00:00+05:00"),
        ("Due on 1 March 2026 at 9:30 AM.", "2026-03-01T09:30:00"),
        ("Due on 1 March 2026 at 12:00 AM.", "2026-03-01T00:00:00"),
        ("Due on 1 March 2026 at 12:15 PM.", "2026-03-01T12:15:00"),
        ("Due at midnight on 1 March 2026.", "2026-03-01T00:00:00"),
        ("Due at noon on 1 March 2026.", "2026-03-01T12:00:00"),
    ],
)
def test_a_cited_time_the_source_writes_in_12_or_24_hour_form_passes(written: str, value: str) -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = value

    assert _get_report(data, storyboards=[_create_storyboard_dating(written)]).errors == ()


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("Week 1 starts on 1 March 2026.", "2026-03-01T23:59:00+05:00"),
        ("Week 1 starts on 1 March 2026.", "2026-03-01T00:00:00+05:00"),
        ("Week 1 starts on 1 March 2026.", "2026-03-01T00:00:00"),
        ("Due on 1 March 2026, 11:59 PM.", "2026-03-01T23:00:00+05:00"),
        ("Due on 1 March 2026, 11:59 PM.", "2026-03-01T11:59:00+05:00"),
    ],
)
def test_a_cited_time_the_source_does_not_write_is_an_error_that_asks_for_the_date_alone(
    written: str, value: str
) -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = value

    errors = _get_report(data, storyboards=[_create_storyboard_dating(written)]).errors

    assert len(errors) == 1
    assert f"The time of {value} is not written in element 12.6" in errors[0]
    assert "give only the date" in errors[0]


def test_a_cited_number_that_the_source_does_not_write_is_an_error() -> None:
    data = create_outline_data()
    _use_grading(data, "Homework", 41, "12.8")

    errors = _get_report(data, create_element("12.8", "Homework is worth 40%.")).errors

    assert errors == ("41 is not written in element 12.8.",)


def test_a_cited_value_of_an_excerpt_source_must_be_in_the_excerpt() -> None:
    data = create_outline_data()
    data["settings"]["language"] = {"value": "glucose", "source": {"element_id": "12.5", "excerpt": "Plants make"}}

    assert _get_report(data).errors == ("glucose is not written in element 12.5.",)


# --- rule 5: a correct option cites its source -----------------------------------------------------------------------


def test_a_correct_option_without_a_source_is_an_error() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())
    option = ProblemOption.model_construct(
        text=ElementReference(element_id="12.8"),
        correct=True,
        correct_source=None,
        feedback=[ElementReference(element_id="12.10")],
    )
    outline = create_outline(data)
    component = outline.sections[0].subsections[0].units[0].components[-1]
    assert isinstance(component, ProblemComponent)
    component.problem.options[0] = option

    report = get_fidelity_report(outline, [create_storyboard(*create_problem_elements())], _create_writer())

    assert report.errors == ("Cite the element that says option Carbon dioxide is correct.",)


def test_a_correct_option_with_a_source_passes() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())

    assert _get_report(data, *create_problem_elements()).errors == ()


# --- rule 6: duplicates --------------------------------------------------------------------------------------------


def test_an_element_placed_twice_is_an_error() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.5"))

    assert _get_report(data).errors == (
        "Element 12.5 is placed twice: place it once, or cite the instruction that asks for reuse.",
    )


def test_a_course_setting_that_holds_an_element_a_node_places_is_not_a_duplicate() -> None:
    data = create_outline_data()
    data["settings"]["overview"] = [create_reference_data("12.5")]

    assert _get_report(data).errors == ()


def test_an_element_placed_twice_by_instruction_passes() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Repeat the sentence"}]
    get_first_component(data)["content"].append(create_reference_data("12.5"))
    get_first_component(data)["instruction_id"] = "12.7"

    assert _get_report(data, create_element("12.7", "Repeat the last sentence.")).errors == ()


def test_an_instruction_on_either_node_lets_an_element_be_placed_twice() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Repeat"}]
    unit = get_first_unit(data)
    unit["components"].append(
        {"key": "text-2", "type": "text", "content": [create_reference_data("12.5")], "instruction_id": "12.7"}
    )

    assert _get_report(data, create_element("12.7", "Repeat.")).errors == ()


def test_an_excerpt_inside_a_placed_element_is_a_duplicate() -> None:
    data = create_outline_data()
    unit = get_first_unit(data)
    unit["components"].append(
        {"key": "text-2", "type": "text", "content": [{"element_id": "12.5", "excerpt": "glucose"}]}
    )

    assert _get_report(data).errors == (
        "Element 12.5 is placed twice: place it once, or cite the instruction that asks for reuse.",
    )


def test_two_excerpts_that_overlap_are_a_duplicate() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [
        {"element_id": "12.5", "excerpt": "Plants make"},
        {"element_id": "12.5", "excerpt": "make glucose."},
    ]

    assert "Element 12.5 is placed twice" in _get_report(data).errors[0]


def test_two_excerpts_that_do_not_overlap_are_not_a_duplicate() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [
        {"element_id": "12.5", "excerpt": "Plants make"},
        {"element_id": "12.5", "excerpt": "glucose."},
    ]

    assert _get_report(data).errors == ()


def test_a_table_and_one_of_its_cells_placed_together_are_a_duplicate() -> None:
    cell = create_element("12.8", kind=ElementKind.TABLE_CELL, children=(create_element("12.9", "A"),), row=0, column=0)
    table = create_element("12.7", kind=ElementKind.TABLE, children=(cell,))
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data("12.7"), create_reference_data("12.9")]

    assert _get_report(data, table).errors == (
        "Element 12.9 is placed twice: place it once, or cite the instruction that asks for reuse.",
    )


def test_a_cited_source_that_is_also_placed_is_not_a_duplicate() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["source"] = create_reference_data("12.5")

    assert [e for e in _get_report(data).errors if "placed twice" in e] == []


# --- rule 7: coverage ----------------------------------------------------------------------------------------------


def test_an_element_unaccounted_for_is_an_error() -> None:
    errors = _get_report(None, create_element("12.7", "A left over sentence.")).errors

    assert errors == ("Element 12.7 is not placed, read as an instruction, or flagged.",)


def test_an_element_read_as_an_instruction_is_accounted_for() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Hide the teacher notes"}]

    assert _get_report(data, create_element("12.7", "Note to Sparkth: hide this.")).errors == ()


def test_an_element_in_a_flags_references_is_accounted_for() -> None:
    data = create_outline_data()
    data["flags"] = [{"kind": "ambiguous", "message": "Unclear", "references": [create_reference_data("12.7")]}]

    assert _get_report(data, create_element("12.7", "An unclear sentence.")).errors == ()


def test_an_element_cited_as_a_source_is_accounted_for() -> None:
    assert _get_report(None).errors == ()  # 12.6 is only the source of the section's date


_DISCUSSION_CAVEAT = (
    "Unit unit-1 asks for a discussion, which Open edX shows only when the course uses the new discussion provider "
    "(the `discussions.enable_new_structure_discussions` flag): Sparkth turns the unit's discussion on."
)
_GRADED_CAVEAT = (
    " The unit is in a graded subsection, so `enable_graded_units` must also be on in the course's discussion settings."
)


def _create_discussion_data(graded: bool) -> dict[str, Any]:
    """Create the plants outline whose first unit cites 12.7 as its discussion, in a subsection that may be graded."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = create_reference_data("12.7")
    get_first_component(data)["content"].append(create_reference_data("12.7"))
    if graded:
        data["sections"][0]["subsections"][0]["graded_as"] = create_cited_data("Homework", "12.5")
        name, weight = create_cited_data("Homework", "12.5"), create_cited_data(100, "12.5")
        data["grading"] = {"assignment_types": [{"name": name, "weight": weight}], "cutoffs": []}
    return data


def _get_discussion_flags(graded: bool) -> list[StoryboardFlag]:
    report = _get_report(_create_discussion_data(graded), create_element("12.7", "Discussion: describe a plant."))
    return [f for f in report.flags if "asks for a discussion" in f.message]


def test_a_discussion_request_is_flagged_for_the_provider_it_needs() -> None:
    """R36: the course does not exist at check time, so the provider is a caveat the author reviews later."""
    (flag,) = _get_discussion_flags(graded=False)

    assert (flag.kind, flag.severity, flag.node_key, flag.kept_node_key) == (
        FlagKind.UNSUPPORTED,
        FlagSeverity.REVIEW_LATER,
        None,
        "unit-1",
    )
    assert flag.message == _DISCUSSION_CAVEAT
    assert [r.element_id for r in flag.references] == ["12.7"]


def test_a_discussion_request_in_a_graded_subsection_is_flagged_for_graded_units_too() -> None:
    (flag,) = _get_discussion_flags(graded=True)

    assert flag.message == _DISCUSSION_CAVEAT + _GRADED_CAVEAT


def test_a_unit_that_does_not_ask_for_a_discussion_has_no_discussion_flag() -> None:
    """R36: the positive control of the tests above."""
    assert [f for f in _get_report(None).flags if "discussion" in f.message] == []


def _get_discussion_request_errors(text: str, excerpt: str | None = None) -> list[str]:
    """Check the plants outline whose first unit cites the element 12.7, which holds `text`, as its discussion."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = {"element_id": "12.7", "excerpt": excerpt}
    get_first_component(data)["content"].append(create_reference_data("12.7"))
    return [e for e in _get_report(data, create_element("12.7", text)).errors if "discussion" in e]


def _get_no_discussion_error() -> str:
    return "Element 12.7 does not ask for a discussion: cite the element that does, or leave the unit's discussion out."


@pytest.mark.parametrize(
    "text",
    [
        "Plants make sugar from light.",
        "No discussion this week.",
        "There is no forum for this unit.",
        "Post your answer on the worksheet.",
        "Reply to the email.",
    ],
)
def test_a_discussion_cited_from_an_element_that_does_not_ask_for_one_is_an_error(text: str) -> None:
    """FC7, L86: the discussion is a setting turned on by its source, so the source must ask for a discussion."""
    assert _get_discussion_request_errors(text) == [_get_no_discussion_error()]


@pytest.mark.parametrize(
    "text",
    [
        "Add a discussion here.",
        "Discuss how a plant gets light.",
        "Join the course forum.",
        "Post a reply to two classmates.",
        "Respond to a classmate's post.",
    ],
)
def test_a_discussion_cited_from_an_element_that_asks_for_one_is_no_error(text: str) -> None:
    """FC7, L86: the positive control of the test above."""
    assert _get_discussion_request_errors(text) == []


def test_a_discussion_cited_from_an_excerpt_is_checked_on_the_excerpt() -> None:
    """FC7, L86: the element asks elsewhere, but the cited part does not."""
    text = "Add a discussion here. Plants make sugar."

    assert _get_discussion_request_errors(text, "Plants make sugar.") == [_get_no_discussion_error()]
    assert _get_discussion_request_errors(text, "Add a discussion here.") == []


_UNACCOUNTED_12_7 = ("Element 12.7 is not placed, read as an instruction, or flagged.",)


def test_the_discussion_request_does_not_account_for_its_element() -> None:
    """FC2, R36: the unit's discussion is a setting, so the text of its element is still placed or read."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = create_reference_data("12.7")

    assert _get_report(data, create_element("12.7", "Add a discussion here.")).errors == _UNACCOUNTED_12_7


def test_a_discussion_prompt_placed_as_text_is_accounted_for() -> None:
    """FC2, R36: the positive control of the test above: the prompt is placed, and the request still cites it."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = create_reference_data("12.7")
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, create_element("12.7", "Discussion: describe a plant you saw.")).errors == ()


def test_a_line_that_only_asks_for_a_discussion_is_accounted_for_as_an_instruction() -> None:
    """FC2, R36: the positive control: a line that asks and holds no prompt is listed as an instruction."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = create_reference_data("12.7")
    data["instructions"] = [{"element_id": "12.7", "instructs": "Open a discussion in this unit"}]

    assert _get_report(data, create_element("12.7", "Add a discussion here.")).errors == ()


def test_a_discussion_request_does_not_account_for_the_paragraphs_inside_its_element() -> None:
    """FC2, R36: the prompt can sit in a paragraph of a table cell, and citing the cell must not hide it."""
    data = create_outline_data()
    get_first_unit(data)["discussion"] = create_reference_data("12.7")
    prompt = create_element("12.8", "Discuss how a plant gets light.")
    cell = create_element("12.7", kind=ElementKind.TABLE_CELL, children=(prompt,), row=0, column=0)

    errors = _get_report(data, cell, prompt).errors

    assert "Element 12.8 is not placed, read as an instruction, or flagged." in errors


def test_an_element_named_by_a_nodes_instruction_is_accounted_for() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Reuse"}]
    unit = get_first_unit(data)
    unit["instruction_id"] = "12.7"

    assert _get_report(data, create_element("12.7", "Reuse the unit.")).errors == ()


def test_a_horizontal_rule_and_an_empty_element_need_no_account() -> None:
    rule = create_element("12.7", kind=ElementKind.HORIZONTAL_RULE)
    blank = create_element("12.8", "  \n ")

    assert _get_report(None, rule, blank).errors == ()


def test_an_image_and_a_video_link_need_an_account() -> None:
    image = create_element("12.7", kind=ElementKind.IMAGE)
    video = create_element("12.8", "Watch", ElementKind.VIDEO_LINK, url="https://youtu.be/abc123")

    assert _get_report(None, image, video).errors == (
        "Element 12.7 is not placed, read as an instruction, or flagged.",
        "Element 12.8 is not placed, read as an instruction, or flagged.",
    )


def _create_table(cell_texts: Sequence[str]) -> list[StoryboardElement]:
    cells = tuple(
        create_element(
            f"12.{8 + 2 * index}",
            kind=ElementKind.TABLE_CELL,
            children=(create_element(f"12.{9 + 2 * index}", text),),
            row=0,
            column=index,
        )
        for index, text in enumerate(cell_texts)
    )
    return [create_element("12.7", kind=ElementKind.TABLE, children=cells)]


def test_a_table_with_merged_cells_placed_whole_has_no_errors_or_flags() -> None:
    """FC2, FC3: a spanning cell is one element, placed once with its table."""
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, create_merged_table()) == FidelityReport((), ())


def _get_duplicate_errors(second_unit_content_id: str) -> list[str]:
    """Get the placed-twice errors when a unit places every merged cell and a second unit places an element."""
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data(cell_id) for cell_id in ("12.8", "12.9", "12.10")]
    unit = _create_unit_data("unit-b", "12.11", second_unit_content_id)
    data["sections"][0]["subsections"][0]["units"].append(unit)
    extra = (create_merged_table(), create_element("12.11", "Second unit"), create_element("12.12", "More text"))

    return [error for error in _get_report(data, *extra).errors if "placed twice" in error]


def test_a_spanning_cell_placed_in_two_units_is_a_duplicate() -> None:
    """FC3: a spanning cell is one element, so a second unit placing it repeats it; another element does not."""
    assert _get_duplicate_errors("12.12") == []
    assert _get_duplicate_errors("12.8") == [
        "Element 12.8 is placed twice: place it once, or cite the instruction that asks for reuse.",
        "Element 12.8.p is placed twice: place it once, or cite the instruction that asks for reuse.",
    ]


def test_a_table_is_covered_when_it_is_placed() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, *_create_table(["A", "B"])).errors == ()


def test_a_table_is_covered_when_all_its_cells_are_placed() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data("12.8"), create_reference_data("12.10")]

    assert _get_report(data, *_create_table(["A", "B"])).errors == ()


def test_a_table_with_one_cell_left_out_reports_that_cell() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.8"))

    assert _get_report(data, *_create_table(["A", "B"])).errors == (
        "Element 12.10 is not placed, read as an instruction, or flagged.",
    )


def test_a_table_with_no_cell_placed_is_reported_once() -> None:
    assert _get_report(None, *_create_table(["A", "B"])).errors == (
        "Element 12.7 is not placed, read as an instruction, or flagged.",
    )


def _get_part_errors(excerpts: list[str]) -> tuple[str, ...]:
    data = create_outline_data()
    get_first_component(data)["content"] = [{"element_id": "12.5", "excerpt": excerpt} for excerpt in excerpts]
    return _get_report(data).errors


@pytest.mark.parametrize(
    ("excerpts", "left_out"),
    [
        (["make glucose."], "Plants"),
        (["Plants make"], "glucose."),
        (["Plants", "glucose."], "make"),
    ],
)
def test_text_outside_every_excerpt_of_an_element_is_an_error(excerpts: list[str], left_out: str) -> None:
    assert _get_part_errors(excerpts) == (
        f"Part '{left_out}' of element 12.5 is not placed, read as an instruction, or flagged.",
    )


def test_punctuation_left_out_of_an_excerpt_needs_no_accounting() -> None:
    """A lone full stop or comma outside the excerpts holds no word of the course."""
    assert _get_part_errors(["Plants make glucose"]) == ()


def test_two_excerpts_that_together_cover_the_whole_text_pass() -> None:
    assert _get_part_errors(["Plants make", "glucose."]) == ()


def test_an_excerpt_inside_another_excerpt_of_the_element_leaves_nothing_out() -> None:
    errors = _get_part_errors(["Plants make glucose.", "make"])

    assert [e for e in errors if e.startswith("Part")] == []


def test_a_part_left_out_of_an_excerpt_is_accounted_for_by_a_flag_naming_the_whole_element() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [{"element_id": "12.5", "excerpt": "Plants"}]
    data["flags"] = [{"kind": "ambiguous", "message": "Rest", "references": [create_reference_data("12.5")]}]

    assert _get_report(data).errors == ()


def test_a_part_left_out_of_an_excerpt_is_accounted_for_by_a_flag_naming_that_part() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [{"element_id": "12.5", "excerpt": "Plants"}]
    rest = {"element_id": "12.5", "excerpt": "make glucose."}
    data["flags"] = [{"kind": "ambiguous", "message": "Rest", "references": [rest]}]

    assert _get_report(data).errors == ()


def test_a_part_left_out_of_an_excerpt_in_a_problem_part_is_an_error() -> None:
    data = create_outline_data()
    component = create_problem_data()
    component["problem"]["stem"] = [{"element_id": "12.7", "excerpt": "Which gas"}]
    _use_problem(data, component)

    errors = _get_report(data, *create_problem_elements()).errors

    assert errors == ("Part 'do plants take in?' of element 12.7 is not placed, read as an instruction, or flagged.",)


def _get_unstorable_flags(data: dict[str, Any], *extra: StoryboardElement) -> list[tuple[str | None, str]]:
    report = _get_report(data, *extra)
    return [(f.node_key, f.message) for f in report.flags if f.kind == FlagKind.UNSUPPORTED]


def test_a_placed_character_the_lms_cannot_store_flags_and_leaves_out_the_node() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    flags = _get_unstorable_flags(data, create_element("12.7", "Page\x0cbreak"))

    assert flags == [("text-1", "Element 12.7 holds a character the LMS cannot store")]


def test_an_element_the_lms_cannot_store_is_flagged_once_for_a_node() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data("12.7"), create_reference_data("12.7")]

    assert len(_get_unstorable_flags(data, create_element("12.7", "a\x0cb"))) == 1


def test_a_soft_line_break_is_fine_in_content_and_in_a_title() -> None:
    soft_break = create_element("12.7", runs=(TextRun("a\x0bb"),))
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))
    assert _get_unstorable_flags(data, soft_break) == []

    title = create_element("12.8", runs=(TextRun("a\x0bb"),), kind=ElementKind.HEADING, level=3)
    get_first_unit(data)["title"] = create_reference_data("12.8")
    data["sections"][0]["subsections"][0]["units"][0]["components"][0]["content"].pop()
    assert _get_unstorable_flags(data, soft_break, title) == []
    assert _create_unstorable_title_error("12.8", "unit", "unit-1") not in _get_report(data, soft_break, title).errors


def _create_unstorable_title_error(element_id: str, kind: str, key: str) -> str:
    return (
        f"Element {element_id} holds a character the LMS cannot store: "
        f"give {kind} {key} a placeholder title, and flag element {element_id} with kept_node_key {key}."
    )


def test_a_unit_title_the_lms_cannot_store_is_an_error_asking_for_a_placeholder() -> None:
    """FC2: a unit is never left out, so its unstorable title is refused until it has a placeholder."""
    data = create_outline_data()
    get_first_unit(data)["title"] = create_reference_data("12.7")
    report = _get_report(data, create_element("12.7", "Uni\x0ct", ElementKind.HEADING, level=3))

    assert _create_unstorable_title_error("12.7", "unit", "unit-1") in report.errors
    assert [f for f in report.flags if f.kind == FlagKind.UNSUPPORTED] == []


@pytest.mark.parametrize(("kind", "key"), [("section", "section-1"), ("subsection", "subsection-1")])
def test_a_section_or_subsection_title_the_lms_cannot_store_is_an_error(kind: str, key: str) -> None:
    data = create_outline_data()
    node = data["sections"][0] if kind == "section" else data["sections"][0]["subsections"][0]
    node["title"] = create_reference_data("12.7")
    report = _get_report(data, create_element("12.7", "Ti\x0ctle", ElementKind.HEADING, level=1))

    assert _create_unstorable_title_error("12.7", kind, key) in report.errors


def test_an_outline_that_follows_the_unstorable_title_error_has_no_error_left() -> None:
    """The error's whole fix: a placeholder title and a flag on the element that is no longer placed."""
    storyboard = create_storyboard()
    title = create_element("12.4", "Uni\x0ct", ElementKind.HEADING, level=3)
    elements = tuple(title if e.id == "12.4" else e for e in storyboard.elements)
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 1")
    data["flags"] = [
        {
            "kind": "missing",
            "message": "The title holds a character the LMS cannot store.",
            "references": [create_reference_data("12.4")],
            "kept_node_key": "unit-1",
        }
    ]

    report = _get_report(data, storyboards=[dataclasses.replace(storyboard, elements=elements)])

    assert report.errors == ()


def test_a_text_the_lms_cannot_store_in_a_component_is_flagged_and_gives_no_error() -> None:
    """The positive control: a component keeps the flag that leaves it out, and the check refuses nothing."""
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))
    report = _get_report(data, create_element("12.7", "Page\x0cbreak"))

    assert [(f.node_key, f.severity) for f in report.flags if f.kind == FlagKind.UNSUPPORTED] == [
        ("text-1", FlagSeverity.REVIEW_LATER)
    ]
    assert report.errors == ()


def test_a_character_in_a_course_setting_is_flagged_without_leaving_a_node_out() -> None:
    data = create_outline_data()
    data["settings"]["overview"] = [create_reference_data("12.7")]

    assert _get_unstorable_flags(data, create_element("12.7", "a\x0cb")) == [
        (None, "Element 12.7 holds a character the LMS cannot store")
    ]


def test_a_character_outside_the_placed_excerpt_is_not_flagged() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append({"element_id": "12.7", "excerpt": "and more"})
    element = create_element("12.7", "and more\x0c")

    assert _get_unstorable_flags(data, element) == []


def test_a_cited_source_the_lms_cannot_store_is_an_error() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["source"] = create_reference_data("12.7")
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00Z"
    errors = _get_report(data, create_element("12.7", "Starts 1 March\x0c2026")).errors

    assert "Element 12.7 holds a character the LMS cannot store: cite another element." in errors


# --- rule 8: links -------------------------------------------------------------------------------------------------


def test_dropping_a_link_through_an_excerpt_is_an_error() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append({"element_id": "12.7", "excerpt": "Read the"})

    errors = _get_report(data, _create_link_paragraph("12.7")).errors

    assert "The link 'guide' of element 12.7 is left out." in errors


def test_an_excerpt_that_keeps_the_link_passes() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append({"element_id": "12.7", "excerpt": "Read the guide first."})

    assert _get_report(data, _create_link_paragraph("12.7")).errors == ()


def test_placing_the_whole_element_keeps_its_link() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, _create_link_paragraph("12.7")).errors == ()


def test_two_excerpts_that_together_keep_the_link_pass() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] += [
        {"element_id": "12.7", "excerpt": "Read the"},
        {"element_id": "12.7", "excerpt": "guide first."},
    ]

    assert _get_report(data, _create_link_paragraph("12.7")).errors == ()


# --- rule 9: order -------------------------------------------------------------------------------------------------


def _create_unit_elements() -> list[StoryboardElement]:
    return [
        create_element("12.8", "Unit A", ElementKind.HEADING, level=3),
        create_element("12.9", "About A."),
        create_element("12.10", "Unit B", ElementKind.HEADING, level=3),
        create_element("12.11", "About B."),
    ]


def test_units_placed_in_storyboard_order_are_not_flagged() -> None:
    data = create_outline_data()
    data["sections"][0]["subsections"][0]["units"] += [
        _create_unit_data("unit-a", "12.8", "12.9"),
        _create_unit_data("unit-b", "12.10", "12.11"),
    ]

    assert _get_report(data, *_create_unit_elements()) == FidelityReport((), ())


def _create_order_error(node_key: str, element_id: str) -> str:
    return (
        f"Node {node_key} places element {element_id} before content placed earlier: "
        "keep the storyboard's order, or cite the instruction that asks for it."
    )


def test_a_node_out_of_order_without_an_instruction_is_an_error() -> None:
    """FC4: an order the storyboard does not have is refused, so nothing is left out to hide it."""
    data = create_outline_data()
    get_first_unit(data)["components"] = [
        {"key": "text-1", "type": "text", "content": [create_reference_data("12.11")]},
        {"key": "text-2", "type": "text", "content": [create_reference_data("12.9")]},
    ]

    report = _get_report(data, *_create_unit_elements())

    assert _create_order_error("text-2", "12.9") in report.errors
    assert [f for f in report.flags if "order" in f.message] == []


def test_a_node_out_of_order_by_instruction_is_flagged_for_review_and_kept() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Put the B text first"}]
    get_first_unit(data)["components"] = [
        {"key": "text-0", "type": "text", "content": [create_reference_data("12.11")]},
        {"key": "text-1", "type": "text", "content": [create_reference_data("12.9")], "instruction_id": "12.7"},
    ]

    report = _get_report(data, create_element("12.7", "Put B first."), *_create_unit_elements())

    assert [(f.kind, f.severity, f.message, f.node_key, f.kept_node_key) for f in report.flags] == [
        (
            FlagKind.AMBIGUOUS,
            FlagSeverity.REVIEW_LATER,
            "Placed out of storyboard order, as instruction 12.7 asks",
            None,
            "text-1",
        )
    ]
    assert [r.element_id for r in report.flags[0].references] == ["12.9", "12.7"]
    assert not [error for error in report.errors if "before content placed earlier" in error]


def test_a_node_citing_an_instruction_that_is_in_order_has_no_order_flag() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Keep this"}]
    get_first_component(data)["instruction_id"] = "12.7"

    assert _get_report(data, create_element("12.7", "Keep it.")).flags == ()


def test_an_element_placed_twice_under_an_instruction_is_flagged_for_the_author() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Repeat the sentence"}]
    get_first_component(data)["content"].append(create_reference_data("12.5"))
    get_first_component(data)["instruction_id"] = "12.7"

    report = _get_report(data, create_element("12.7", "Repeat the last sentence."))

    assert [(f.kind, f.message, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, "Element 12.5 is placed twice, as instruction 12.7 asks", None, "text-1")
    ]
    assert [r.element_id for r in report.flags[0].references] == ["12.5", "12.7"]


def test_an_element_placed_three_times_under_an_instruction_is_flagged_once() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Repeat"}]
    get_first_component(data)["content"] += [create_reference_data("12.5"), create_reference_data("12.5")]
    get_first_component(data)["instruction_id"] = "12.7"

    assert len(_get_report(data, create_element("12.7", "Repeat.")).flags) == 1


def _get_order_errors(components: list[dict[str, Any]], *extra: StoryboardElement) -> list[str]:
    data = create_outline_data()
    get_first_unit(data)["components"] = components
    elements = extra or _create_unit_elements()
    return [error for error in _get_report(data, *elements).errors if "before content placed earlier" in error]


def _create_text_data(key: str, *references: dict[str, str]) -> dict[str, Any]:
    return {"key": key, "type": "text", "content": list(references)}


def test_a_node_that_places_its_elements_in_reverse_order_is_an_error() -> None:
    node = _create_text_data("a", *(create_reference_data(i) for i in ("12.10", "12.9", "12.8")))

    assert _get_order_errors([node]) == [_create_order_error("a", "12.9")]


def test_a_node_that_places_its_elements_in_storyboard_order_is_not_an_error() -> None:
    node = _create_text_data("a", *(create_reference_data(i) for i in ("12.8", "12.9", "12.10")))

    assert _get_order_errors([node]) == []


def test_a_node_after_one_that_spans_several_elements_is_compared_with_its_last() -> None:
    first = _create_text_data("a", create_reference_data("12.8"), create_reference_data("12.10"))
    second = _create_text_data("b", create_reference_data("12.9"))

    assert _get_order_errors([first, second]) == [_create_order_error("b", "12.9")]


def test_a_node_placed_late_keeps_the_furthest_point_for_the_nodes_after_it() -> None:
    nodes = [
        _create_text_data(key, create_reference_data(i)) for key, i in (("a", "12.10"), ("b", "12.8"), ("c", "12.9"))
    ]

    assert _get_order_errors(nodes) == [_create_order_error("b", "12.8"), _create_order_error("c", "12.9")]


def test_excerpts_of_one_element_in_reverse_order_are_an_error() -> None:
    first = _create_text_data("a", {"element_id": "12.9", "excerpt": "About"})
    second = _create_text_data("b", {"element_id": "12.9", "excerpt": "A."})
    reversed_ = _get_order_errors([second, first])
    in_order = _get_order_errors([first, second])

    assert reversed_ == [_create_order_error("a", "12.9")]
    assert in_order == []


def test_a_problems_feedback_may_come_later_in_the_storyboard_than_the_next_node() -> None:
    data = create_outline_data()
    later = _create_text_data("later", create_reference_data("12.16"))
    get_first_unit(data)["components"] = [create_problem_data(), later]
    elements = create_problem_elements()
    elements.insert(3, create_element("12.16", "Next text."))  # the feedback 12.10 now comes after it

    assert _get_report(data, *elements).flags == ()


def test_a_problems_stem_that_comes_before_the_previous_nodes_text_is_an_error() -> None:
    data = create_outline_data()
    later = _create_text_data("earlier", create_reference_data("12.16"))
    get_first_unit(data)["components"] = [later, create_problem_data()]
    elements = [*create_problem_elements(), create_element("12.16", "Late text.")]

    errors = _get_report(data, *elements).errors

    assert _create_order_error("problem-1", "12.7") in errors


def test_documents_follow_the_order_they_were_attached() -> None:
    first = create_storyboard()
    second = Storyboard(
        13, "More", "rev-1", (create_element("13.1", "Later text."), create_element("13.2", "Earlier text."))
    )
    data = create_outline_data()
    data["storyboard_revisions"].append({"document_id": 13, "revision": "rev-1"})
    unit = get_first_unit(data)
    unit["components"].append({"key": "text-2", "type": "text", "content": [create_reference_data("13.1")]})
    unit["components"].append({"key": "text-3", "type": "text", "content": [create_reference_data("13.2")]})

    assert _get_report(data, storyboards=[first, second]) == FidelityReport((), ())


def test_a_document_placed_before_an_earlier_attached_one_is_an_error() -> None:
    first = create_storyboard()
    second = Storyboard(13, "More", "rev-1", (create_element("13.1", "Later text."),))
    data = create_outline_data()
    data["storyboard_revisions"].append({"document_id": 13, "revision": "rev-1"})
    unit = get_first_unit(data)
    unit["components"].insert(0, {"key": "text-0", "type": "text", "content": [create_reference_data("13.1")]})

    report = _get_report(data, storyboards=[first, second])

    assert report.errors == (_create_order_error("text-1", "12.5"),)


# --- rules 10, 11 and 17: problems -----------------------------------------------------------------------------------


def test_a_problem_kind_the_writer_lacks_is_flagged_unsupported() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())
    kinds = _ALL_KINDS - {ProblemKind.SINGLE_SELECT}

    report = _get_report(data, *create_problem_elements(), kinds=kinds)

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.UNSUPPORTED, "problem-1")]
    assert report.errors == ()


def test_a_problem_kind_the_writer_has_is_not_flagged() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())

    assert _get_report(data, *create_problem_elements(), kinds=frozenset({ProblemKind.SINGLE_SELECT})).flags == ()


def test_a_select_problem_with_no_correct_option_is_flagged_and_kept() -> None:
    """FC6: the problem is built with no answer marked, and the author is told to mark it."""
    data = create_outline_data()
    component = create_problem_data()
    for option in component["problem"]["options"]:
        option["correct"] = False
        option.pop("correct_source", None)
    _use_problem(data, component)

    report = _get_report(data, *create_problem_elements())

    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.MISSING, FlagSeverity.REVIEW_LATER, None, "problem-1")
    ]
    assert report.flags[0].message == (
        "The problem problem-1 has no correct option that the storyboard makes clear: "
        "Sparkth builds it with none marked; mark the answer in Studio."
    )
    assert report.errors == ()


def _create_select_without_a_correct_option(data: dict[str, Any]) -> None:
    component = create_problem_data()
    for option in component["problem"]["options"]:
        option["correct"] = False
        option.pop("correct_source", None)
    _use_problem(data, component)


def test_a_problem_the_agent_leaves_out_gets_no_flag_saying_sparkth_builds_it() -> None:
    data = create_outline_data()
    _create_select_without_a_correct_option(data)
    data["flags"] = [{"kind": "unsupported", "message": "Unclear problem.", "node_key": "problem-1"}]

    report = _get_report(data, *create_problem_elements())

    assert report.flags == ()  # the agent's own flag, which leaves the problem out, is the only one


def test_a_problem_the_check_leaves_out_for_unstorable_text_gets_no_flag_saying_sparkth_builds_it() -> None:
    data = create_outline_data()
    _create_select_without_a_correct_option(data)
    elements = [e for e in create_problem_elements() if e.id != "12.7"] + [create_element("12.7", "Name\x0ct it.")]

    report = _get_report(data, *elements)

    assert [(f.kind, f.node_key, f.kept_node_key) for f in report.flags if f.kind == FlagKind.MISSING] == []
    assert [f.node_key for f in report.flags if f.kind == FlagKind.UNSUPPORTED] == ["problem-1"]


def test_a_problem_no_flag_leaves_out_is_still_flagged_for_its_missing_answer() -> None:
    """The positive control of the two tests above."""
    data = create_outline_data()
    _create_select_without_a_correct_option(data)

    report = _get_report(data, *create_problem_elements())

    assert [(f.kind, f.kept_node_key) for f in report.flags] == [(FlagKind.MISSING, "problem-1")]


_CHOICE_IDS = ("12.20", "12.21", "12.22")


def _create_choice_elements(*styles: dict[str, Any]) -> list[StoryboardElement]:
    """Create the elements 12.20, 12.21 ... of choices, each text one run in the given style."""
    return [
        create_element(element_id, runs=(TextRun(f"Choice {index}", **style),))
        for index, (element_id, style) in enumerate(zip(_CHOICE_IDS, styles, strict=False))
    ]


def _create_select_outline_data(
    *correct: bool, kind: str = "single_select", source_id: str | None = None
) -> dict[str, Any]:
    """Use a select problem of one choice per flag, each correct choice citing its own element or `source_id`."""
    options = [
        {
            "text": create_reference_data(element_id),
            "correct": is_correct,
            **({"correct_source": create_reference_data(source_id or element_id)} if is_correct else {}),
        }
        for element_id, is_correct in zip(_CHOICE_IDS, correct, strict=False)
    ]
    data = create_outline_data()
    _use_problem(
        data,
        {
            "key": "problem-1",
            "type": "problem",
            "problem": {"kind": kind, "stem": [create_reference_data("12.7")], "options": options},
        },
    )
    return data


_STEM = create_element("12.7", "Which gas do plants take in?")
_HIGHLIGHT = {"highlight_color": YELLOW}


def test_one_highlighted_choice_marked_correct_raises_no_flag() -> None:
    """FC6: formatting that singles out the one correct choice is a clear answer."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report == FidelityReport((), ())


def test_two_highlighted_choices_in_a_multiple_select_raise_no_flag() -> None:
    """FC6: several choices singled out by the same mark are a clear set."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report == FidelityReport((), ())


def _get_formatting_error(key: str = "problem-1") -> str:
    return (
        f"The formatting of problem {key} does not single out the choices marked correct: "
        "mark no choice correct, and Sparkth flags it. If text says which choice is correct, cite that text instead."
    )


def test_a_correct_choice_without_the_mark_the_others_lack_is_an_error() -> None:
    """FC6: two choices are highlighted but one is marked correct, so the guess must not reach the course."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report.errors == (_get_formatting_error(),)
    assert report.flags == ()


def test_a_correct_choice_of_another_colour_is_an_error() -> None:
    """FC6: a highlight colour is a mark of its own, so a second colour on the others is not the same mark."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, {"highlight_color": "#00ff00"}, {}))

    assert report.errors == (_get_formatting_error(),)


def test_bold_on_every_choice_singles_out_none() -> None:
    """FC6: a mark that every choice has says nothing about which is correct."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements({"bold": True}, {"bold": True}, {"bold": True}))

    assert report.errors == (_get_formatting_error(),)


def test_a_correct_choice_with_no_formatting_at_all_is_an_error() -> None:
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements({}, {}, {}))

    assert report.errors == (_get_formatting_error(),)


def test_the_same_problem_with_no_correct_choice_is_flagged_not_refused() -> None:
    """FC6: the fix the error asks for. Sparkth builds the problem with no answer and flags it, once."""
    data = _create_select_outline_data(False, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report.errors == ()
    assert [(f.kind, f.severity, f.kept_node_key) for f in report.flags] == [
        (FlagKind.MISSING, FlagSeverity.REVIEW_LATER, "problem-1")
    ]
    assert report.flags[0].message == (
        "The problem problem-1 has no correct option that the storyboard makes clear: "
        "Sparkth builds it with none marked; mark the answer in Studio."
    )


def test_one_choice_singled_out_of_a_multiple_select_is_an_error() -> None:
    """FC5: formatting that singles out one choice gives a single select, not checkboxes."""
    data = _create_select_outline_data(True, False, False, kind="multiple_select")

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report.errors == (
        "Formatting singles out one choice of problem problem-1: build it as a single select problem.",
    )


def _create_stem(text: str) -> StoryboardElement:
    return create_element("12.7", text)


def _get_stem_kind_error(key: str, asks_for: str, kind: str) -> str:
    return f"The stem of problem {key} asks for {asks_for}: build it as a {kind} select problem."


def test_a_stem_that_asks_for_all_correct_choices_makes_one_marked_choice_a_multiple_select() -> None:
    """FC5, R31: the stem decides the kind and the mark decides the answer, so one mark in a multiple select is fine."""
    data = _create_select_outline_data(True, False, False, kind="multiple_select")
    stem = _create_stem("Which of these are gases? Select all that apply.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report == FidelityReport((), ())


def test_a_stem_that_asks_for_all_correct_choices_refuses_a_single_select() -> None:
    """FC5, R31: the same single mark gives a single select only when the stem does not say otherwise."""
    data = _create_select_outline_data(True, False, False)
    stem = _create_stem("Which of these are gases? Select all that apply.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report.errors == (_get_stem_kind_error("problem-1", "all the correct choices", "multiple"),)
    assert report.flags == ()


@pytest.mark.parametrize(
    "text",
    [
        "Select one or more correct answers.",
        "Choose one or more answers.",
        "Select the correct answer(s).",
        "There may be more than one correct answer.",
    ],
)
@pytest.mark.parametrize("marked", [1, 2])
def test_a_stem_that_asks_for_one_or_more_choices_is_a_multiple_select(text: str, marked: int) -> None:
    """FC5, R31: "one or more" does not ask for one choice, so a multiple select raises nothing, whatever is marked."""
    data = _create_select_outline_data(*([True] * marked + [False] * (3 - marked)), kind="multiple_select")
    choices = [_HIGHLIGHT] * marked + [{}] * (3 - marked)

    report = _get_report(data, _create_stem(text), *_create_choice_elements(*choices))

    assert report == FidelityReport((), ())


def test_a_stem_that_asks_for_one_or_more_choices_refuses_a_single_select() -> None:
    """FC5, R31: the same stem under a single select is an error, so "one or more" is read as many."""
    data = _create_select_outline_data(True, False, False)
    stem = _create_stem("Select one or more correct answers.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report.errors == (_get_stem_kind_error("problem-1", "all the correct choices", "multiple"),)


def test_a_stem_that_asks_for_one_correct_answer_with_two_marked_is_still_a_contradiction() -> None:
    """The positive control of the tests above: "one correct answer" is a single select stem."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")
    stem = _create_stem("There is one correct answer.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert _get_stem_kind_error("problem-1", "one choice", "single") in report.errors


def test_a_stem_that_asks_for_one_choice_refuses_a_multiple_select() -> None:
    """FC5, R31: a single select stem is never built as checkboxes, however many choices are marked."""
    data = _create_select_outline_data(True, False, False, kind="multiple_select")
    stem = _create_stem("Choose one.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report.errors == (_get_stem_kind_error("problem-1", "one choice", "single"),)


def test_a_stem_that_asks_for_one_choice_and_a_single_select_raise_no_error() -> None:
    """The positive control of the tests above."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _create_stem("Choose one."), *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report == FidelityReport((), ())


def test_a_dropdown_is_a_single_choice_for_a_stem_that_asks_for_one() -> None:
    """A dropdown picks one choice, so a stem that asks for one choice fits it and a stem that asks for all does not."""
    one = _get_report(
        _create_select_outline_data(True, False, False, kind="dropdown"),
        _create_stem("Choose one."),
        *_create_choice_elements(_HIGHLIGHT, {}, {}),
    )
    all_correct = _get_report(
        _create_select_outline_data(True, False, False, kind="dropdown"),
        _create_stem("Select all that apply."),
        *_create_choice_elements(_HIGHLIGHT, {}, {}),
    )

    assert one == FidelityReport((), ())
    assert all_correct.errors == (_get_stem_kind_error("problem-1", "all the correct choices", "multiple"),)


def test_a_stem_that_asks_for_one_choice_with_several_singled_out_is_an_error() -> None:
    """FC6, R31: the one contradiction, which is built with no answer and flagged, never with the guess."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")
    stem = _create_stem("Choose one.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report.errors == (
        "The stem of problem problem-1 asks for one choice but the formatting singles out several: build it as a "
        "single select problem with no choice marked correct, and Sparkth flags it.",
        _get_stem_kind_error("problem-1", "one choice", "single"),
    )


def test_a_contradiction_built_with_no_answer_is_flagged_not_refused() -> None:
    """FC6, R31: the fix the error asks for: a single select with no choice marked, and the author is told."""
    data = _create_select_outline_data(False, False, False)

    report = _get_report(data, _create_stem("Choose one."), *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report.errors == ()
    assert [(f.kind, f.kept_node_key) for f in report.flags] == [(FlagKind.MISSING, "problem-1")]


def test_several_singled_out_choices_agree_with_a_stem_that_asks_for_all_correct_choices() -> None:
    """The positive control of the contradiction: the same marks under a multiple select stem raise nothing."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")
    stem = _create_stem("Select all that apply.")

    report = _get_report(data, stem, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}))

    assert report == FidelityReport((), ())


def test_the_stem_of_a_problem_the_agent_leaves_out_is_not_checked_for_its_kind() -> None:
    data = _create_select_outline_data(True, False, False)
    data["flags"] = [{"kind": "unsupported", "message": "Unclear problem.", "node_key": "problem-1"}]

    report = _get_report(data, _create_stem("Select all that apply."), *_create_choice_elements(_HIGHLIGHT, {}, {}))

    assert report.errors == ()


def test_choices_cited_from_formatting_and_from_text_are_an_error() -> None:
    """FC6: a correct choice cited from an answer key would join the marks the others are compared with."""
    data = _create_select_outline_data(True, True, False, kind="multiple_select")
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "problem-1")
    option = component["problem"]["options"][1]
    option["correct_source"] = create_reference_data("12.30")

    report = _get_report(
        data, _STEM, *_create_choice_elements(_HIGHLIGHT, _HIGHLIGHT, {}), create_element("12.30", "B.")
    )

    assert report.errors == (
        "The correct choices of problem problem-1 are cited from their own formatting and from other text: "
        "cite the formatting of every correct choice, or the text that says which are correct.",
    )


def test_answers_cited_from_an_answer_key_are_not_checked_for_marks() -> None:
    """The positive control of the tests above: the same unmarked choices raise no error when an answer key says."""
    data = _create_select_outline_data(True, False, False, source_id="12.30")
    key = create_element("12.30", "The answer is choice 0.")

    report = _get_report(data, _STEM, *_create_choice_elements({}, {}, {}), key)

    assert report == FidelityReport((), ())


def test_a_problem_the_agent_leaves_out_gets_no_error_about_its_formatting() -> None:
    data = _create_select_outline_data(True, False, False)
    data["flags"] = [{"kind": "unsupported", "message": "Unclear problem.", "node_key": "problem-1"}]

    report = _get_report(data, _STEM, *_create_choice_elements({}, {}, {}))

    assert report.errors == ()
    assert report.flags == ()


def test_a_choice_that_cannot_be_read_gets_no_error_about_its_formatting() -> None:
    """The unknown element has its own error; the formatting rule does not crash on it."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_choice_elements(_HIGHLIGHT, {}))

    assert report.errors != ()
    assert _get_formatting_error() not in report.errors


def _create_ticked_elements(*ticked: bool) -> list[StoryboardElement]:
    return [
        create_element(element_id, f"✓ Choice {index}" if is_ticked else f"Choice {index}")
        for index, (element_id, is_ticked) in enumerate(zip(_CHOICE_IDS, ticked, strict=False))
    ]


def test_a_tick_that_marks_the_answer_is_flagged_as_removed_and_names_the_choice() -> None:
    """R30, FC1: Sparkth takes the tick out of the choice, so the flag says so and names the choice as it is built."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False))

    assert report.errors == ()
    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, FlagSeverity.REVIEW_LATER, None, "problem-1")
    ]
    assert report.flags[0].message == (
        'Sparkth removed the tick that marks the choice "Choice 0" as correct in the storyboard from problem '
        "problem-1: the choice is built without it."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.20"]


def test_a_tick_at_the_end_of_a_choice_is_flagged_as_removed_and_the_choice_is_named_without_it() -> None:
    """R30, FC1: a trailing tick marks the answer like a leading one, and the flag quotes the choice learners see."""
    data = _create_select_outline_data(True, False, False)
    elements = _create_ticked_elements(False, False, False)
    elements[0] = create_element("12.20", "Choice 0 (✓)")

    report = _get_report(data, _STEM, *elements)

    assert report.errors == ()
    assert [(f.kind, f.severity, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, FlagSeverity.REVIEW_LATER, "problem-1")
    ]
    assert 'the choice "Choice 0" as correct' in report.flags[0].message


def test_every_ticked_choice_of_a_multiple_select_is_named() -> None:
    data = _create_select_outline_data(True, True, False, kind="multiple_select")

    report = _get_report(data, _STEM, *_create_ticked_elements(True, True, False))

    assert report.flags[0].message == (
        'Sparkth removed the tick that marks the choices "Choice 0" and "Choice 1" as correct in the storyboard from '
        "problem problem-1: the choices are built without it."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.20", "12.21"]


def test_a_tick_is_flagged_when_an_answer_key_gives_the_answer() -> None:
    """R30, FC6: the tick is removed from the choice whoever the answer is cited from, and the author is told."""
    data = _create_select_outline_data(True, False, False, source_id="12.30")
    key = create_element("12.30", "The answer is choice 0.")

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False), key)

    assert report.errors == ()
    assert [f.kept_node_key for f in report.flags] == ["problem-1"]
    assert 'the choice "Choice 0" as correct' in report.flags[0].message


def test_a_ticked_problem_built_with_no_answer_has_the_missing_flag_and_the_tick_flag() -> None:
    """R30, FC6: the problem is built unanswered, yet the tick it had is still removed and the author is told."""
    data = _create_select_outline_data(False, False, False)

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False))

    assert report.errors == ()
    assert sorted(f.kind for f in report.flags) == [FlagKind.MISSING, FlagKind.UNSUPPORTED]


def _get_tick_error(choice: int) -> str:
    return (
        f"Choice {choice} of problem problem-1 leaves out its tick: place the ticked choice whole, with its tick, "
        "and Sparkth removes the tick."
    )


def test_a_choice_placed_without_its_trailing_tick_is_an_error_that_asks_for_the_whole_choice() -> None:
    """R30, F6: the agent places the ticked choice whole, so Sparkth can remove the tick."""
    data = _create_select_outline_data(True, False, False)
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "problem-1")
    component["problem"]["options"][0]["text"] = {"element_id": "12.20", "excerpt": "Choice 0"}
    elements = _create_ticked_elements(False, False, False)
    elements[0] = create_element("12.20", "Choice 0 ✓")

    report = _get_report(data, _STEM, *elements)

    assert report.errors == (_get_tick_error(1),)


@pytest.mark.parametrize("citation", ["answer key", "no answer"])
def test_a_ticked_choice_placed_without_its_tick_is_an_error_whoever_the_answer_is_cited_from(citation: str) -> None:
    """R30, F6: the tick is left out of the choice whatever cites the answer, so the agent is asked for it whole."""
    data = (
        _create_select_outline_data(True, False, False, source_id="12.30")
        if citation == "answer key"
        else _create_select_outline_data(False, False, False)
    )
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "problem-1")
    component["problem"]["options"][0]["text"] = {"element_id": "12.20", "excerpt": "Choice 0"}
    key = create_element("12.30", "The answer is choice 0.")

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False), key)

    assert _get_tick_error(1) in report.errors


def test_a_ticked_choice_placed_whole_is_no_error_whoever_the_answer_is_cited_from() -> None:
    """The positive control of the test above."""
    data = _create_select_outline_data(True, False, False, source_id="12.30")
    key = create_element("12.30", "The answer is choice 0.")

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False), key)

    assert report.errors == ()


def test_a_ticked_choice_placed_without_its_tick_is_an_error_that_asks_for_the_whole_choice() -> None:
    """R30, FC6: the clear answer is kept; the agent is asked to place the choice whole, not to drop the answer."""
    data = _create_select_outline_data(True, False, False)
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "problem-1")
    component["problem"]["options"][0]["text"] = {"element_id": "12.20", "excerpt": "Choice 0"}

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False))

    assert report.errors == (_get_tick_error(1),)


def test_a_ticked_choice_placed_whole_raises_no_error() -> None:
    """The positive control of the test above."""
    data = _create_select_outline_data(True, False, False)

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False))

    assert report.errors == ()


def test_a_tick_on_every_choice_marks_no_answer_and_is_not_flagged() -> None:
    """R30: the positive control of the tests above: a tick every choice has is text, kept as written."""
    data = _create_select_outline_data(True, False, False, source_id="12.30")
    key = create_element("12.30", "The answer is choice 0.")

    report = _get_report(data, _STEM, *_create_ticked_elements(True, True, True), key)

    assert report == FidelityReport((), ())


def test_a_choice_placed_without_a_tick_every_choice_has_is_asked_for_whole_without_saying_it_is_removed() -> None:
    """R30, S4: a tick on every choice marks no answer, so it stays in the text and Sparkth removes nothing."""
    data = _create_select_outline_data(True, False, False)
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "problem-1")
    component["problem"]["options"][0]["text"] = {"element_id": "12.20", "excerpt": "Choice 0"}

    report = _get_report(data, _STEM, *_create_ticked_elements(True, True, True))

    assert report.errors == (
        "Choice 1 of problem problem-1 leaves out its tick: place the ticked choice whole, with its tick.",
    )


def test_a_ticked_choice_the_agent_leaves_out_is_not_flagged_as_changed() -> None:
    data = _create_select_outline_data(True, False, False)
    data["flags"] = [{"kind": "unsupported", "message": "Unclear problem.", "node_key": "problem-1"}]

    report = _get_report(data, _STEM, *_create_ticked_elements(True, False, False))

    assert report.flags == ()


def test_an_input_problem_without_an_answer_is_flagged_and_kept() -> None:
    """FC2: the writer builds the question as text, so the flag keeps the author informed."""
    data = create_outline_data()
    _use_problem(
        data,
        {"key": "p", "type": "problem", "problem": {"kind": "text_input", "stem": [create_reference_data("12.7")]}},
    )

    report = _get_report(data, create_element("12.7", "Name the gas."))

    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.MISSING, FlagSeverity.REVIEW_LATER, None, "p")
    ]
    assert report.flags[0].message == (
        "The problem p has no answer in the storyboard: Sparkth builds its question as text; add the answer in Studio."
    )


def test_the_settings_a_text_build_drops_are_named_in_the_flag_of_a_problem_with_no_answer() -> None:
    data = create_outline_data()
    problem = {
        "kind": "text_input",
        "stem": [create_reference_data("12.7")],
        "weight": {"value": 2, "source": create_reference_data("12.9")},
        "attempts": {"value": 3, "source": create_reference_data("12.9")},
        "show_answer": {"value": "after_attempt", "source": create_reference_data("12.9")},
    }
    _use_problem(data, {"key": "p", "type": "problem", "problem": problem})

    report = _get_report(data, create_element("12.7", "Name the gas."), create_element("12.9", "Worth 2, 3 tries."))

    assert [f.message for f in report.flags] == [
        "The problem p has no answer in the storyboard: Sparkth builds its question as text without its weight, "
        "attempts and show-answer setting; add the answer and set them in Studio: "
        "weight 2, attempts 3, show answer after_attempt."
    ]
    assert [r.element_id for r in report.flags[0].references] == ["12.7", "12.9"]


def test_a_text_input_problem_with_an_answer_is_not_flagged() -> None:
    data = create_outline_data()
    problem = {
        "kind": "text_input",
        "stem": [create_reference_data("12.7")],
        "answers": [{"text": create_reference_data("12.8")}],
    }
    _use_problem(data, {"key": "p", "type": "problem", "problem": problem})

    elements = [create_element("12.7", "Name the gas."), create_element("12.8", "Oxygen")]

    assert _get_report(data, *elements).flags == ()


def _create_numerical_data(answer: str) -> tuple[dict[str, Any], list[StoryboardElement]]:
    data = create_outline_data()
    problem = {
        "kind": "numerical_input",
        "stem": [create_reference_data("12.7")],
        "answers": [{"text": create_reference_data("12.8")}],
    }
    _use_problem(data, {"key": "p", "type": "problem", "problem": problem})
    return data, [create_element("12.7", "How many?"), create_element("12.8", answer)]


def test_a_numerical_answer_that_is_not_a_number_is_flagged_and_kept() -> None:
    """FC2: the writer drops the answer when it builds the question as text, so the flag quotes it."""
    data, elements = _create_numerical_data("about three")

    report = _get_report(data, *elements)

    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, FlagSeverity.REVIEW_LATER, None, "p")
    ]
    assert report.flags[0].message == (
        "The problem p cannot be graded: its answer 'about three' is not a number or a range of numbers. "
        "Sparkth builds its question as text without its answers; add them in Studio: 'about three'."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.8"]


def test_every_answer_of_a_numerical_problem_with_a_bad_answer_is_quoted() -> None:
    """FC2: a good answer written next to a bad one is dropped too, so the flag quotes both."""
    data, elements = _create_numerical_data("about three")
    data["sections"][0]["subsections"][0]["units"][0]["components"][-1]["problem"]["answers"].append(
        {"text": create_reference_data("12.9")}
    )

    report = _get_report(data, *elements, create_element("12.9", "42"))

    assert report.flags[0].message.endswith("add them in Studio: 'about three', '42'.")
    assert "its answer 'about three' is not a number" in report.flags[0].message


def test_a_numerical_tolerance_that_is_not_a_number_is_flagged_and_kept() -> None:
    """FC2: the writer builds the question as text when the tolerance is unreadable, dropping answers and tolerance."""
    data, elements = _create_numerical_data("42")
    component = data["sections"][0]["subsections"][0]["units"][0]["components"][-1]
    component["problem"]["tolerance"] = {"value": "a little", "source": create_reference_data("12.9")}

    report = _get_report(data, *elements, create_element("12.9", "Give or take a little."))

    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, FlagSeverity.REVIEW_LATER, None, "p")
    ]
    assert report.flags[0].message == (
        "The problem p cannot be graded: its tolerance 'a little' is not a number or a percentage. "
        "Sparkth builds its question as text without its answers and tolerance; "
        "add them in Studio: '42', tolerance 'a little'."
    )


def test_a_numerical_problem_with_a_tolerance_and_no_answer_gets_one_flag_quoting_the_tolerance() -> None:
    """The problem has no answer and a tolerance, and the text build drops the tolerance too."""
    data = create_outline_data()
    problem = {
        "kind": "numerical_input",
        "stem": [create_reference_data("12.7")],
        "tolerance": {"value": "5%", "source": create_reference_data("12.8")},
    }
    _use_problem(data, {"key": "p", "type": "problem", "problem": problem})

    report = _get_report(data, create_element("12.7", "How many?"), create_element("12.8", "Within 5%."))

    assert [(f.kind, f.kept_node_key) for f in report.flags] == [(FlagKind.AMBIGUOUS, "p")]
    assert report.flags[0].message == (
        "The problem p cannot be graded: it has no answer. "
        "Sparkth builds its question as text without its tolerance; add them in Studio: tolerance '5%'."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.8"]


def test_a_valid_tolerance_next_to_a_bad_answer_is_quoted_and_referenced() -> None:
    """The text build drops the valid tolerance with the bad answer, so the flag says so."""
    data, elements = _create_numerical_data("about three")
    component = data["sections"][0]["subsections"][0]["units"][0]["components"][-1]
    component["problem"]["tolerance"] = {"value": "5%", "source": create_reference_data("12.9")}

    report = _get_report(data, *elements, create_element("12.9", "Within 5%."))

    assert report.flags[0].message.endswith(
        "Sparkth builds its question as text without its answers and tolerance; "
        "add them in Studio: 'about three', tolerance '5%'."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.8", "12.9"]


def test_the_settings_a_text_build_drops_are_named_in_the_flag() -> None:
    """The cited weight, attempts and show-answer rule are not written either, so the flag names each one set."""
    data, elements = _create_numerical_data("about three")
    component = data["sections"][0]["subsections"][0]["units"][0]["components"][-1]
    component["problem"]["weight"] = {"value": 2, "source": create_reference_data("12.9")}
    component["problem"]["show_answer"] = {"value": "after_attempt", "source": create_reference_data("12.9")}

    report = _get_report(data, *elements, create_element("12.9", "Worth 2, shown after an attempt."))

    assert report.flags[0].message.endswith(
        "Sparkth builds its question as text without its answers, weight and show-answer setting; "
        "add them in Studio: 'about three', weight 2, show answer after_attempt."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.8", "12.9"]


def test_the_course_writers_own_rule_decides_which_problems_are_flagged() -> None:
    """The check holds no rule of its own: a writer that grades "about three" gets no flag, one that cannot does."""
    data, elements = _create_numerical_data("about three")

    graded = _get_report(data, *elements, writer=_create_writer(get_reason=lambda problem: None))
    refused = _get_report(data, *elements, writer=_create_writer(get_reason=lambda problem: "the LMS says so"))

    assert graded.flags == ()
    assert [f.message for f in refused.flags] == [
        "The problem p cannot be graded: the LMS says so. "
        "Sparkth builds its question as text without its answers; add them in Studio: 'about three'."
    ]


def test_a_problem_the_course_writer_can_grade_is_not_flagged() -> None:
    data, elements = _create_numerical_data("42")

    assert _get_report(data, *elements).flags == ()


@pytest.mark.parametrize("tolerance", ["0.5", "2 %", "5%"])
def test_a_numerical_tolerance_that_is_a_number_or_a_percentage_is_not_flagged(tolerance: str) -> None:
    data, elements = _create_numerical_data("42")
    component = data["sections"][0]["subsections"][0]["units"][0]["components"][-1]
    component["problem"]["tolerance"] = {"value": tolerance, "source": create_reference_data("12.9")}

    assert _get_report(data, *elements, create_element("12.9", f"Within {tolerance}.")).flags == ()


def test_a_problem_kind_the_writer_cannot_create_still_leaves_out_its_component() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())
    kinds = _ALL_KINDS - {ProblemKind.SINGLE_SELECT}

    report = _get_report(data, *create_problem_elements(), kinds=kinds)

    assert [(f.kind, f.node_key, f.kept_node_key) for f in report.flags if f.node_key] == [
        (FlagKind.UNSUPPORTED, "problem-1", None)
    ]


@pytest.mark.parametrize("answer", ["42", " -3.5 ", "1e3", "[1, 5]", "(0.5,2)"])
def test_a_numerical_answer_that_is_a_number_or_a_range_is_not_flagged(answer: str) -> None:
    data, elements = _create_numerical_data(answer)

    assert _get_report(data, *elements).flags == ()


def _create_drag_data(with_image: bool) -> tuple[dict[str, Any], list[StoryboardElement]]:
    data = create_outline_data()
    stem = [create_reference_data("12.7")] + ([create_reference_data("12.10")] if with_image else [])
    problem = {
        "kind": "drag_and_drop",
        "stem": stem,
        "zones": [{"key": "z", "title": create_reference_data("12.8")}],
        "items": [{"text": create_reference_data("12.9"), "zone_keys": ["z"]}],
    }
    _use_problem(data, {"key": "p", "type": "problem", "problem": problem})
    elements = [create_element("12.7", "Sort."), create_element("12.8", "Gas"), create_element("12.9", "Oxygen")]
    if with_image:
        elements.insert(1, create_element("12.10", kind=ElementKind.IMAGE, alt_text="Leaf"))
    return data, elements


def test_a_drag_and_drop_problem_with_an_image_is_flagged_unsupported() -> None:
    data, elements = _create_drag_data(with_image=True)

    report = _get_report(data, *elements)

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.UNSUPPORTED, "p")]
    assert report.flags[0].message == (
        "Images in the drag and drop problem p are not supported yet: Sparkth leaves it out."
    )
    assert report.errors == ()


def test_a_drag_and_drop_problem_without_an_image_is_not_flagged() -> None:
    data, elements = _create_drag_data(with_image=False)

    assert _get_report(data, *elements) == FidelityReport((), ())


def test_an_image_in_a_select_problem_is_not_flagged() -> None:
    data = create_outline_data()
    component = create_problem_data()
    component["problem"]["stem"].append(create_reference_data("12.16"))
    _use_problem(data, component)
    image = create_element("12.16", kind=ElementKind.IMAGE)

    elements = create_problem_elements()
    elements.insert(1, image)

    assert _get_report(data, *elements).flags == ()


# --- videos --------------------------------------------------------------------------------------------------------


def _with_video() -> dict[str, Any]:
    data = create_outline_data()
    get_first_unit(data)["components"].append(
        {"key": "video-1", "type": "video", "video": create_reference_data("12.7")}
    )
    return data


_DRIVE_VIDEO = "https://drive.google.com/file/d/abc/view"


def _get_video_flags(element: StoryboardElement) -> list[tuple[FlagKind, FlagSeverity, str | None, str | None, str]]:
    report = _get_report(_with_video(), element)
    return [(f.kind, f.severity, f.node_key, f.kept_node_key, f.message) for f in report.flags]


def test_a_video_component_with_a_youtube_link_is_not_flagged() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://youtu.be/abc123")

    assert _get_video_flags(video) == []


def test_a_video_that_is_not_on_youtube_is_kept_and_flagged_for_review() -> None:
    video = create_element(
        "12.7", f"Video Link: {_DRIVE_VIDEO}", runs=(TextRun(f"Video Link: {_DRIVE_VIDEO}", link=_DRIVE_VIDEO),)
    )

    assert _get_video_flags(video) == [
        (
            FlagKind.UNSUPPORTED,
            FlagSeverity.REVIEW_LATER,
            None,
            "video-1",
            f"The video Video Link: {_DRIVE_VIDEO} is not a YouTube video: Sparkth embeds a placeholder YouTube video "
            f"in its place. Replace it in Studio with {_DRIVE_VIDEO}.",
        )
    ]


def test_a_video_link_element_that_is_not_on_youtube_is_kept_and_flagged() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")

    assert _get_video_flags(video) == [
        (
            FlagKind.UNSUPPORTED,
            FlagSeverity.REVIEW_LATER,
            None,
            "video-1",
            "The video Watch is not a YouTube video: Sparkth embeds a placeholder YouTube video in its place. "
            "Replace it in Studio with https://vimeo.com/123.",
        )
    ]


def test_a_video_component_that_points_at_a_paragraph_without_a_link_is_inserted_as_its_text() -> None:
    """The flag says what is built: there is no link to insert."""
    flags = _get_video_flags(create_element("12.7", "Just text"))

    assert [(node_key, kept_key, message) for _, _, node_key, kept_key, message in flags] == [
        (
            None,
            "video-1",
            "The video Just text is not a YouTube video and has no web link: Sparkth inserts its text, as written.",
        )
    ]


def test_a_video_link_element_that_is_not_a_web_link_is_inserted_as_its_text() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="ftp://example.com/v.mp4")

    kept = [(kept_key, message) for _, _, _, kept_key, message in _get_video_flags(video) if kept_key is not None]
    assert [message for _, message in kept] == [
        "The video Watch is not a YouTube video and has no web link: Sparkth inserts its text, as written."
    ]


def test_a_video_component_that_points_at_a_paragraph_with_a_youtube_link_embeds_it_with_no_flag() -> None:
    paragraph = create_element("12.7", runs=(TextRun("Watch", link="https://youtu.be/abc123"),))

    assert [(f.node_key, f.kept_node_key) for f in _get_report(_with_video(), paragraph).flags] == []


def test_a_video_that_the_agent_leaves_out_is_not_also_flagged_as_kept() -> None:
    data = _with_video()
    data["flags"] = [{"kind": "unsupported", "message": "Left out.", "node_key": "video-1"}]
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")

    assert _get_report(data, video).flags == ()


def test_a_video_whose_text_the_lms_cannot_store_is_not_also_flagged_as_kept() -> None:
    video = create_element("12.7", "Wa\x0ctch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")

    assert [(f.node_key, f.kept_node_key) for f in _get_report(_with_video(), video).flags] == [("video-1", None)]


def test_two_videos_with_the_same_link_are_not_a_duplicate() -> None:
    data = _with_video()
    subsection = data["sections"][0]["subsections"][0]
    second = {
        "key": "unit-2",
        "title": None,
        "placeholder_title": "Unit 2",
        "components": [{"key": "video-2", "type": "video", "video": create_reference_data("12.8")}],
    }
    subsection["units"].append(second)
    first = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url=_DRIVE_VIDEO)
    again = create_element("12.8", "Watch", ElementKind.VIDEO_LINK, url=_DRIVE_VIDEO)

    assert _get_report(data, first, again).errors == ()


def test_two_videos_citing_the_same_element_are_a_duplicate() -> None:
    """The positive control of the test above: the same setup with one element cited twice is an error."""
    data = _with_video()
    second = {
        "key": "unit-2",
        "title": None,
        "placeholder_title": "Unit 2",
        "components": [{"key": "video-2", "type": "video", "video": create_reference_data("12.7")}],
    }
    data["sections"][0]["subsections"][0]["units"].append(second)
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url=_DRIVE_VIDEO)

    assert [e for e in _get_report(data, video).errors if "12.7" in e] == [
        "Element 12.7 is placed twice: place it once, or cite the instruction that asks for reuse."
    ]


def test_a_video_link_that_is_not_a_web_link_is_flagged_as_one() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="javascript:alert(1)")
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    report = _get_report(data, video)

    assert [(f.kind, f.node_key, f.message) for f in report.flags] == [
        (
            FlagKind.UNSUPPORTED,
            None,
            "The link 'Watch' of element 12.7 is not a web link: Sparkth keeps its text only",
        )
    ]


def test_a_video_link_with_a_web_address_placed_in_text_is_not_flagged() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, video).flags == ()


# --- numbering ----------------------------------------------------------------------------------------------------


def _create_numbered_item(element_id: str, ordered: bool = True) -> StoryboardElement:
    return create_element(element_id, f"Step {element_id}", ElementKind.LIST_ITEM, level=0, ordered=ordered)


def test_a_numbered_heading_or_list_item_is_not_flagged() -> None:
    """FC1: Sparkth does not keep numbers, so the check does not warn about them."""
    heading = create_element("12.7", "Intro", ElementKind.HEADING, level=3, ordered=True)
    elements = [heading, _create_numbered_item("12.8"), _create_numbered_item("12.9")]
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data("12.7"), create_reference_data("12.8")]
    get_first_unit(data)["components"].append(_create_text_data("text-2", create_reference_data("12.9")))

    assert _get_report(data, *elements) == FidelityReport((), ())


# --- rule 12: dates ------------------------------------------------------------------------------------------------


def test_a_date_without_a_time_zone_is_flagged_ambiguous() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"

    report = _get_report(data)

    assert len(report.flags) == 1
    flag = report.flags[0]
    assert (flag.kind, flag.node_key) == (FlagKind.AMBIGUOUS, None)
    assert flag.message == "Date without a time zone: Week 1 starts on 1 March 2026 at 00:00 UTC."
    assert [r.element_id for r in flag.references] == ["12.6"]


def test_a_date_without_a_time_zone_is_flagged_for_review_with_the_value_set_in_the_authors_zone() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"
    data["author_time_zone"] = "Asia/Karachi"

    report = _get_report(data)

    assert len(report.flags) == 1
    flag = report.flags[0]
    assert (flag.kind, flag.severity, flag.node_key) == (FlagKind.AMBIGUOUS, FlagSeverity.REVIEW_LATER, None)
    assert flag.message == (
        "Date without a time zone, set as 1 Mar 2026 00:00, Asia/Karachi time: "
        "Week 1 starts on 1 March 2026 at 00:00 UTC."
    )
    assert [r.element_id for r in flag.references] == ["12.6"]


_DATE_FLAG_PREFIX = "Date without a time or a time zone, set as"


@pytest.mark.parametrize(
    ("setting", "shown"),
    [
        ("section.start", "6 Jul 2026 00:00"),
        ("subsection.start", "6 Jul 2026 00:00"),
        ("subsection.due", "6 Jul 2026 23:59"),
        ("course.start", "6 Jul 2026 00:00"),
        ("course.end", "6 Jul 2026 23:59"),
        ("course.enrollment_start", "6 Jul 2026 00:00"),
        ("course.enrollment_end", "6 Jul 2026 23:59"),
    ],
)
def test_a_date_without_a_time_is_flagged_with_the_time_sparkth_sets_for_its_setting(setting: str, shown: str) -> None:
    data = create_outline_data()
    del data["sections"][0]["start"]
    _set_date(data, setting, "2026-07-06")
    data["author_time_zone"] = "Asia/Karachi"
    storyboard = _create_storyboard_dating("Week 1 starts on 6 July 2026 at 00:00 UTC.")

    report = _get_report(data, storyboards=[storyboard])

    assert [f.message for f in report.flags] == [
        f"{_DATE_FLAG_PREFIX} {shown}, Asia/Karachi time: Week 1 starts on 6 July 2026 at 00:00 UTC."
    ]


def test_a_date_without_a_time_or_a_time_zone_is_flagged_without_a_value_when_the_zone_is_not_known() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01"
    data["author_time_zone"] = "Mars/Olympus"

    assert [f.message for f in _get_report(data).flags] == [
        "Date without a time or a time zone: Week 1 starts on 1 March 2026 at 00:00 UTC."
    ]


def test_a_flagged_date_in_a_skipped_hour_shows_the_time_it_is_set_at() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-08T02:30:00"
    data["author_time_zone"] = "America/New_York"
    storyboard = _create_storyboard_dating("Starts on 8 March 2026 at 2:30 AM.")

    flags = _get_report(data, storyboards=[storyboard]).flags

    assert [f.message for f in flags] == [
        "Date without a time zone, set as 8 Mar 2026 03:30, America/New_York time: Starts on 8 March 2026 at 2:30 AM."
    ]


def test_a_flagged_date_in_a_repeated_hour_shows_its_first_occurrence() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-11-01T01:30:00"
    data["author_time_zone"] = "America/New_York"
    storyboard = _create_storyboard_dating("Starts on 1 November 2026 at 1:30 AM.")

    flags = _get_report(data, storyboards=[storyboard]).flags

    assert [f.message for f in flags] == [
        "Date without a time zone, set as 1 Nov 2026 01:30, America/New_York time: "
        "Starts on 1 November 2026 at 1:30 AM."
    ]


def test_a_date_with_a_time_zone_is_not_flagged_whatever_the_authors_zone() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00+05:00"
    data["author_time_zone"] = "Asia/Karachi"

    assert _get_report(data).flags == ()


def test_a_date_with_a_time_zone_is_not_flagged() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00+05:00"

    assert _get_report(data).flags == ()


# --- rule 13: placeholder titles -----------------------------------------------------------------------------------


def test_a_placeholder_title_is_flagged() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    elements = [create_element("12.7", "Unused heading", ElementKind.HEADING, level=3)]

    report = _get_report(data, *elements)
    flags = [f for f in report.flags if f.kind == FlagKind.MISSING]

    assert [(f.message, f.node_key, f.kept_node_key) for f in flags] == [
        ("No title in the storyboard for unit-1: Sparkth uses 'Unit 3'", None, "unit-1")
    ]


def test_a_placeholder_title_the_agent_already_flagged_is_not_flagged_again() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    data["flags"] = [{"kind": "missing", "message": "No unit title", "kept_node_key": "unit-1"}]

    assert _get_report(data, create_element("12.7", "x", ElementKind.HEADING, level=3)).flags == ()


def test_an_unrelated_agent_flag_on_a_placeholder_node_does_not_hide_the_title_flag() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    data["flags"] = [{"kind": "ambiguous", "message": "Something else", "kept_node_key": "unit-1"}]

    flags = _get_report(data, create_element("12.7", "x", ElementKind.HEADING, level=3)).flags

    assert [(f.message, f.kept_node_key) for f in flags] == [
        ("No title in the storyboard for unit-1: Sparkth uses 'Unit 3'", "unit-1")
    ]


def test_a_placeholder_component_the_agent_already_leaves_out_needs_no_title_flag() -> None:
    data = create_outline_data()
    get_first_component(data).update(placeholder_title="Text 1")
    data["flags"] = [{"kind": "missing", "message": "Left out", "node_key": "text-1"}]

    flags = _get_report(data).flags

    assert [f.message for f in flags if f.kind == FlagKind.MISSING and "No title" in f.message] == []


def test_a_title_from_the_storyboard_is_not_flagged() -> None:
    assert _get_report().flags == ()


def test_a_flagged_placeholder_node_stays_in_the_course() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    storyboard = create_storyboard(create_element("12.7", "x", ElementKind.HEADING, level=3))
    outline = create_outline(data)
    report = get_fidelity_report(outline, [storyboard], _create_writer())

    changes = get_section_changes(outline, 0, [storyboard], [*outline.flags, *report.flags])

    assert "unit-1" in [change.node_key for change in changes]


# --- rules 14, 15, 16: suggestions, links, unread parts -------------------------------------------------------------


def test_unaccepted_suggestions_are_flagged() -> None:
    report = _get_report(storyboards=[create_storyboard(unaccepted_suggestions=2)])

    assert [(f.kind, f.message, f.node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, "Plants has 2 unaccepted suggestions: Sparkth left them out.", None)
    ]


def test_a_storyboard_without_suggestions_is_not_flagged() -> None:
    assert _get_report(storyboards=[create_storyboard(unaccepted_suggestions=0)]).flags == ()


def _create_bad_link_paragraph(element_id: str, link: str) -> StoryboardElement:
    return create_element(element_id, runs=(TextRun("click", link=link),))


def test_a_link_that_is_not_a_web_link_is_flagged() -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    report = _get_report(data, _create_bad_link_paragraph("12.7", "javascript:alert(1)"))

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.UNSUPPORTED, None)]
    assert report.flags[0].message == (
        "The link 'click' of element 12.7 is not a web link: Sparkth keeps its text only"
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.7"]


@pytest.mark.parametrize("link", ["https://e.org", "http://e.org", "mailto:a@e.org"])
def test_a_web_link_is_not_flagged(link: str) -> None:
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    assert _get_report(data, _create_bad_link_paragraph("12.7", link)).flags == ()


def test_a_link_left_out_by_an_excerpt_is_not_flagged_as_a_bad_link() -> None:
    data = create_outline_data()
    runs = (TextRun("Read this. "), TextRun("click", link="javascript:alert(1)"))
    get_first_component(data)["content"].append({"element_id": "12.7", "excerpt": "Read this."})

    report = _get_report(data, create_element("12.7", runs=runs))

    assert report.flags == ()


def test_a_part_the_reader_could_not_read_is_flagged() -> None:
    storyboard = create_storyboard(unread_parts=("equation in 12.7", "header of page 2"))

    report = _get_report(storyboards=[storyboard])

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.UNSUPPORTED, None)] * 2
    assert "equation in 12.7" in report.flags[0].message
    assert "header of page 2" in report.flags[1].message
    assert "Plants" in report.flags[0].message


def test_a_storyboard_with_nothing_unread_has_no_unread_flag() -> None:
    assert _get_report(storyboards=[create_storyboard(unread_parts=())]).flags == ()


# --- a section, subsection or unit is never left out ----------------------------------------------------------------


def _create_left_out_container_error(kind: str, key: str) -> str:
    return (
        f"Flag 'Unclear unit.' leaves out {kind} {key}: a section, subsection or unit is never left out. "
        "Name it in kept_node_key and build it empty or with what the storyboard gives."
    )


@pytest.mark.parametrize(
    ("key", "kind"), [("section-1", "section"), ("subsection-1", "subsection"), ("unit-1", "unit")]
)
def test_a_flag_that_leaves_out_a_unit_is_an_error(key: str, kind: str) -> None:
    """FC2: no flag may leave a section, subsection or unit out of the course."""
    data = create_outline_data()
    data["flags"] = [{"kind": "unsupported", "message": "Unclear unit.", "node_key": key}]

    assert _create_left_out_container_error(kind, key) in _get_report(data).errors


def test_a_flag_that_leaves_out_a_component_is_not_an_error() -> None:
    data = create_outline_data()
    data["flags"] = [{"kind": "unsupported", "message": "Unclear unit.", "node_key": "text-1"}]

    assert _get_report(data).errors == ()


def test_a_flag_that_keeps_a_unit_is_not_an_error() -> None:
    data = create_outline_data()
    data["flags"] = [{"kind": "missing", "message": "Unclear unit.", "kept_node_key": "unit-1"}]

    assert _get_report(data).errors == ()


# --- empty units ---------------------------------------------------------------------------------------------------


def _create_empty_unit_data() -> dict[str, Any]:
    data = create_outline_data()
    get_first_unit(data)["components"] = []
    return data


def _get_empty_unit_flags(report: FidelityReport) -> list[tuple[FlagKind, FlagSeverity, str | None, str]]:
    return [
        (f.kind, f.severity, f.kept_node_key, f.message)
        for f in report.flags
        if f.message == "Unit unit-1 is empty: Sparkth builds it without content."
    ]


def test_an_empty_unit_is_flagged_for_review() -> None:
    """FC2 and FC9: the unit is built with no content, and no text is invented for it."""
    report = _get_report(_create_empty_unit_data())

    assert _get_empty_unit_flags(report) == [
        (
            FlagKind.MISSING,
            FlagSeverity.REVIEW_LATER,
            "unit-1",
            "Unit unit-1 is empty: Sparkth builds it without content.",
        )
    ]


@pytest.mark.parametrize("kind", ["missing", "ambiguous"])
def test_an_empty_unit_the_agent_flagged_is_not_flagged_again(kind: str) -> None:
    data = _create_empty_unit_data()
    data["flags"] = [{"kind": kind, "message": "Nothing to build.", "kept_node_key": "unit-1"}]

    assert _get_empty_unit_flags(_get_report(data)) == []


def test_an_empty_unit_the_agent_flagged_with_another_kind_is_still_flagged() -> None:
    data = _create_empty_unit_data()
    data["flags"] = [{"kind": "unsupported", "message": "Nothing to build.", "kept_node_key": "unit-1"}]

    assert len(_get_empty_unit_flags(_get_report(data))) == 1


def test_an_empty_unit_flagged_for_a_different_unit_is_still_flagged() -> None:
    data = _create_empty_unit_data()
    data["flags"] = [{"kind": "missing", "message": "Nothing to build.", "kept_node_key": "subsection-1"}]

    assert len(_get_empty_unit_flags(_get_report(data))) == 1


def test_a_unit_with_a_component_is_not_flagged_as_empty() -> None:
    assert _get_empty_unit_flags(_get_report()) == []


def test_a_unit_whose_only_component_the_agent_leaves_out_is_flagged_as_empty() -> None:
    data = create_outline_data()
    data["flags"] = [{"kind": "unsupported", "message": "Left out.", "node_key": "text-1"}]

    assert len(_get_empty_unit_flags(_get_report(data))) == 1


def test_a_unit_whose_only_problem_the_writer_cannot_create_is_flagged_as_empty() -> None:
    data = _create_empty_unit_data()
    _use_problem(data, create_problem_data())
    kinds = _ALL_KINDS - {ProblemKind.SINGLE_SELECT}

    assert len(_get_empty_unit_flags(_get_report(data, *create_problem_elements(), kinds=kinds))) == 1


def test_a_unit_whose_only_text_the_lms_cannot_store_is_flagged_as_empty() -> None:
    data = create_outline_data()
    get_first_component(data)["content"] = [create_reference_data("12.7")]
    report = _get_report(data, create_element("12.7", "Page\x0cbreak"))

    assert len(_get_empty_unit_flags(report)) == 1


def test_a_unit_whose_only_video_is_not_a_youtube_video_is_not_empty() -> None:
    data = _with_video()
    get_first_unit(data)["components"].pop(0)
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")

    assert _get_empty_unit_flags(_get_report(data, video)) == []


def test_a_unit_that_keeps_one_of_two_components_is_not_flagged_as_empty() -> None:
    """The positive control for the units above: one component left out, one built."""
    data = create_outline_data()
    get_first_unit(data)["components"].append(_create_text_data("text-2", create_reference_data("12.7")))
    data["flags"] = [{"kind": "unsupported", "message": "Left out.", "node_key": "text-1"}]

    assert _get_empty_unit_flags(_get_report(data, create_element("12.7", "More."))) == []


# --- every flag the check raises is reviewed later -----------------------------------------------------------------


def _create_flag_scenarios() -> list[tuple[dict[str, Any], list[StoryboardElement], frozenset[ProblemKind]]]:
    """Create one outline for each flag rule of the check: the data, the elements it adds and the writer's kinds."""
    scenarios: list[tuple[dict[str, Any], list[StoryboardElement], frozenset[ProblemKind]]] = []

    instructed = create_outline_data()
    instructed["instructions"] = [{"element_id": "12.7", "instructs": "Repeat the sentence"}]
    get_first_component(instructed)["content"].append(create_reference_data("12.5"))
    get_first_component(instructed)["instruction_id"] = "12.7"
    scenarios.append((instructed, [create_element("12.7", "Repeat the last sentence.")], _ALL_KINDS))

    reordered = create_outline_data()
    reordered["instructions"] = [{"element_id": "12.7", "instructs": "Put the B text first"}]
    get_first_unit(reordered)["components"] = [
        {"key": "text-0", "type": "text", "content": [create_reference_data("12.11")]},
        {"key": "text-1", "type": "text", "content": [create_reference_data("12.9")], "instruction_id": "12.7"},
    ]
    scenarios.append((reordered, [create_element("12.7", "Put B first."), *_create_unit_elements()], _ALL_KINDS))

    scenarios.append(
        (_with_video(), [create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://v.com/1")], _ALL_KINDS)
    )

    unstorable = create_outline_data()
    get_first_component(unstorable)["content"].append(create_reference_data("12.7"))
    scenarios.append((unstorable, [create_element("12.7", "a\x0cb")], _ALL_KINDS))

    unanswered = create_outline_data()
    _use_problem(
        unanswered,
        {"key": "p", "type": "problem", "problem": {"kind": "text_input", "stem": [create_reference_data("12.7")]}},
    )
    scenarios.append((unanswered, [create_element("12.7", "Name the gas.")], _ALL_KINDS))

    numerical, numerical_elements = _create_numerical_data("about three")
    scenarios.append((numerical, numerical_elements, _ALL_KINDS))

    unselected = create_outline_data()
    _use_problem(unselected, create_problem_data())
    scenarios.append((unselected, create_problem_elements(), _ALL_KINDS - {ProblemKind.SINGLE_SELECT}))

    dated = create_outline_data()
    dated["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"
    scenarios.append((dated, [], _ALL_KINDS))

    titled = create_outline_data()
    get_first_unit(titled).update(title=None, placeholder_title="Unit 3")
    scenarios.append((titled, [create_element("12.7", "x", ElementKind.HEADING, level=3)], _ALL_KINDS))

    linked = create_outline_data()
    get_first_component(linked)["content"].append(create_reference_data("12.7"))
    scenarios.append((linked, [_create_bad_link_paragraph("12.7", "javascript:alert(1)")], _ALL_KINDS))

    scenarios.append((_create_empty_unit_data(), [], _ALL_KINDS))
    return scenarios


def test_every_flag_the_check_raises_is_reviewed_later() -> None:
    """The check never raises a flag the course waits for: the author checks every one later."""
    reports = [_get_report(data, *elements, kinds=kinds) for data, elements, kinds in _create_flag_scenarios()]
    reports.append(_get_report(storyboards=[create_storyboard(unaccepted_suggestions=2, unread_parts=("a table",))]))

    assert all(report.flags for report in reports)
    assert {flag.severity for report in reports for flag in report.flags} == {FlagSeverity.REVIEW_LATER}


# --- coverage over every storyboard ----------------------------------------------------------------------------------


def test_coverage_covers_every_top_level_element_of_every_storyboard() -> None:
    second = Storyboard(13, "More", "rev-1", (create_element("13.1", "Placed."), create_element("13.2", "Left out.")))
    data = create_outline_data()
    data["storyboard_revisions"].append({"document_id": 13, "revision": "rev-1"})
    get_first_unit(data)["components"].append(_create_text_data("text-2", create_reference_data("13.1")))

    report = _get_report(data, storyboards=[create_storyboard(), second])

    assert report.errors == ("Element 13.2 is not placed, read as an instruction, or flagged.",)


def test_the_context_checks_every_top_level_element_of_every_storyboard() -> None:
    first = create_storyboard(create_element("12.7", "One", children=(create_element("12.8", "Nested"),)))
    second = Storyboard(13, "More", "rev-1", (create_element("13.1", "Two"),))

    context = _create_context(create_outline(), [first, second], _create_writer(), None)

    assert context.checked_elements == (*first.elements, *second.elements)
    assert "12.8" not in [element.id for element in context.checked_elements]


# --- a check scoped to a chunk -------------------------------------------------------------------------------------

_OUT_OF_CHUNK = "is not in this part of the storyboard"
_CHUNK_IDS = ["12.2", "12.3", "12.4"]


def _create_scope(extra: Sequence[StoryboardElement], own: Sequence[str], shared: Sequence[str] = ()) -> ChunkScope:
    """Create the scope of a chunk that holds the elements of the plants storyboard named in `own` and `shared`."""
    elements = {element.id: element for element in create_storyboard(*extra).elements}
    return ChunkScope(tuple(elements[i] for i in own), tuple(elements[i] for i in shared))


def _create_scoped_data(*content: Sequence[str]) -> dict[str, Any]:
    """Create outline data of the chunk that holds 12.2 to 12.4, with one text component for each list of `content`."""
    data = create_outline_data()
    get_first_unit(data)["components"] = [
        _create_text_data(f"text-{number}", *(create_reference_data(i) for i in ids))
        for number, ids in enumerate(content, 1)
    ]
    return data


def test_a_scoped_check_needs_only_the_chunks_own_elements_accounted_for() -> None:
    scoped = _get_report(_create_scoped_data([]), scope=_create_scope([], _CHUNK_IDS))
    whole = _get_report(_create_scoped_data([]))

    assert scoped == FidelityReport((), ())
    assert whole.errors == ("Element 12.5 is not placed, read as an instruction, or flagged.",)


def test_a_scoped_check_still_asks_for_an_own_element_nothing_accounts_for() -> None:
    data = _create_scoped_data([])
    del get_first_unit(data)["title"]
    get_first_unit(data)["placeholder_title"] = "Light"

    report = _get_report(data, scope=_create_scope([], _CHUNK_IDS))

    assert report.errors == ("Element 12.4 is not placed, read as an instruction, or flagged.",)


def test_a_node_placing_an_element_outside_its_chunk_is_refused() -> None:
    message = (
        "Element 12.5 is not in this part of the storyboard: place only its own elements, use a shared part only "
        "for answers, feedback, hints and explanations, or cite the instruction that asks for its reuse."
    )
    data = _create_scoped_data(["12.5"])

    refused = _get_report(data, scope=_create_scope([], _CHUNK_IDS))
    allowed = _get_report(data, scope=_create_scope([], [*_CHUNK_IDS, "12.5"]))

    assert refused.errors == (message,)
    assert allowed == FidelityReport((), ())


def test_an_out_of_chunk_placement_does_not_make_the_chunks_own_nodes_out_of_order() -> None:
    data = _create_scoped_data(["12.6"], ["12.5"])

    report = _get_report(data, scope=_create_scope([], [*_CHUNK_IDS, "12.5"]))

    assert [error for error in report.errors if "before content placed earlier" in error] == []
    assert len(report.errors) == 1
    assert _OUT_OF_CHUNK in report.errors[0]


def test_an_instruction_lets_a_node_place_an_element_of_another_part_and_it_is_flagged() -> None:
    data = _create_scoped_data(["12.5"])
    data["instructions"] = [{"element_id": "12.7", "instructs": "Reuse the sentence"}]
    get_first_component(data)["instruction_id"] = "12.7"

    report = _get_report(data, create_element("12.7", "Reuse."), scope=_create_scope([], _CHUNK_IDS))

    assert report.errors == ()
    assert [(flag.kind, flag.message, flag.kept_node_key) for flag in report.flags] == [
        (
            FlagKind.AMBIGUOUS,
            "Element 12.5 is placed outside its part of the storyboard, as instruction 12.7 asks",
            "text-1",
        )
    ]
    assert [reference.element_id for reference in report.flags[0].references] == ["12.5", "12.7"]


def test_a_problem_may_take_its_answer_and_feedback_from_a_shared_part() -> None:
    elements = create_problem_elements()
    own = [*_CHUNK_IDS, "12.7", "12.8", "12.9"]
    data = _create_scoped_data()
    get_first_unit(data)["components"] = [create_problem_data()]

    shared = _get_report(data, *elements, scope=_create_scope(elements, own, ["12.10", "12.11", "12.14", "12.15"]))
    unshared = _get_report(data, *elements, scope=_create_scope(elements, own))

    assert shared == FidelityReport((), ())
    assert len([error for error in unshared.errors if _OUT_OF_CHUNK in error]) == 4


def test_a_shared_part_is_never_placed_as_content() -> None:
    data = _create_scoped_data(["12.5"])

    shared = _get_report(data, scope=_create_scope([], _CHUNK_IDS, ["12.5"]))
    own = _get_report(data, scope=_create_scope([], [*_CHUNK_IDS, "12.5"]))

    assert len(shared.errors) == 1
    assert "Element 12.5 " + _OUT_OF_CHUNK in shared.errors[0]
    assert own == FidelityReport((), ())


def test_the_course_settings_may_place_text_outside_the_chunk() -> None:
    data = _create_scoped_data([])
    data["settings"]["overview"] = [create_reference_data("12.5")]
    scope = _create_scope([], _CHUNK_IDS)

    settings = _get_report(data, scope=scope)
    node = _get_report(_create_scoped_data(["12.5"]), scope=scope)

    assert settings == FidelityReport((), ())
    assert len(node.errors) == 1
    assert _OUT_OF_CHUNK in node.errors[0]


def _create_data_citing_an_excerpt(element_id: str, excerpt: str) -> dict[str, Any]:
    """Create scoped outline data whose course effort cites only `excerpt` of an element."""
    data = _create_scoped_data([])
    data["settings"]["effort"] = {"value": excerpt, "source": {"element_id": element_id, "excerpt": excerpt}}
    return data


def test_a_scoped_check_leaves_the_rest_of_a_shared_element_to_the_whole_course() -> None:
    data = _create_data_citing_an_excerpt("12.5", "Plants")

    shared = _get_report(data, scope=_create_scope([], _CHUNK_IDS, ["12.5"]))
    own = _get_report(data, scope=_create_scope([], [*_CHUNK_IDS, "12.5"]))
    whole = _get_report(data)

    assert shared == FidelityReport((), ())
    assert own.errors == ("Part 'make glucose.' of element 12.5 is not placed, read as an instruction, or flagged.",)
    assert whole.errors == own.errors


def test_a_scoped_check_leaves_the_links_of_an_element_of_another_part_to_the_whole_course() -> None:
    link_paragraph = _create_link_paragraph("12.7")
    data = _create_scoped_data([])
    data["settings"]["overview"] = [{"element_id": "12.7", "excerpt": "Read the"}]
    dropped_link = "The link 'guide' of element 12.7 is left out."

    elsewhere = _get_report(data, link_paragraph, scope=_create_scope([link_paragraph], _CHUNK_IDS))
    own = _get_report(data, link_paragraph, scope=_create_scope([link_paragraph], [*_CHUNK_IDS, "12.7"]))
    whole = _get_report(data, link_paragraph)

    assert elsewhere == FidelityReport((), ())
    assert dropped_link in own.errors
    assert dropped_link in whole.errors


def test_an_out_of_order_placement_of_the_chunks_own_elements_is_still_an_error() -> None:
    later = [create_element("12.7", "Later.")]
    data = _create_scoped_data(["12.7"], ["12.5"])

    report = _get_report(data, *later, scope=_create_scope(later, [*_CHUNK_IDS, "12.5", "12.7"]))

    assert report.errors == (
        "Node text-2 places element 12.5 before content placed earlier: keep the storyboard's order, or cite the "
        "instruction that asks for it.",
    )


def _create_second_problem_data() -> dict[str, Any]:
    """Create a select problem of 12.16 to 12.18 that takes the hint and the explanation of the first (12.14, 12.15)."""
    component = create_problem_data()
    component["key"] = "problem-2"
    problem = component["problem"]
    problem["stem"] = [create_reference_data("12.16")]
    problem["options"][0]["text"] = create_reference_data("12.17")
    problem["options"][0]["feedback"] = []
    problem["options"][1]["text"] = create_reference_data("12.18")
    problem["options"][1]["feedback"] = []
    return component


def test_a_shared_element_used_by_two_problems_is_not_a_duplicate_only_when_it_is_shared() -> None:
    elements = [*create_problem_elements(), *(create_element(f"12.{n}", "Another.") for n in (16, 17, 18))]
    data = _create_scoped_data()
    text = _create_text_data("text-1", create_reference_data("12.5"))
    get_first_unit(data)["components"] = [text, create_problem_data(), _create_second_problem_data()]
    every_id = [element.id for element in create_storyboard(*elements).elements]

    shared = _get_report(data, *elements, scope=_create_scope(elements, every_id, ["12.14", "12.15"]))
    not_shared = _get_report(data, *elements, scope=_create_scope(elements, every_id))
    whole = _get_report(data, *elements)

    assert shared == FidelityReport((), ())
    assert "Element 12.14 is placed twice" in not_shared.errors[0]
    assert len(not_shared.errors) == 2
    assert whole.errors == not_shared.errors


def test_a_shared_element_placed_as_ordered_content_twice_is_still_a_duplicate() -> None:
    data = _create_scoped_data(["12.5"], ["12.5"])
    every_id = [element.id for element in create_storyboard().elements]

    report = _get_report(data, scope=_create_scope([], every_id, ["12.5"]))

    assert "Element 12.5 is placed twice" in report.errors[0]


def test_without_a_scope_the_check_covers_every_element_as_before() -> None:
    report = _get_report(None, create_element("12.7", "Left out."))

    assert report.errors == ("Element 12.7 is not placed, read as an instruction, or flagged.",)


# --- referenced element ids ----------------------------------------------------------------------------------------


def test_the_referenced_element_ids_cover_every_citation_of_the_outline() -> None:
    data = create_outline_data()
    data["settings"]["short_description"] = [create_reference_data("12.20")]
    data["flags"] = [{"kind": "missing", "message": "No", "references": [create_reference_data("12.21")]}]
    data["instructions"] = [{"element_id": "12.22", "instructs": "x"}]
    get_first_component(data)["instruction_id"] = "12.22"
    _use_grading(data, "a", 1, "12.23")

    ids = get_referenced_element_ids(create_outline(data))

    assert ids == {"12.1", "12.2", "12.3", "12.4", "12.5", "12.6", "12.20", "12.21", "12.22", "12.23"}


def test_the_referenced_element_ids_of_an_outline_with_a_problem_include_its_parts() -> None:
    data = create_outline_data()
    _use_problem(data, create_problem_data())

    ids = get_referenced_element_ids(create_outline(data))

    assert {f"12.{n}" for n in range(7, 16)} <= ids


# --- open response -------------------------------------------------------------------------------------------------


def _get_open_response_report(
    data: dict[str, Any] | None = None, *extra: StoryboardElement, **options: Any
) -> FidelityReport:
    elements = [*create_open_response_elements(), *extra]
    return _get_report(create_open_response_outline_data() if data is None else data, *elements, **options)


def test_a_faithful_open_response_has_no_errors_and_no_flags() -> None:
    """FC2, FC5: every element of the rubric is placed or cited, and the due date has a time zone."""
    assert _get_open_response_report() == FidelityReport((), ())


def test_a_rubric_element_left_out_is_a_coverage_error() -> None:
    """FC2: the explanation of an option is storyboard text, so leaving it out is an error."""
    data = create_open_response_outline_data()
    del get_open_response_data(data)["criteria"][0]["options"][0]["explanation"]

    report = _get_open_response_report(data)

    assert report.errors == ("Element 12.14 is not placed, read as an instruction, or flagged.",)


def test_a_rubric_element_flagged_instead_of_placed_is_accounted_for() -> None:
    """FC2: the positive control of the test above: a flag that names the element accounts for it."""
    data = create_open_response_outline_data()
    del get_open_response_data(data)["criteria"][0]["options"][0]["explanation"]
    data["flags"] = [{"kind": "ambiguous", "message": "Unclear", "references": [create_reference_data("12.14")]}]

    assert _get_open_response_report(data).errors == ()


def test_a_rubric_label_excerpt_must_be_verbatim() -> None:
    """FC1: a rubric label is copied from its element, so an excerpt that is not its text is refused."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["label"] = {"element_id": "12.10", "excerpt": "Clarity!"}

    report = _get_open_response_report(data)

    assert "The excerpt of element 12.10 is not its exact text: copy it exactly." in report.errors


def test_a_rubric_label_excerpt_that_is_its_text_passes() -> None:
    """FC1: the positive control of the test above."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["label"] = {"element_id": "12.10", "excerpt": "Clarity"}

    assert _get_open_response_report(data).errors == ()


def _create_open_response_followed_by_text(*elements: StoryboardElement) -> FidelityReport:
    """Check an open response followed by a text that cites element 12.30, given the storyboard's elements in order."""
    data = create_open_response_outline_data()
    text = {"key": "text-2", "type": "text", "content": [create_reference_data("12.30")]}
    get_first_unit(data)["components"].append(text)
    return _get_report(data, *elements)


def test_a_rubric_after_the_prompt_in_another_place_is_not_out_of_order() -> None:
    """FC4: a rubric may sit anywhere in the storyboard, like an answer key, so it does not set the order."""
    elements = create_open_response_elements()
    note = create_element("12.30", "A note between the prompt and the rubric.")

    report = _create_open_response_followed_by_text(elements[0], note, *elements[1:])

    assert report.errors == ()


def test_a_text_placed_after_an_open_response_that_comes_later_in_the_storyboard_is_out_of_order() -> None:
    """FC4: the positive control of the test above: the prompt of the open response is ordered."""
    elements = create_open_response_elements()
    note = create_element("12.30", "A note before the prompt.")

    report = _create_open_response_followed_by_text(note, *elements)

    assert report.errors == (_create_order_error("text-2", "12.30"),)


def _create_open_response_elements_without(*element_ids: str) -> list[StoryboardElement]:
    return [element for element in create_open_response_elements() if element.id not in element_ids]


def test_a_file_upload_without_file_types_is_flagged_for_review() -> None:
    """FC7: ORA falls back to PDF and image files, so the author is told which types are allowed."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["file_types"] = []

    report = _get_report(data, *_create_open_response_elements_without("12.9"))

    assert report.errors == ()
    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.MISSING, FlagSeverity.REVIEW_LATER, None, "open-response-1")
    ]
    assert report.flags[0].message == (
        "The open response open-response-1 names no file types: Studio allows PDF and image files until you set "
        "the types."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.7"]


def test_a_text_response_without_file_types_is_not_flagged() -> None:
    """FC7: the positive control of the test above: file types belong to a file upload."""
    data = create_open_response_outline_data()
    open_response = get_open_response_data(data)
    open_response.pop("file_types")
    open_response.pop("file_upload_response")
    open_response["text_response"] = create_cited_data("required", "12.8")

    report = _get_report(data, *_create_open_response_elements_without("12.9"))

    assert report.flags == ()


def test_an_open_response_for_a_writer_without_the_kind_leaves_out_its_component() -> None:
    """FC5: a writer that cannot build open responses gets the component left out, and no flag keeps it."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["file_types"] = []
    kinds = _ALL_KINDS - {ProblemKind.OPEN_RESPONSE}

    report = _get_report(data, *_create_open_response_elements_without("12.9"), kinds=kinds)

    assert [(f.kind, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, "open-response-1", None)
    ]
    assert report.flags[0].message == (
        "The LMS 'openedx' cannot create open_response problems: Sparkth leaves out open-response-1."
    )


def test_a_date_of_an_open_response_without_a_time_zone_is_flagged() -> None:
    """FC7, R6: the due date is left unset and the author is told, like the date of a subsection."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["submission_due"]["value"] = "2026-07-06T23:59:00"

    report = _get_open_response_report(data)

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.AMBIGUOUS, None)]
    assert report.flags[0].message.startswith("Date without a time zone")


@pytest.mark.parametrize("left_out_by", ["the agent", "the writer"])
def test_a_date_of_an_open_response_that_is_left_out_is_not_flagged(left_out_by: str) -> None:
    """FC7, S3: nothing of a left-out component is written, so the author is not told how its date is set."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["submission_due"]["value"] = "2026-07-06T23:59:00"
    kinds = _ALL_KINDS
    if left_out_by == "the agent":
        data["flags"] = [{"kind": "unsupported", "message": "Left out", "node_key": "open-response-1"}]
    else:
        kinds = _ALL_KINDS - {ProblemKind.OPEN_RESPONSE}

    report = _get_open_response_report(data, kinds=kinds)

    assert [f.kind for f in report.flags] == ([] if left_out_by == "the agent" else [FlagKind.UNSUPPORTED])
    assert all("Date without" not in f.message for f in report.flags)


def test_the_date_of_an_assessment_step_without_a_time_zone_is_flagged() -> None:
    """FC7, R29: a step's start is set at the start of its day, in the author's zone, and the flag says so."""
    data = create_open_response_outline_data()
    data["author_time_zone"] = "Asia/Karachi"
    start = create_cited_data("2026-07-01", "12.30")
    step = {"kind": "self", "source": create_reference_data("12.17"), "start": start}
    get_open_response_data(data)["steps"] = [step, {"kind": "staff", "source": create_reference_data("12.17")}]
    review = create_element("12.30", "Self review opens on 1 July 2026")

    report = _get_open_response_report(data, review)

    assert report.errors == ()
    assert [f.message for f in report.flags] == [
        "Date without a time or a time zone, set as 1 Jul 2026 00:00, Asia/Karachi time: "
        "Self review opens on 1 July 2026"
    ]


def test_the_due_date_of_an_assessment_step_without_a_time_is_set_at_the_end_of_its_day() -> None:
    """FC7, R29: the positive control of the test above: a due date is set at 23:59, not at 00:00."""
    data = create_open_response_outline_data()
    data["author_time_zone"] = "Asia/Karachi"
    due = create_cited_data("2026-07-13", "12.30")
    step = {"kind": "self", "source": create_reference_data("12.17"), "due": due}
    get_open_response_data(data)["steps"] = [step, {"kind": "staff", "source": create_reference_data("12.17")}]
    review = create_element("12.30", "Self review due 13 July 2026")

    report = _get_open_response_report(data, review)

    assert report.errors == ()
    assert [f.message for f in report.flags] == [
        "Date without a time or a time zone, set as 13 Jul 2026 23:59, Asia/Karachi time: Self review due 13 July 2026"
    ]


def _create_open_response_elements_with(replacement: StoryboardElement) -> list[StoryboardElement]:
    """Create the open response elements with the element that has the replacement's id replaced."""
    return [replacement if e.id == replacement.id else e for e in create_open_response_elements()]


def _create_linked_element(element_id: str) -> StoryboardElement:
    """Create an element whose text holds a link to the style guide."""
    runs = (TextRun("See the "), TextRun("style guide", link="https://e.org/style"), TextRun("."))
    return create_element(element_id, runs=runs)


@pytest.mark.parametrize(("element_id", "where"), [("12.11", "criterion prompt"), ("12.14", "option explanation")])
def test_a_link_in_a_rubric_text_is_flagged_as_kept_as_text_only(element_id: str, where: str) -> None:
    """FC1, FC2, F2: the rubric is plain text in the course, so a link keeps its words and loses its address."""
    elements = _create_open_response_elements_with(_create_linked_element(element_id))

    report = _get_report(create_open_response_outline_data(), *elements)

    assert report.errors == (), where
    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, FlagSeverity.REVIEW_LATER, None, "open-response-1")
    ]
    assert report.flags[0].message == (
        f"The link 'style guide' of element {element_id} is kept as text only: https://e.org/style"
    )
    assert [r.element_id for r in report.flags[0].references] == [element_id]


def test_a_link_in_the_prompt_of_an_open_response_is_not_flagged() -> None:
    """F2: the positive control of the test above: the prompt is HTML in the course, so its link is kept."""
    elements = _create_open_response_elements_with(_create_linked_element("12.7"))

    assert _get_report(create_open_response_outline_data(), *elements).flags == ()


def test_a_link_that_a_rubric_excerpt_leaves_out_is_not_flagged_as_kept_as_text() -> None:
    """F2: only a link in the placed text is kept as text; one the excerpt leaves out has its own error."""
    data = create_open_response_outline_data()
    prompt = get_open_response_data(data)["criteria"][0]["prompt"]
    prompt[0] = {"element_id": "12.11", "excerpt": "See the"}
    elements = _create_open_response_elements_with(_create_linked_element("12.11"))

    report = _get_report(data, *elements)

    assert not any("kept as text only" in f.message for f in report.flags)


def _create_split_link_element(element_id: str, link: str = "https://e.org/style") -> StoryboardElement:
    """Create an element whose one link, `style guide`, is written over a plain run and a bold run."""
    runs = (TextRun("See the "), TextRun("style ", link=link), TextRun("guide", link=link, bold=True), TextRun("."))
    return create_element(element_id, runs=runs)


def test_a_link_written_in_two_styles_is_flagged_once_with_its_whole_text() -> None:
    """L34, F8: one link is one flag, however many styled runs it is written in."""
    elements = _create_open_response_elements_with(_create_split_link_element("12.11"))

    report = _get_report(create_open_response_outline_data(), *elements)

    assert [f.message for f in report.flags] == [
        "The link 'style guide' of element 12.11 is kept as text only: https://e.org/style"
    ]


def test_two_links_with_different_addresses_are_flagged_once_each() -> None:
    """F8: the positive control of the test above: runs that do not share a link are not joined."""
    runs = (TextRun("style", link="https://e.org/style"), TextRun("guide", link="https://e.org/guide"))
    elements = _create_open_response_elements_with(create_element("12.11", runs=runs))

    report = _get_report(create_open_response_outline_data(), *elements)

    assert [f.message.split(" is kept")[0] for f in report.flags] == [
        "The link 'style' of element 12.11",
        "The link 'guide' of element 12.11",
    ]


def test_a_link_of_whitespace_alone_is_not_flagged_as_kept_as_text_only() -> None:
    """F8: there are no words to keep and no address anyone reads, so there is nothing to tell the author."""
    runs = (TextRun("See the guide."), TextRun(" ", link="https://e.org/style"))
    elements = _create_open_response_elements_with(create_element("12.11", runs=runs))

    assert _get_report(create_open_response_outline_data(), *elements).flags == ()


def test_a_link_that_is_not_a_web_link_written_in_two_styles_is_flagged_once() -> None:
    """L34, F8: the same grouping for the flag on a link that is not a web link."""
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))

    report = _get_report(data, _create_split_link_element("12.7", "javascript:alert(1)"))

    assert [f.message for f in report.flags] == [
        "The link 'style guide' of element 12.7 is not a web link: Sparkth keeps its text only"
    ]


def test_a_link_in_a_section_title_is_flagged_as_kept_as_text_only() -> None:
    """F2: every plain text of the course drops a link's address, such as a title."""
    data = create_outline_data()
    data["sections"][0]["title"] = create_reference_data("12.7")

    report = _get_report(data, _create_linked_element("12.7"))

    assert [f.message for f in report.flags] == [
        "The link 'style guide' of element 12.7 is kept as text only: https://e.org/style"
    ]


def _get_step_date_report(
    steps: list[dict[str, Any]], text: str, flagged: bool = False, **open_response: Any
) -> FidelityReport:
    """Check an open response whose steps cite the element 12.17, which holds ``text``."""
    data = create_open_response_outline_data()
    get_open_response_data(data).update({"steps": steps, **open_response})
    if flagged:
        data["flags"] = [
            {"kind": "unsupported", "message": "No staff dates", "references": [create_reference_data("12.17")]}
        ]
    return _get_report(data, *_create_open_response_elements_with(create_element("12.17", text)))


def _get_step_date_error(kind: str) -> str:
    return (
        f"Element 12.17 writes a date for the {kind} step of open-response-1: cite it as the step's start or due, "
        "or flag it as review later when ORA has no such date (a staff step)."
    )


def test_a_staff_step_whose_source_writes_a_date_is_an_error_when_nothing_flags_it() -> None:
    """FC9, F1: a staff step has no dates, so a deadline the source writes would be lost with no word to the author."""
    steps = [create_open_response_step_data("staff")]

    report = _get_step_date_report(steps, "Course staff grade the submissions by 20 July 2026.")

    assert report.errors == (_get_step_date_error("staff"),)


def test_a_staff_step_whose_source_writes_a_date_is_accounted_for_by_a_flag_naming_the_element() -> None:
    """FC9, F1: the positive control of the test above: a flag on the element tells the author about the deadline."""
    steps = [create_open_response_step_data("staff")]

    report = _get_step_date_report(steps, "Course staff grade the submissions by 20 July 2026.", flagged=True)

    assert report.errors == ()


def test_a_step_whose_source_writes_no_date_is_no_error() -> None:
    """FC9, F1: the positive control of the tests above."""
    assert _get_step_date_report([create_open_response_step_data("staff")], "Course staff grade it.").errors == ()


def test_a_peer_step_whose_source_date_is_cited_as_its_due_is_no_error() -> None:
    """F1: the positive control: a date the step carries is not lost."""
    peer = create_open_response_step_data(
        "peer",
        must_grade=create_cited_data(3, "12.17"),
        must_be_graded_by=create_cited_data(2, "12.17"),
        due=create_cited_data("2026-07-20T23:59:00+00:00", "12.17"),
    )
    text = "Peer assessment: grade 3, graded by 2, due 20 July 2026, 11:59 PM UTC."

    assert _get_step_date_report([peer, create_open_response_step_data("staff")], text).errors == ()


def test_a_peer_step_whose_source_writes_a_second_date_it_does_not_carry_is_an_error() -> None:
    """FC9, F1: one date is cited as the due, the other is lost."""
    peer = create_open_response_step_data(
        "peer",
        must_grade=create_cited_data(3, "12.17"),
        must_be_graded_by=create_cited_data(2, "12.17"),
        due=create_cited_data("2026-07-20T23:59:00+00:00", "12.17"),
    )
    text = "Peer assessment: grade 3, graded by 2, opens 10 July 2026, due 20 July 2026, 11:59 PM UTC."

    report = _get_step_date_report([peer, create_open_response_step_data("staff")], text)

    assert _get_step_date_error("peer") in report.errors


def test_a_step_source_date_that_the_submission_carries_is_no_error() -> None:
    """F1: a date cited as the submission's own is not lost, even though a step cites the same element."""
    data = create_open_response_outline_data()
    open_response = get_open_response_data(data)
    open_response["steps"] = [create_open_response_step_data("staff")]
    open_response["submission_due"] = create_cited_data("2026-07-06T23:59:00+00:00", "12.17")
    text = "Staff grade the work submitted by 6 July 2026, 11:59 PM UTC."
    elements = [create_element("12.17", text), *_create_open_response_elements_without("12.17", "12.18")]

    assert _get_report(data, *elements).errors == ()


def test_a_step_source_date_of_an_open_response_that_is_left_out_is_not_checked() -> None:
    """F1: nothing of a left-out component is written, so its dates are not lost."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["steps"] = [create_open_response_step_data("staff")]
    data["flags"] = [{"kind": "unsupported", "message": "Left out", "node_key": "open-response-1"}]
    elements = _create_open_response_elements_with(create_element("12.17", "Staff grade by 20 July 2026."))

    assert _get_report(data, *elements).errors == ()


def test_a_points_value_the_source_does_not_write_is_an_error() -> None:
    """FC7: the points of an option are cited values, so a number the element does not write is refused."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["options"][1]["points"] = create_cited_data(5, "12.16")

    assert "5 is not written in element 12.16." in _get_open_response_report(data).errors


def test_an_unmodelled_open_response_setting_flagged_with_its_element_is_accounted_for() -> None:
    """F4: a line asking for a setting the schema leaves out is flagged, and the flag accounts for its element."""
    extra = create_element("12.30", "Learners train on three sample responses first.")
    data = create_open_response_outline_data()
    flag = {
        "kind": "unsupported",
        "message": "Learner training is not set.",
        "references": [create_reference_data("12.30")],
    }
    data["flags"] = [flag]

    assert _get_open_response_report(data, extra).errors == ()


def test_an_unmodelled_open_response_setting_that_nothing_accounts_for_is_an_error() -> None:
    """F4: the positive control of the test above."""
    extra = create_element("12.30", "Learners train on three sample responses first.")

    assert _get_open_response_report(None, extra).errors == (
        "Element 12.30 is not placed, read as an instruction, or flagged.",
    )


def _create_long_label_elements(criterion_label: str, option_label: str) -> list[StoryboardElement]:
    """Create the open response elements with the labels of the first criterion and its first option replaced."""
    replaced = {"12.10": criterion_label, "12.12": option_label}
    return [create_element(e.id, replaced.get(e.id, e.text)) for e in create_open_response_elements()]


_LONG_LABEL = " ".join(["analysis"] * 30)


def _get_long_label_error(where: str, noun: str) -> str:
    return (
        f"The label of {where} of the open response open-response-1 has {len(_LONG_LABEL)} characters, but ORA "
        f"allows {MAX_RUBRIC_LABEL_LENGTH}: cite a short label the storyboard writes for it, such as a heading or a "
        f"name, and place the long text as its {noun}. When the storyboard has no short form, flag it as missing "
        "with kept_node_key open-response-1 and the label's element in references: Sparkth cuts the label and "
        f"keeps the long text as its {noun}."
    )


def test_a_criterion_label_over_the_limit_is_an_error_that_asks_for_a_short_label() -> None:
    """FC1, R32: the text is never cut by the agent, so the error asks for a short form the storyboard writes."""
    report = _get_report(create_open_response_outline_data(), *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert report.errors == (_get_long_label_error("criterion 1", "prompt"),)


def test_an_option_label_over_the_limit_is_an_error_that_asks_for_a_short_label() -> None:
    report = _get_report(create_open_response_outline_data(), *_create_long_label_elements("Clarity", _LONG_LABEL))

    assert report.errors == (_get_long_label_error("option 1 of criterion 1", "explanation"),)


def test_a_label_of_the_limit_is_no_error_and_no_flag() -> None:
    """R32: the positive control of the tests above."""
    label = "a" * MAX_RUBRIC_LABEL_LENGTH

    report = _get_report(create_open_response_outline_data(), *_create_long_label_elements(label, label))

    assert report == FidelityReport((), ())


def test_a_long_text_kept_as_the_prompt_under_a_short_label_is_no_error() -> None:
    """R32: the fix the error asks for: a short label from another element, and the long text as the prompt."""
    data = create_open_response_outline_data()
    criterion = get_open_response_data(data)["criteria"][0]
    criterion["prompt"].append(create_reference_data("12.30"))
    elements = [*create_open_response_elements(), create_element("12.30", _LONG_LABEL)]

    assert _get_report(data, *elements).errors == ()


def _create_label_flag_data(element_id: str, kind: str = "missing") -> dict[str, Any]:
    """Create the data of an agent flag on the open response that names a label's element."""
    return {
        "kind": kind,
        "severity": "review_later",
        "message": "No short form",
        "references": [create_reference_data(element_id)],
        "kept_node_key": "open-response-1",
    }


def test_a_label_over_the_limit_that_the_agent_flagged_as_missing_is_flagged_once() -> None:
    """FC1, R32, S1: with no short form in the storyboard, the agent's flag is the author's one flag for the label."""
    data = create_open_response_outline_data()
    data["flags"] = [_create_label_flag_data("12.10")]

    report = _get_report(data, *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert report == FidelityReport((), ())


def test_a_label_over_the_limit_the_agent_did_not_flag_is_flagged_by_sparkth_with_the_original() -> None:
    """FC1, R32: the positive control of the test above: with no agent flag Sparkth says it cut the label."""
    report = _get_report(create_open_response_outline_data(), *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, FlagSeverity.REVIEW_LATER, None, "open-response-1")
    ]
    assert report.flags[0].message == (
        f"Sparkth cut the label of criterion 1 of the open response open-response-1 to {MAX_RUBRIC_LABEL_LENGTH} "
        f"characters, as ORA allows no more: the full label is its prompt: {_LONG_LABEL!r}."
    )
    assert [r.element_id for r in report.flags[0].references] == ["12.10"]


def test_a_flag_of_another_kind_on_the_label_does_not_excuse_it() -> None:
    """R32, S1: an unrelated flag on the same element is not the agent saying the storyboard has no short form."""
    data = create_open_response_outline_data()
    data["flags"] = [_create_label_flag_data("12.10", "ambiguous")]

    report = _get_report(data, *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert report.errors == (_get_long_label_error("criterion 1", "prompt"),)


def test_only_the_long_label_the_agent_flagged_is_left_to_the_agent() -> None:
    """R32, S1: two long labels, one flagged as missing: the other still has its error and Sparkth's flag."""
    data = create_open_response_outline_data()
    data["flags"] = [_create_label_flag_data("12.10")]

    report = _get_report(data, *_create_long_label_elements(_LONG_LABEL, _LONG_LABEL))

    assert report.errors == (_get_long_label_error("option 1 of criterion 1", "explanation"),)
    assert [f.message.startswith("Sparkth cut the label of option 1 of criterion 1") for f in report.flags] == [True]


def test_a_flag_on_another_element_does_not_excuse_a_label_over_the_limit() -> None:
    """R32: the agent's flag must name the label's own element on the same component."""
    data = create_open_response_outline_data()
    data["flags"] = [
        {
            "kind": "ambiguous",
            "message": "Not this label",
            "references": [create_reference_data("12.11")],
            "kept_node_key": "open-response-1",
        }
    ]

    report = _get_report(data, *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert report.errors == (_get_long_label_error("criterion 1", "prompt"),)


def test_a_label_over_the_limit_of_a_component_left_out_is_not_checked() -> None:
    """R32: nothing of a component a flag leaves out reaches the course, so its labels need no fix."""
    data = create_open_response_outline_data()
    data["flags"] = [{"kind": "unsupported", "message": "Left out", "node_key": "open-response-1"}]

    report = _get_report(data, *_create_long_label_elements(_LONG_LABEL, "Unclear"))

    assert report.errors == ()


def _get_blank_prompt_message(label: str) -> str:
    return (
        f"Criterion 1 of the open response open-response-1 has no prompt in the storyboard, and ORA needs one: "
        f"Sparkth uses its label {label!r} as the prompt."
    )


def test_a_criterion_with_no_prompt_is_flagged_as_using_its_label() -> None:
    """R35: the label is the prompt, and the author is told, with the label's element."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["prompt"] = []

    report = _get_report(data, *_create_open_response_elements_without("12.11"))

    assert report.errors == ()
    assert [(f.kind, f.severity, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.UNSUPPORTED, FlagSeverity.REVIEW_LATER, None, "open-response-1")
    ]
    assert report.flags[0].message == _get_blank_prompt_message("Clarity")
    assert [r.element_id for r in report.flags[0].references] == ["12.10"]


def test_a_criterion_with_a_prompt_is_not_flagged_as_using_its_label() -> None:
    """R35: the positive control of the test above."""
    assert _get_open_response_report().flags == ()


def test_a_criterion_with_no_prompt_in_a_left_out_open_response_is_not_flagged() -> None:
    """R35: nothing is written for a component a flag leaves out, so nothing is flagged for it."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["prompt"] = []
    data["flags"] = [
        {
            "kind": "unsupported",
            "message": "Left out.",
            "references": [create_reference_data("12.7")],
            "node_key": "open-response-1",
        }
    ]

    report = _get_report(data, *_create_open_response_elements_without("12.11"))

    assert _get_blank_prompt_message("Clarity") not in [f.message for f in report.flags]


def test_a_long_label_with_no_prompt_gets_only_the_cut_flag() -> None:
    """R35: the cut label already becomes the prompt, in full, under the flag that says so."""
    data = create_open_response_outline_data()
    get_open_response_data(data)["criteria"][0]["prompt"] = []

    elements = [e for e in _create_long_label_elements(_LONG_LABEL, "Unclear") if e.id != "12.11"]

    report = _get_report(data, *elements)

    assert [f.message.startswith("Sparkth cut the label of criterion 1") for f in report.flags] == [True]
