"""Tests of the plan check, the chunk ranges and the composition of a course outline from its parts."""

# This file was generated with LLM assistance.

from typing import Any

import pytest
from pydantic import ValidationError

from sparkth.plugins.storyboard.chunks import (
    create_course_chunks,
    create_module_check_outline,
    create_outline_with_module,
    create_outline_with_settings,
    create_plan_outline,
    create_settings_check_outline,
    get_chunk_ranges,
    get_plan_errors,
    get_settings_errors,
    get_shared_part_starts,
    get_unused_assignment_type_errors,
    get_used_grading_or_none,
)
from sparkth.plugins.storyboard.enums import ChunkKind, ElementKind, FlagKind
from sparkth.plugins.storyboard.lib.schemas import CourseOutline, CourseSettings, Instruction, StoryboardFlag
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement
from sparkth.plugins.storyboard.schemas import CoursePlan, CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.tests.helpers import (
    create_cited_data,
    create_element,
    create_flags,
    create_merged_table,
    create_outline,
    create_outline_data,
    create_plan,
    create_plan_data,
    create_reference,
    create_reference_data,
    create_storyboard,
)

TWO_MODULES_PLAN = {"modules": ["12.3", "12.5"]}


def _create_plan_of(**changes: Any) -> CoursePlan:
    """Create the plants plan with the given fields replaced."""
    return create_plan({**create_plan_data(), **changes})


def _get_ids(elements: tuple[StoryboardElement, ...]) -> list[str]:
    """Get the ids of the elements."""
    return [element.id for element in elements]


def _create_answer_key_storyboard() -> Storyboard:
    """Create the plants storyboard followed by an answer key: a heading (12.7) and a line (12.8)."""
    heading = create_element("12.7", "Answer key", ElementKind.HEADING, level=1)
    return create_storyboard(heading, create_element("12.8", "1. Carbon dioxide"))


def _create_module_outline(**changes: Any) -> ModuleOutline:
    """Create the module outline that holds the plants section `section-1`."""
    return ModuleOutline.model_validate({"section": create_outline_data()["sections"][0], **changes})


def _create_second_module_outline(**changes: Any) -> ModuleOutline:
    """Create a module outline whose section and every node under it has a key of its own, with fields replaced."""
    data = create_outline_data()
    section = data["sections"][0]
    section["key"] = "section-2"
    section["subsections"][0]["key"] = "subsection-2"
    section["subsections"][0]["units"][0]["key"] = "unit-2"
    section["subsections"][0]["units"][0]["components"][0]["key"] = "text-2"
    return ModuleOutline.model_validate({"section": section, **changes})


def _create_settings_outline(**changes: Any) -> CourseSettingsOutline:
    """Create course settings outline that keeps the plan's title."""
    return CourseSettingsOutline.model_validate({"settings": {"title": create_reference_data("12.1")}, **changes})


def test_the_storyboards_are_cut_at_each_module_start() -> None:
    storyboards = [create_storyboard()]
    plan = _create_plan_of(**TWO_MODULES_PLAN)

    chunks = create_course_chunks(plan, storyboards)
    ranges = get_chunk_ranges(chunks, get_shared_part_starts(plan, storyboards), storyboards)

    assert [_get_ids(chunk) for chunk in ranges.chunks] == [["12.1", "12.2"], ["12.3", "12.4"], ["12.5", "12.6"]]
    assert ranges.shared == ()


def test_the_chunks_are_the_course_settings_and_a_module_per_start_in_plan_order() -> None:
    chunks = create_course_chunks(_create_plan_of(**TWO_MODULES_PLAN), [create_storyboard()])

    assert [(chunk.kind, chunk.first_element_id) for chunk in chunks] == [
        (ChunkKind.COURSE_SETTINGS, None),
        (ChunkKind.MODULE, "12.3"),
        (ChunkKind.MODULE, "12.5"),
    ]


