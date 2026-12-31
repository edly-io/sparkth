from collections.abc import Sequence
from typing import Any

import pytest

from sparkth.plugins.storyboard.changes import get_create_changes
from sparkth.plugins.storyboard.enums import ElementKind, FlagKind, FlagSeverity, ProblemKind
from sparkth.plugins.storyboard.fidelity import get_fidelity_report, get_referenced_element_ids
from sparkth.plugins.storyboard.lib.schemas import ElementReference, ProblemComponent, ProblemOption
from sparkth.plugins.storyboard.lib.types import FidelityReport, Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.tests.helpers import (
    create_element,
    create_outline,
    create_outline_data,
    create_problem_data,
    create_problem_elements,
    create_reference_data,
    create_storyboard,
    get_first_component,
    get_first_unit,
)

_ALL_KINDS = frozenset(ProblemKind)


def _get_report(
    data: dict[str, Any] | None = None,
    *extra: StoryboardElement,
    storyboards: Sequence[Storyboard] | None = None,
    kinds: frozenset[ProblemKind] = _ALL_KINDS,
) -> FidelityReport:
    outline = create_outline(data)
    return get_fidelity_report(outline, [create_storyboard(*extra)] if storyboards is None else storyboards, kinds)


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

    get_fidelity_report(outline, [create_storyboard()], _ALL_KINDS)

    assert outline.model_dump() == before


# --- rule 1: revisions ---------------------------------------------------------------------------------------------


def test_a_storyboard_read_at_another_revision_is_an_error() -> None:
    data = create_outline_data()
    data["storyboard_revisions"][0]["revision"] = "rev-0"

    assert _get_report(data).errors == ("Read the storyboards again: document 12 is now at another revision.",)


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


def test_a_cited_date_whose_year_and_day_the_source_writes_passes() -> None:
    assert _get_report().errors == ()  # the section starts on 1 March 2026, written in 12.6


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

    report = get_fidelity_report(outline, [create_storyboard(*create_problem_elements())], _ALL_KINDS)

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


def test_a_vertical_tab_is_fine_in_content_but_not_in_a_title() -> None:
    soft_break = create_element("12.7", runs=(TextRun("a\x0bb"),))
    data = create_outline_data()
    get_first_component(data)["content"].append(create_reference_data("12.7"))
    assert _get_unstorable_flags(data, soft_break) == []

    title = create_element("12.8", runs=(TextRun("a\x0bb"),), kind=ElementKind.HEADING, level=3)
    get_first_unit(data)["title"] = create_reference_data("12.8")
    data["sections"][0]["subsections"][0]["units"][0]["components"][0]["content"].pop()
    flags = _get_unstorable_flags(data, soft_break, title)
    assert flags == [("unit-1", "Element 12.8 holds a character the LMS cannot store")]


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


def test_an_out_of_order_placement_without_an_instruction_is_flagged() -> None:
    data = create_outline_data()
    get_first_unit(data)["components"] = [
        {"key": "text-1", "type": "text", "content": [create_reference_data("12.11")]},
        {"key": "text-2", "type": "text", "content": [create_reference_data("12.9")]},
    ]

    report = _get_report(data, *_create_unit_elements())

    assert [(f.kind, f.message, f.node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, "Placed out of storyboard order", "text-2")
    ]


def test_an_out_of_order_placement_citing_an_instruction_passes_with_a_flag_for_the_author() -> None:
    data = create_outline_data()
    data["instructions"] = [{"element_id": "12.7", "instructs": "Put the B text first"}]
    get_first_unit(data)["components"] = [
        {"key": "text-0", "type": "text", "content": [create_reference_data("12.11")]},
        {"key": "text-1", "type": "text", "content": [create_reference_data("12.9")], "instruction_id": "12.7"},
    ]

    report = _get_report(data, create_element("12.7", "Put B first."), *_create_unit_elements())

    assert [(f.kind, f.message, f.node_key, f.kept_node_key) for f in report.flags] == [
        (FlagKind.AMBIGUOUS, "Placed out of storyboard order, as instruction 12.7 asks", None, "text-1")
    ]
    assert [r.element_id for r in report.flags[0].references] == ["12.9", "12.7"]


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


def _get_order_flags(components: list[dict[str, Any]], *extra: StoryboardElement) -> list[tuple[str | None, str]]:
    data = create_outline_data()
    get_first_unit(data)["components"] = components
    elements = extra or _create_unit_elements()
    report = _get_report(data, *elements)
    return [(f.node_key, f.message) for f in report.flags]


def _create_text_data(key: str, *references: dict[str, str]) -> dict[str, Any]:
    return {"key": key, "type": "text", "content": list(references)}


def test_a_node_that_places_its_elements_in_reverse_order_is_flagged() -> None:
    node = _create_text_data("a", *(create_reference_data(i) for i in ("12.10", "12.9", "12.8")))

    assert _get_order_flags([node]) == [("a", "Placed out of storyboard order")]


