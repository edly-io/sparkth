"""Tests of the lines that list a course's storyboards as a map and as a list of modules."""

# This file was generated with LLM assistance.

from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import TextRun
from sparkth.plugins.storyboard.listing import get_course_map_lines, get_module_list_lines
from sparkth.plugins.storyboard.tests.helpers import create_cell, create_element, create_merged_table, create_storyboard
from sparkth.plugins.storyboard.types import ChunkRanges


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

    lines = get_course_map_lines([create_storyboard(table)])

    assert lines == [
        'Document 12 "Plants" (revision rev-1)',
        "[12.1] heading 0: Plants",
        "[12.2] heading 1: Week 1",
        "[12.3] heading 2: Leaves",
        "[12.4] heading 3: Light",
        "[12.7] table, first cell: Screen 1 Intro",
        "[12.8.h] heading 2: Screen 1",
    ]


def test_the_course_map_shows_a_heading_as_written_and_cuts_a_table_cell_text_at_80_characters() -> None:
    long_text = "word " * 30
    runs = (TextRun("Use "), TextRun("bold", bold=True))
    heading = create_element("12.7", kind=ElementKind.HEADING, runs=runs, level=1)
    table = create_element("12.8", kind=ElementKind.TABLE, children=(create_cell("12.9", 0, 0, long_text),))

    lines = get_course_map_lines([create_storyboard(heading, table)])

    assert "[12.7] heading 1: Use **bold**" in lines
    assert f"[12.8] table, first cell: {long_text[:80]}" in lines
    assert long_text[:81] not in lines[-1]


def test_the_course_map_heads_each_storyboard_with_its_own_line() -> None:
    lines = get_course_map_lines([create_storyboard(document_id=12), create_storyboard(document_id=13)])

    assert [line for line in lines if line.startswith("Document")] == [
        'Document 12 "Plants" (revision rev-1)',
        'Document 13 "Plants" (revision rev-1)',
    ]
    assert lines.index("[13.1] heading 0: Plants") > lines.index('Document 13 "Plants" (revision rev-1)')


def test_the_module_list_names_each_module_by_its_first_element() -> None:
    storyboard = create_storyboard(create_merged_table())
    elements = storyboard.elements
    ranges = ChunkRanges(chunks=(elements[:2], elements[2:6], elements[6:]), shared=())

    assert get_module_list_lines(ranges) == ["Module 1: [12.3] Leaves", "Module 2: [12.7] Header A B"]


def test_the_module_list_cuts_the_first_element_text_at_80_characters() -> None:
    first = create_element("12.3", "x" * 100)
    ranges = ChunkRanges(chunks=((create_element("12.1", "Plants"),), (first,)), shared=())

    assert get_module_list_lines(ranges) == [f"Module 1: [12.3] {'x' * 80}"]