def test_a_module_named_by_an_element_inside_a_table_starts_at_the_table() -> None:
    storyboards = [create_storyboard(create_merged_table())]
    plan = _create_plan_of(modules=["12.3", "12.8.p"])

    chunks = create_course_chunks(plan, storyboards)
    ranges = get_chunk_ranges(chunks, [], storyboards)

    assert [chunk.first_element_id for chunk in chunks] == [None, "12.3", "12.7"]
    assert [_get_ids(chunk) for chunk in ranges.chunks] == [
        ["12.1", "12.2"],
        ["12.3", "12.4", "12.5", "12.6"],
        ["12.7"],
    ]


def test_a_shared_part_is_taken_out_of_the_chunks_and_listed_apart() -> None:
    storyboards = [_create_answer_key_storyboard()]
    plan = _create_plan_of(modules=["12.2"], shared_parts=["12.7"])

    chunks = create_course_chunks(plan, storyboards)
    shared_starts = get_shared_part_starts(plan, storyboards)
    ranges = get_chunk_ranges(chunks, shared_starts, storyboards)

    assert shared_starts == ["12.7"]
    assert [_get_ids(chunk) for chunk in ranges.chunks] == [["12.1"], ["12.2", "12.3", "12.4", "12.5", "12.6"]]
    assert [_get_ids(part) for part in ranges.shared] == [["12.7", "12.8"]]


def test_each_shared_part_is_its_own_group_in_reading_order_even_beside_the_front_matter() -> None:
    storyboards = [create_storyboard()]
    plan = _create_plan_of(modules=["12.5"], shared_parts=["12.4", "12.2"])

    chunks = create_course_chunks(plan, storyboards)
    ranges = get_chunk_ranges(chunks, get_shared_part_starts(plan, storyboards), storyboards)

    assert [_get_ids(chunk) for chunk in ranges.chunks] == [["12.1"], ["12.5", "12.6"]]
    assert [_get_ids(part) for part in ranges.shared] == [["12.2", "12.3"], ["12.4"]]


def test_the_shared_part_starts_are_in_reading_order() -> None:
    storyboards = [_create_answer_key_storyboard()]
    plan = _create_plan_of(shared_parts=["12.7", "12.4"])

    assert get_shared_part_starts(plan, storyboards) == ["12.4", "12.7"]


def test_every_top_level_element_is_in_one_chunk_or_shared_part() -> None:
    storyboards = [create_storyboard(), create_storyboard(document_id=13)]
    plan = _create_plan_of(modules=["12.3", "13.2"], shared_parts=["13.5"])

    chunks = create_course_chunks(plan, storyboards)
    ranges = get_chunk_ranges(chunks, get_shared_part_starts(plan, storyboards), storyboards)

    placed = [element_id for part in (*ranges.chunks, *ranges.shared) for element_id in _get_ids(part)]
    assert sorted(placed) == sorted(element.id for storyboard in storyboards for element in storyboard.elements)
    assert len(placed) == 12
    assert _get_ids(ranges.chunks[1]) == ["12.3", "12.4", "12.5", "12.6", "13.1"]
    assert [_get_ids(part) for part in ranges.shared] == [["13.5", "13.6"]]


def test_a_second_storyboard_without_a_start_continues_the_last_part() -> None:
    storyboards = [create_storyboard(), create_storyboard(document_id=13)]
    plan = _create_plan_of(modules=["12.3"])

    chunks = create_course_chunks(plan, storyboards)
    ranges = get_chunk_ranges(chunks, [], storyboards)

    assert _get_ids(ranges.chunks[1]) == [f"12.{n}" for n in range(3, 7)] + [f"13.{n}" for n in range(1, 7)]


def test_a_clean_plan_has_no_errors() -> None:
    storyboards = [_create_answer_key_storyboard(), create_storyboard(document_id=13)]
    plan = _create_plan_of(modules=["12.3", "12.5", "13.2"], shared_parts=["12.7"])

    assert get_plan_errors(plan, storyboards) == []


def test_a_start_that_is_not_in_the_storyboards_is_an_error() -> None:
    storyboards = [create_storyboard()]

    errors = get_plan_errors(_create_plan_of(modules=["12.3", "12.99"]), storyboards)

    assert errors == ["Element 12.99 does not exist."]


