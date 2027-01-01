"""Tests of the lines that list a course's storyboards as a map and as a list of modules."""

# This file was generated with LLM assistance.

from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import Storyboard, TextRun
from sparkth.plugins.storyboard.listing import get_course_map_lines, get_module_list_lines
from sparkth.plugins.storyboard.tests.helpers import create_cell, create_element, create_merged_table, create_storyboard
from sparkth.plugins.storyboard.types import ChunkRanges

# Paragraphs that end the plants storyboard's front matter, so a table after them is cut on the course map.
FRONT_MATTER_END = tuple(create_element(f"12.{index}", "Text") for index in range(50, 54))


def test_the_course_map_lists_headings_and_tables_and_no_paragraph() -> None:
    heading = create_element("12.8.h", "Screen 1", ElementKind.HEADING, level=2)
    first_cell = create_element(
        "12.8",
        kind=ElementKind.TABLE_CELL,
        children=(heading, create_element("12.8.p", "Intro")),
        row=0,
        column=0,
    )
    nested_table = create_element("12.9.t", kind=ElementKind.TABLE, children=(create_cell("12.9.c", 0, 0, "Inner"),))
    second_cell = create_element("12.9", kind=ElementKind.TABLE_CELL, children=(nested_table,), row=0, column=1)
    table = create_element("12.7", kind=ElementKind.TABLE, children=(first_cell, second_cell))

    lines = get_course_map_lines([create_storyboard(*FRONT_MATTER_END, table)])

    assert lines == [
        'Document 12 "Plants" (revision rev-1)',
        "[12.1] heading 0: Plants",
        "[12.2] heading 1: Week 1",
        "[12.3] heading 2: Leaves",
        "[12.4] heading 3: Light",
        "[12.7] table: Screen 1 Intro Inner",
        "[12.8.h] heading 2: Screen 1",
    ]


def test_the_course_map_shows_a_heading_as_written_and_cuts_a_table_text_at_80_characters() -> None:
    long_text = "word " * 30
    runs = (TextRun("Use "), TextRun("bold", bold=True))
    heading = create_element("12.7", kind=ElementKind.HEADING, runs=runs, level=1)
    table = create_element("12.8", kind=ElementKind.TABLE, children=(create_cell("12.9", 0, 0, long_text),))

    lines = get_course_map_lines([create_storyboard(*FRONT_MATTER_END, heading, table)])

    assert "[12.7] heading 1: Use **bold**" in lines
    assert f"[12.8] table: {long_text[:79]}" in lines
    assert long_text[:81] not in lines[-1]


def test_the_course_map_tells_tables_with_the_same_first_cell_apart_by_their_whole_text() -> None:
    first = create_element(
        "12.7",
        kind=ElementKind.TABLE,
        children=(create_cell("12.8", 0, 0, "Screen  ID"), create_cell("12.9", 0, 1, "M1-L1-S1")),
    )
    second = create_element(
        "12.10",
        kind=ElementKind.TABLE,
        children=(create_cell("12.11", 0, 0, "Screen ID"), create_cell("12.12", 0, 1, "M2-L1-S1")),
    )

    lines = get_course_map_lines([create_storyboard(*FRONT_MATTER_END, first, second)])

    assert "[12.7] table: Screen ID M1-L1-S1" in lines
    assert "[12.10] table: Screen ID M2-L1-S1" in lines


def test_the_course_map_lists_a_table_with_no_cell() -> None:
    lines = get_course_map_lines([create_storyboard(*FRONT_MATTER_END, create_element("12.7", kind=ElementKind.TABLE))])

    assert "[12.7] table:" in lines


def test_the_course_map_lists_the_first_element_of_a_document_with_no_heading() -> None:
    elements = (
        create_element("14.1", "Module 1: Plants " + "x" * 100),
        create_element("14.2", "Plants make glucose."),
    )

    lines = get_course_map_lines([Storyboard(14, "Unit plan", "rev-1", elements)])

    assert lines == ['Document 14 "Unit plan" (revision rev-1)', f"[14.1] paragraph: Module 1: Plants {'x' * 63}"]


def test_the_course_map_lists_the_first_element_once_when_it_is_a_heading_or_a_table() -> None:
    table = create_element("14.1", kind=ElementKind.TABLE, children=(create_cell("14.2", 0, 0, "Screen ID"),))
    tabled = Storyboard(14, "Unit plan", "rev-1", (table,))
    headed = Storyboard(15, "Unit plan", "rev-1", (create_element("15.1", "Week 1", ElementKind.HEADING, level=1),))

    lines = get_course_map_lines([tabled, headed])

    assert lines == [
        'Document 14 "Unit plan" (revision rev-1)',
        "[14.1] table",
        "  [14.2] cell row 0 column 0",
        "    [14.2.p] paragraph: Screen ID",
        'Document 15 "Unit plan" (revision rev-1)',
        "[15.1] heading 1: Week 1",
    ]


def test_the_course_map_heads_each_storyboard_with_its_own_line() -> None:
    lines = get_course_map_lines([create_storyboard(document_id=12), create_storyboard(document_id=13)])

    assert [line for line in lines if line.startswith("Document")] == [
        'Document 12 "Plants" (revision rev-1)',
        'Document 13 "Plants" (revision rev-1)',
    ]
    assert lines.index("[13.1] heading 0: Plants") > lines.index('Document 13 "Plants" (revision rev-1)')


def test_the_course_map_lists_a_front_matter_table_in_full_so_the_title_cell_has_its_id() -> None:
    """The agent cites the cell that holds the course title, never the table or the cell of its label."""
    label = create_cell("12.9", 0, 0, "Course Title")
    value = create_cell("12.11", 0, 1, "Introduction to Python")
    table = create_element("12.7", kind=ElementKind.TABLE, children=(label, value))

    lines = get_course_map_lines([create_storyboard(table)])

    assert lines[-5:] == [
        "[12.7] table",
        "  [12.9] cell row 0 column 0",
        "    [12.9.p] paragraph: Course Title",
        "  [12.11] cell row 0 column 1",
        "    [12.11.p] paragraph: Introduction to Python",
    ]


def test_the_course_map_cuts_a_table_after_the_front_matter() -> None:
    fillers = tuple(create_element(f"12.{index}", "Text") for index in range(7, 11))
    table = create_element("12.11", kind=ElementKind.TABLE, children=(create_cell("12.12", 0, 0, "Screen ID"),))

    lines = get_course_map_lines([create_storyboard(*fillers, table)])

    assert lines[-1] == "[12.11] table: Screen ID"
    assert "  [12.12] cell row 0 column 0" not in lines


def test_the_module_list_names_each_module_by_its_first_element() -> None:
    storyboard = create_storyboard(create_merged_table())
    elements = storyboard.elements
    ranges = ChunkRanges(chunks=(elements[:2], elements[2:6], elements[6:]), shared=())

    assert get_module_list_lines(ranges) == ["Module 1: [12.3] Leaves", "Module 2: [12.7] Header A B"]


def test_the_module_list_cuts_the_first_element_text_at_80_characters() -> None:
    first = create_element("12.3", "x" * 100)
    ranges = ChunkRanges(chunks=((create_element("12.1", "Plants"),), (first,)), shared=())

    assert get_module_list_lines(ranges) == [f"Module 1: [12.3] {'x' * 80}"]