def test_a_node_that_places_its_elements_in_storyboard_order_is_not_flagged() -> None:
    node = _create_text_data("a", *(create_reference_data(i) for i in ("12.8", "12.9", "12.10")))

    assert _get_order_flags([node]) == []


def test_a_node_after_one_that_spans_several_elements_is_compared_with_its_last() -> None:
    first = _create_text_data("a", create_reference_data("12.8"), create_reference_data("12.10"))
    second = _create_text_data("b", create_reference_data("12.9"))

    assert _get_order_flags([first, second]) == [("b", "Placed out of storyboard order")]


def test_a_node_placed_late_keeps_the_furthest_point_for_the_nodes_after_it() -> None:
    nodes = [
        _create_text_data(key, create_reference_data(i)) for key, i in (("a", "12.10"), ("b", "12.8"), ("c", "12.9"))
    ]

    assert [key for key, _ in _get_order_flags(nodes)] == ["b", "c"]


def test_excerpts_of_one_element_in_reverse_order_are_flagged() -> None:
    first = _create_text_data("a", {"element_id": "12.9", "excerpt": "About"})
    second = _create_text_data("b", {"element_id": "12.9", "excerpt": "A."})
    reversed_ = _get_order_flags([second, first])
    in_order = _get_order_flags([first, second])

    assert reversed_ == [("a", "Placed out of storyboard order")]
    assert in_order == []


def test_a_problems_feedback_may_come_later_in_the_storyboard_than_the_next_node() -> None:
    data = create_outline_data()
    later = _create_text_data("later", create_reference_data("12.16"))
    get_first_unit(data)["components"] = [create_problem_data(), later]
    elements = create_problem_elements()
    elements.insert(3, create_element("12.16", "Next text."))  # the feedback 12.10 now comes after it

    assert _get_report(data, *elements).flags == ()


def test_a_problems_stem_that_comes_before_the_previous_nodes_text_is_flagged() -> None:
    data = create_outline_data()
    later = _create_text_data("earlier", create_reference_data("12.16"))
    get_first_unit(data)["components"] = [later, create_problem_data()]
    elements = [*create_problem_elements(), create_element("12.16", "Late text.")]

    flags = _get_report(data, *elements).flags

    assert [(f.node_key, f.message) for f in flags] == [("problem-1", "Placed out of storyboard order")]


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


def test_a_document_placed_before_an_earlier_attached_one_is_flagged() -> None:
    first = create_storyboard()
    second = Storyboard(13, "More", "rev-1", (create_element("13.1", "Later text."),))
    data = create_outline_data()
    data["storyboard_revisions"].append({"document_id": 13, "revision": "rev-1"})
    unit = get_first_unit(data)
    unit["components"].insert(0, {"key": "text-0", "type": "text", "content": [create_reference_data("13.1")]})

    report = _get_report(data, storyboards=[first, second])

    assert [f.node_key for f in report.flags] == ["text-1"]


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


def test_a_problem_without_a_correct_answer_is_flagged_missing() -> None:
    data = create_outline_data()
    component = create_problem_data()
    for option in component["problem"]["options"]:
        option["correct"] = False
        option.pop("correct_source", None)
    _use_problem(data, component)

    report = _get_report(data, *create_problem_elements())

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.MISSING, "problem-1")]


def test_a_text_input_problem_without_an_answer_is_flagged_missing() -> None:
    data = create_outline_data()
    _use_problem(
        data,
        {"key": "p", "type": "problem", "problem": {"kind": "text_input", "stem": [create_reference_data("12.7")]}},
    )

    report = _get_report(data, create_element("12.7", "Name the gas."))

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.MISSING, "p")]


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


def test_a_numerical_answer_that_is_not_a_number_is_flagged_ambiguous() -> None:
    data, elements = _create_numerical_data("about three")

    report = _get_report(data, *elements)

    assert [(f.kind, f.node_key) for f in report.flags] == [(FlagKind.AMBIGUOUS, "p")]
    assert "about three" in report.flags[0].message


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


def _get_video_flags(element: StoryboardElement) -> list[tuple[FlagKind, str | None, str]]:
    report = _get_report(_with_video(), element)
    return [(f.kind, f.node_key, f.message) for f in report.flags]


def test_a_video_component_with_a_youtube_link_is_not_flagged() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://youtu.be/abc123")

    assert _get_video_flags(video) == []


def test_a_video_component_with_a_video_that_is_not_youtube_is_flagged() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/123")

    assert _get_video_flags(video) == [
        (FlagKind.UNSUPPORTED, "video-1", "The video Watch is not a YouTube video: Sparkth cannot embed it")
    ]


def test_a_video_component_that_points_at_a_paragraph_is_flagged() -> None:
    flags = _get_video_flags(create_element("12.7", "Just text"))

    assert flags == [
        (FlagKind.UNSUPPORTED, "video-1", "The video Just text is not a YouTube video: Sparkth cannot embed it")
    ]