def test_a_shared_part_that_is_not_in_the_storyboards_is_an_error() -> None:
    errors = get_plan_errors(_create_plan_of(shared_parts=["99.1"]), [create_storyboard()])

    assert errors == ["Element 99.1 does not exist."]


def test_an_element_that_starts_two_modules_is_an_error() -> None:
    errors = get_plan_errors(_create_plan_of(modules=["12.3", "12.3"]), [create_storyboard()])

    assert errors == ["Element 12.3 starts more than one part: name it once."]


def test_an_element_that_starts_a_module_and_a_shared_part_is_an_error() -> None:
    errors = get_plan_errors(_create_plan_of(modules=["12.3"], shared_parts=["12.3"]), [create_storyboard()])

    assert errors == ["Element 12.3 starts more than one part: name it once."]


def test_two_starts_inside_one_top_level_element_are_an_error() -> None:
    storyboards = [create_storyboard(create_merged_table())]

    errors = get_plan_errors(_create_plan_of(modules=["12.8.p", "12.9.p"]), storyboards)

    assert errors == [
        "Elements 12.8.p and 12.9.p start parts inside one element, 12.7: "
        "start each part at a different top-level element."
    ]


def test_a_module_that_starts_before_the_module_above_it_is_an_error() -> None:
    errors = get_plan_errors(_create_plan_of(modules=["12.5", "12.3"]), [create_storyboard()])

    assert errors == ["Module 2 starts before module 1: list the modules in storyboard order."]


def test_modules_in_storyboard_order_across_two_documents_are_not_an_error() -> None:
    storyboards = [create_storyboard(), create_storyboard(document_id=13)]

    assert get_plan_errors(_create_plan_of(modules=["12.5", "13.2"]), storyboards) == []
    assert get_plan_errors(_create_plan_of(modules=["13.2", "12.5"]), storyboards) == [
        "Module 2 starts before module 1: list the modules in storyboard order."
    ]


def test_the_plan_outline_holds_the_plan_and_no_section() -> None:
    flags = create_flags()
    identity = {"org": "Edly", "number": "P1", "run": "1"}
    plan = _create_plan_of(flags=[flag.model_dump() for flag in flags], identity=identity)

    outline = create_plan_outline(plan, "Asia/Karachi")

    assert outline.writer == "openedx"
    assert outline.identity == plan.identity
    assert outline.storyboard_revisions == plan.storyboard_revisions
    assert outline.settings == CourseSettings(title=plan.title)
    assert outline.sections == []
    assert outline.flags == flags
    assert outline.author_time_zone == "Asia/Karachi"


def test_the_settings_keep_the_title_the_course_was_created_with() -> None:
    storyboards = [create_storyboard()]
    outline = create_plan_outline(create_plan(), None)
    changed = CourseSettingsOutline(settings=CourseSettings(title=create_reference("12.2")))

    assert get_settings_errors(outline, changed, storyboards) == [
        "Keep the course title as the whole of element 12.1: the course was created with it."
    ]
    assert get_settings_errors(outline, _create_settings_outline(), storyboards) == []


def test_a_whole_element_and_an_excerpt_with_the_same_text_are_the_same_title() -> None:
    storyboards = [create_storyboard()]
    whole = create_plan_outline(create_plan(), None)
    excerpt = create_plan_outline(_create_plan_of(title={"element_id": "12.1", "excerpt": "Plants"}), None)
    settings_with_whole = _create_settings_outline()
    settings_with_excerpt = _create_settings_outline(settings={"title": {"element_id": "12.1", "excerpt": "Plants"}})

    assert get_settings_errors(whole, settings_with_excerpt, storyboards) == []
    assert get_settings_errors(excerpt, settings_with_whole, storyboards) == []


def test_two_excerpts_that_differ_only_in_whitespace_are_the_same_title() -> None:
    storyboards = [create_storyboard()]
    outline = create_plan_outline(_create_plan_of(title={"element_id": "12.6", "excerpt": "Week 1 starts"}), None)
    settings = _create_settings_outline(settings={"title": {"element_id": "12.6", "excerpt": "Week  1\nstarts"}})

    assert get_settings_errors(outline, settings, storyboards) == []


