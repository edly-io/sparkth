from sparkth.plugins.storyboard.enums import ElementKind
from sparkth.plugins.storyboard.lib.types import CourseFile, Storyboard, StoryboardElement, TextRun


def test_an_elements_text_joins_its_runs() -> None:
    element = StoryboardElement("12.1", ElementKind.PARAGRAPH, runs=(TextRun("Photo"), TextRun("synthesis", bold=True)))

    assert element.text == "Photosynthesis"


def test_a_storyboard_lists_every_element_depth_first_in_reading_order() -> None:
    paragraph = StoryboardElement("12.4", ElementKind.PARAGRAPH, runs=(TextRun("Cell"),))
    cell = StoryboardElement("12.3", ElementKind.TABLE_CELL, children=(paragraph,), row=0, column=0)
    table = StoryboardElement("12.2", ElementKind.TABLE, children=(cell,))
    heading = StoryboardElement("12.1", ElementKind.HEADING, level=1)
    last = StoryboardElement("12.5", ElementKind.PARAGRAPH)
    storyboard = Storyboard(12, "Course", "rev-1", (heading, table, last))

    assert [e.id for e in storyboard.all_elements] == ["12.1", "12.2", "12.3", "12.4", "12.5"]


def test_a_course_files_placeholder_names_its_element() -> None:
    assert CourseFile("12.7", "diagram.png", "image/png", b"...").placeholder == "sparkth-file:12.7"