def test_a_video_component_that_points_at_a_paragraph_with_a_youtube_link_is_flagged() -> None:
    paragraph = create_element("12.7", runs=(TextRun("Watch", link="https://youtu.be/abc123"),))

    assert [(f.node_key) for f in _get_report(_with_video(), paragraph).flags] == ["video-1"]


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


def _get_numbering_flags(placed: list[str], *elements: StoryboardElement) -> list[tuple[str | None, str]]:
    data = create_outline_data()
    get_first_component(data)["content"] += [create_reference_data(i) for i in placed]
    report = _get_report(data, *elements)
    return [(f.kept_node_key, f.message) for f in report.flags]


def test_a_numbered_item_that_continues_a_list_placed_elsewhere_is_flagged() -> None:
    elements = [_create_numbered_item("12.7"), _create_numbered_item("12.8")]

    assert _get_numbering_flags(["12.8"], *elements) == [
        (
            "text-1",
            "Element 12.8 is a numbered list item that does not start its list: Sparkth cannot keep its number",
        )
    ]


def test_a_numbered_list_placed_whole_in_one_node_is_not_flagged() -> None:
    elements = [_create_numbered_item("12.7"), _create_numbered_item("12.8")]

    assert _get_numbering_flags(["12.7", "12.8"], *elements) == []


def test_the_first_item_of_a_numbered_list_is_not_flagged() -> None:
    elements = [_create_numbered_item("12.7"), _create_numbered_item("12.8")]

    assert _get_numbering_flags(["12.7"], *elements[:1]) == []


def test_a_bulleted_item_after_another_is_not_flagged() -> None:
    elements = [_create_numbered_item("12.7", ordered=False), _create_numbered_item("12.8", ordered=False)]

    assert _get_numbering_flags(["12.8"], *elements) == []


def test_a_bulleted_item_after_a_numbered_one_is_not_flagged() -> None:
    elements = [_create_numbered_item("12.7"), _create_numbered_item("12.8", ordered=False)]

    assert _get_numbering_flags(["12.8"], *elements) == []


def test_a_numbered_item_after_a_bulleted_one_starts_its_own_list() -> None:
    elements = [_create_numbered_item("12.7", ordered=False), _create_numbered_item("12.8")]

    assert _get_numbering_flags(["12.8"], *elements) == []


def test_a_numbered_heading_is_flagged() -> None:
    heading = create_element("12.7", "Intro", ElementKind.HEADING, level=3, ordered=True)

    assert _get_numbering_flags(["12.7"], heading) == [
        ("text-1", "Element 12.7 is a numbered heading: Sparkth cannot keep its number")
    ]


def test_a_heading_that_is_not_numbered_is_not_flagged() -> None:
    heading = create_element("12.7", "Intro", ElementKind.HEADING, level=3)

    assert _get_numbering_flags(["12.7"], heading) == []


# --- rule 12: dates ------------------------------------------------------------------------------------------------


def test_a_date_without_a_time_zone_is_flagged_ambiguous() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"

    report = _get_report(data)

    assert len(report.flags) == 1
    flag = report.flags[0]
    assert (flag.kind, flag.node_key) == (FlagKind.AMBIGUOUS, None)
    assert flag.message == "Date without a time zone: Week 1 starts on 1 March 2026."
    assert [r.element_id for r in flag.references] == ["12.6"]


def test_a_date_without_a_time_zone_is_flagged_for_review_with_the_authors_zone_named() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"
    data["author_time_zone"] = "Asia/Karachi"

    report = _get_report(data)

    assert len(report.flags) == 1
    flag = report.flags[0]
    assert (flag.kind, flag.severity, flag.node_key) == (FlagKind.AMBIGUOUS, FlagSeverity.REVIEW_LATER, None)
    assert flag.message == "Date without a time zone, read as Asia/Karachi time: Week 1 starts on 1 March 2026."
    assert [r.element_id for r in flag.references] == ["12.6"]


def test_a_date_is_flagged_as_having_no_zone_when_the_authors_zone_is_not_known() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"
    data["author_time_zone"] = "Mars/Olympus"

    assert [f.message for f in _get_report(data).flags] == ["Date without a time zone: Week 1 starts on 1 March 2026."]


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


def test_a_placeholder_node_the_agent_already_leaves_out_needs_no_title_flag() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    data["flags"] = [{"kind": "missing", "message": "Left out", "node_key": "unit-1"}]

    assert _get_report(data, create_element("12.7", "x", ElementKind.HEADING, level=3)).flags == ()


def test_a_title_from_the_storyboard_is_not_flagged() -> None:
    assert _get_report().flags == ()


def test_a_flagged_placeholder_node_stays_in_the_course() -> None:
    data = create_outline_data()
    get_first_unit(data).update(title=None, placeholder_title="Unit 3")
    storyboard = create_storyboard(create_element("12.7", "x", ElementKind.HEADING, level=3))
    outline = create_outline(data)
    report = get_fidelity_report(outline, [storyboard], _ALL_KINDS)

    changes = get_create_changes(outline, [storyboard], [*outline.flags, *report.flags])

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