def test_an_excerpt_of_the_same_element_with_other_text_is_another_title() -> None:
    storyboards = [create_storyboard()]
    outline = create_plan_outline(_create_plan_of(title={"element_id": "12.6", "excerpt": "Week 1 starts"}), None)
    settings = _create_settings_outline(settings={"title": {"element_id": "12.6", "excerpt": "1 March 2026"}})

    assert get_settings_errors(outline, settings, storyboards) == [
        "Keep the course title as the excerpt 'Week 1 starts' of element 12.6: the course was created with it."
    ]


def test_a_settings_title_that_is_not_in_the_storyboards_is_another_title() -> None:
    outline = create_plan_outline(create_plan(), None)
    settings = _create_settings_outline(settings={"title": create_reference_data("12.99")})

    assert get_settings_errors(outline, settings, [create_storyboard()]) == [
        "Keep the course title as the whole of element 12.1: the course was created with it."
    ]


def test_settings_replace_the_plan_settings_and_add_their_own_instructions_and_flags() -> None:
    outline = create_plan_outline(create_plan(), None)
    instruction = Instruction(element_id="12.6", instructs="Date the section.")
    settings = _create_settings_outline(
        settings={"title": create_reference_data("12.1"), "effort": create_cited_data("3 hours", "12.5")},
        instructions=[instruction.model_dump()],
        flags=[flag.model_dump() for flag in create_flags()],
    )

    composed = create_outline_with_settings(outline, settings)

    assert composed.settings == settings.settings
    assert composed.instructions == [instruction]
    assert composed.flags == create_flags()
    assert composed.sections == []


def test_a_module_is_appended_with_its_instructions_and_flags() -> None:
    outline = create_outline_with_settings(create_plan_outline(create_plan(), None), _create_settings_outline())
    instruction = Instruction(element_id="12.6", instructs="Date the section.")
    module = _create_module_outline(
        instructions=[instruction.model_dump()], flags=[flag.model_dump() for flag in create_flags()]
    )

    composed = create_outline_with_module(outline, module)

    assert composed.sections == [module.section]
    assert composed.instructions == [instruction]
    assert composed.flags == create_flags()
    assert create_outline_with_module(composed, _create_second_module_outline()).sections == [
        module.section,
        _create_second_module_outline().section,
    ]


def test_a_module_reusing_a_node_key_of_an_earlier_module_is_refused() -> None:
    """FC8: a node key written once is never built twice."""
    outline = create_plan_outline(create_plan(), None)
    composed = create_outline_with_module(outline, _create_module_outline())

    with pytest.raises(ValidationError) as raised:
        create_outline_with_module(composed, _create_module_outline())

    assert "node key 'section-1' is used twice" in str(raised.value)


def test_a_module_flag_that_names_a_node_the_outline_lacks_is_refused() -> None:
    outline = create_plan_outline(create_plan(), None)
    flag = StoryboardFlag(kind=FlagKind.MISSING, message="No date.", node_key="text-99")

    with pytest.raises(ValidationError) as raised:
        create_outline_with_module(outline, _create_module_outline(flags=[flag.model_dump()]))

    assert "text-99" in str(raised.value)


def test_a_module_graded_as_an_undefined_assignment_type_is_refused() -> None:
    data = create_outline_data()
    data["sections"][0]["subsections"][0]["graded_as"] = create_cited_data("Homework", "12.4")
    outline = create_plan_outline(create_plan(), None)

    with pytest.raises(ValidationError) as raised:
        create_outline_with_module(outline, ModuleOutline.model_validate({"section": data["sections"][0]}))

    assert "graded as 'Homework'" in str(raised.value)


def test_the_settings_check_outline_holds_only_the_settings_parts() -> None:
    outline = create_plan_outline(_create_plan_of(flags=[flag.model_dump() for flag in create_flags()]), None)
    own_flag = StoryboardFlag(kind=FlagKind.AMBIGUOUS, message="Effort?")
    settings = _create_settings_outline(flags=[own_flag.model_dump()])

    check = create_settings_check_outline(outline, settings)

    assert check.sections == []
    assert check.settings == settings.settings
    assert check.flags == [own_flag]


def test_a_module_check_outline_holds_the_settings_and_only_that_module() -> None:
    instruction = Instruction(element_id="12.6", instructs="Date the section.")
    settings = _create_settings_outline(
        instructions=[instruction.model_dump()], flags=[flag.model_dump() for flag in create_flags()]
    )
    outline = create_plan_outline(create_plan(), None)
    with_first = create_outline_with_module(create_outline_with_settings(outline, settings), _create_module_outline())
    own_flag = StoryboardFlag(kind=FlagKind.AMBIGUOUS, message="Effort?")
    second = ModuleOutline(section=_create_second_module_outline().section, flags=[own_flag])

    check = create_module_check_outline(with_first, second)

    assert check.sections == [second.section]
    assert check.settings == with_first.settings
    assert check.grading == with_first.grading
    assert check.instructions == [instruction]
    assert check.flags == [own_flag]
    assert [section.key for section in with_first.sections] == ["section-1"]


@pytest.mark.parametrize("node_field", ["node_key", "kept_node_key"])
def test_a_plan_flag_that_names_a_node_is_refused_with_what_to_change(node_field: str) -> None:
    flag = {"kind": FlagKind.MISSING, "message": "No date.", node_field: "text-1"}

    with pytest.raises(ValidationError) as raised:
        _create_plan_of(flags=[flag])

    assert "A plan flag names no node: leave node_key and kept_node_key out." in str(raised.value)


@pytest.mark.parametrize("node_field", ["node_key", "kept_node_key"])
def test_a_course_settings_flag_that_names_a_node_is_refused_with_what_to_change(node_field: str) -> None:
    flag = {"kind": FlagKind.MISSING, "message": "No date.", node_field: "text-1"}

    with pytest.raises(ValidationError) as raised:
        _create_settings_outline(flags=[flag])

    assert "A course settings flag names no node: leave node_key and kept_node_key out." in str(raised.value)


@pytest.mark.parametrize("field", ["modules", "shared_parts"])
def test_a_plan_start_with_no_element_id_is_refused(field: str) -> None:
    with pytest.raises(ValidationError) as raised:
        _create_plan_of(**{field: ["12.3", ""]})

    assert f"{field}.1" in str(raised.value)
    assert "at least 1 character" in str(raised.value)


def test_composing_keeps_every_parts_instructions_and_flags_in_order() -> None:
    plan_flag = StoryboardFlag(kind=FlagKind.MISSING, message="No end date.")
    settings_flag = StoryboardFlag(kind=FlagKind.AMBIGUOUS, message="Effort?")
    first_flag = StoryboardFlag(kind=FlagKind.MISSING, message="No module 1 date.")
    second_flag = StoryboardFlag(kind=FlagKind.AMBIGUOUS, message="Module 2 length?")
    settings_instruction = Instruction(element_id="12.5", instructs="Read the settings.")
    first_instruction = Instruction(element_id="12.6", instructs="Date module 1.")
    second_instruction = Instruction(element_id="12.4", instructs="Name module 2.")
    plan = _create_plan_of(flags=[plan_flag.model_dump()])
    settings = _create_settings_outline(
        instructions=[settings_instruction.model_dump()], flags=[settings_flag.model_dump()]
    )
    first = _create_module_outline(instructions=[first_instruction.model_dump()], flags=[first_flag.model_dump()])
    second = _create_second_module_outline(
        instructions=[second_instruction.model_dump()], flags=[second_flag.model_dump()]
    )

    composed = create_outline_with_settings(create_plan_outline(plan, None), settings)
    composed = create_outline_with_module(composed, first)
    composed = create_outline_with_module(composed, second)

    assert composed.instructions == [settings_instruction, first_instruction, second_instruction]
    assert composed.flags == [plan_flag, settings_flag, first_flag, second_flag]
    assert composed.sections == [first.section, second.section]


def _create_graded_outline(types: list[str], graded: str | None, flags: list[dict[str, Any]]) -> CourseOutline:
    """Create the plants outline with a grading policy of the given assignment types and a flag for each given.

    Each type is cited from its own element (12.5 for the first, 12.6 for the second); the subsection is graded as
    `graded` when it is not None.
    """
    data = create_outline_data()
    sources = ["12.5", "12.6"]
    data["grading"] = {
        "assignment_types": [
            {"name": create_cited_data(name, source), "weight": create_cited_data(10, f"{source}")}
            for name, source in zip(types, sources, strict=False)
        ],
        "cutoffs": [],
    }
    if graded is not None:
        data["sections"][0]["subsections"][0]["graded_as"] = create_cited_data(graded, "12.5")
    data["flags"] = flags
    return create_outline(data)


def _create_critical_flag(*element_ids: str, severity: str = "critical") -> dict[str, Any]:
    """Create the data of a flag that asks the author about the given elements."""
    return {
        "kind": "ambiguous",
        "severity": severity,
        "message": "Which subsections does Participation grade?",
        "references": [create_reference_data(element_id) for element_id in element_ids],
    }


def test_an_assignment_type_no_subsection_is_graded_as_is_an_error_naming_what_to_do() -> None:
    outline = _create_graded_outline(["Homework", "Participation"], "Homework", [])

    errors = get_unused_assignment_type_errors(outline)

    assert len(errors) == 1
    assert errors[0].startswith("Assignment type Participation grades no subsection.")
    assert errors[0] == (
        "Assignment type Participation grades no subsection. Grade a subsection as Participation only when the "
        "storyboard says that subsection is graded as Participation. Otherwise flag the grading line: raise a "
        "critical flag that cites element 12.6 and asks the author which subsections Participation grades, or a "
        "review-later flag that cites element 12.6 when Participation is not graded in the LMS, so it is left out "
        "of the policy."
    )


def test_every_assignment_type_graded_or_no_grading_is_no_error() -> None:
    graded = _create_graded_outline(["Homework", "Participation"], "Homework", [])
    both_used = _create_graded_outline(["Homework"], "Homework", [])
    no_grading = create_outline(create_outline_data())

    assert len(get_unused_assignment_type_errors(graded)) == 1  # positive control: one type is unused
    assert get_unused_assignment_type_errors(both_used) == []
    assert get_unused_assignment_type_errors(no_grading) == []


def test_a_flag_of_either_severity_on_the_grading_clears_an_unused_assignment_type() -> None:
    unused = ["Homework", "Participation"]
    asked = _create_graded_outline(unused, "Homework", [_create_critical_flag("12.6")])
    later = _create_graded_outline(unused, "Homework", [_create_critical_flag("12.6", severity="review_later")])
    elsewhere = _create_graded_outline(unused, "Homework", [_create_critical_flag("12.4")])
    unflagged = _create_graded_outline(unused, "Homework", [])

    assert get_unused_assignment_type_errors(asked) == []
    assert get_unused_assignment_type_errors(later) == []
    assert len(get_unused_assignment_type_errors(elsewhere)) == 1
    assert len(get_unused_assignment_type_errors(unflagged)) == 1


def test_the_policy_of_an_outline_leaves_out_the_assignment_types_no_subsection_uses() -> None:
    cleared = _create_graded_outline(["Homework", "Participation"], "Homework", [_create_critical_flag("12.6")])
    every_type_used = _create_graded_outline(["Homework"], "Homework", [])
    no_grading = create_outline(create_outline_data())

    policy = get_used_grading_or_none(cleared)

    assert policy is not None
    assert [(kind.name.value, kind.weight.value) for kind in policy.assignment_types] == [("Homework", 10)]
    assert cleared.grading is not None
    assert len(cleared.grading.assignment_types) == 2  # the outline itself is unchanged
    assert every_type_used.grading is not None
    assert get_used_grading_or_none(every_type_used) == every_type_used.grading  # positive control: nothing dropped
    assert get_used_grading_or_none(no_grading) is None
