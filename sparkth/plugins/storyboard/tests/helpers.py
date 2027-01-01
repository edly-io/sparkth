"""Stub storyboard readers and storyboard builders shared by the storyboard plugin's tests."""

import gc
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, cast

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.documents import create_document
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.testing import make_user
from sparkth.plugins.storyboard.change_sets import (
    create_building_course,
    create_planned_change_set,
    set_chunk_writing_or_raise,
    set_chunk_written,
)
from sparkth.plugins.storyboard.chunks import (
    create_outline_with_module,
    create_outline_with_settings,
    create_plan_outline,
)
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetKind,
    ChunkKind,
    CourseNodeKind,
    ElementKind,
    FlagKind,
    ProblemKind,
)
from sparkth.plugins.storyboard.lib.exceptions import CourseNotCreated
from sparkth.plugins.storyboard.lib.hooks import CourseWriter, StoryboardReader, register_storyboard_reader
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseIdentity,
    CourseOutline,
    ElementReference,
    ResolvedProblem,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse, Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse, StoryboardDocument
from sparkth.plugins.storyboard.schemas import CourseChunk, CoursePlan, CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.tools import (
    storyboard_create_course,
    storyboard_plan_course,
    storyboard_write_course_settings,
)
from sparkth.plugins.storyboard.types import WrittenChunk

COURSE_KEY = "course-v1:Edly+P101+2026"
COURSE_URL = "https://studio.example.com/course/course-v1:Edly+P101+2026"

TOOLS_READER_NAME = "stub-tools-docs"
TOOLS_READER_PLUGIN_NAME = "stub-tools-reader-owner"
TOOLS_READER_LABEL = "Stub Tools Docs"
EMPTY_READER_NAME = "stub-tools-empty"
TOOLS_WRITER_NAME = "stub-tools-writer"
TOOLS_WRITER_LABEL = "Stub Tools LMS"
IDENTITY = {"org": "Edly", "number": "P101", "run": "2026"}

# The colour of a yellow highlight, as Google Docs writes it.
YELLOW = "#ffff00"


def get_stub_external_id(link: str) -> str | None:
    """Get the link itself as the document's id, so every link is recognised."""
    return link


async def get_stub_title(external_id: str) -> str:
    """Get the same title for every document."""
    return "A title"


async def get_stub_storyboard(external_id: str, document_id: int) -> Storyboard:
    """Get an empty storyboard of the attached document."""
    return Storyboard(document_id, "A title", "1", ())


async def get_stub_course_file(element: StoryboardElement) -> CourseFile:
    """Get an empty image file for the element."""
    return CourseFile(element.id, "a.png", "image/png", b"")


def create_stub_reader(
    name: str,
    label: str = "A stub reader",
    get_external_id_or_none: Callable[[str], str | None] = get_stub_external_id,
    get_title: Callable[[str], Awaitable[str]] = get_stub_title,
    get_storyboard: Callable[[str, int], Awaitable[Storyboard]] = get_stub_storyboard,
    get_course_file: Callable[[StoryboardElement], Awaitable[CourseFile]] = get_stub_course_file,
) -> StoryboardReader:
    """Create a storyboard reader whose functions are stubs.

    Args:
        name: The reader's name.
        label: The label the author knows the source by.
        get_external_id_or_none: Takes a link; returns the document's id, or None when it is not recognised.
        get_title: Takes a document id; returns its title, or raises as a reader does.
        get_storyboard: Takes an external id and the attached document's id; returns the storyboard.
        get_course_file: Takes an image element; returns its file, or raises as a reader does.

    Returns:
        The stub reader.
    """
    return StoryboardReader(name, label, get_external_id_or_none, get_title, get_storyboard, get_course_file)


async def create_stub_course(identity: CourseIdentity, title: str) -> CreatedCourse:
    """Create a course in a stub LMS: the same one for every request."""
    return CreatedCourse("course-v1:X+Y+Z", "https://studio.example.com", True)


async def apply_stub_changes(
    course_key: str, changes: list[CourseChange], files: list[CourseFile]
) -> list[AppliedChange]:
    """Apply the changes in a stub LMS: none is reported."""
    return []


def get_stub_ungradable_reason_or_none(problem: ResolvedProblem) -> str | None:
    """Get no reason: the stub LMS grades every problem."""
    return None


def create_stub_course_writer(
    name: str,
    problem_kinds: frozenset[ProblemKind],
    get_ungradable_reason_or_none: Callable[[ResolvedProblem], str | None] = get_stub_ungradable_reason_or_none,
) -> CourseWriter:
    """Create a course writer whose functions are stubs.

    Args:
        name: The writer's name.
        problem_kinds: The kinds of problem the stub LMS builds.
        get_ungradable_reason_or_none: Takes a resolved problem; returns why the stub LMS cannot grade it, or None.

    Returns:
        The stub course writer.
    """
    return CourseWriter(name, problem_kinds, get_ungradable_reason_or_none, create_stub_course, apply_stub_changes)


@contextmanager
def register_stub_reader(plugin_name: str, reader: StoryboardReader) -> Iterator[StoryboardReader]:
    """Register a reader for a plugin of the given name, and let the plugin go when the block ends.

    Args:
        plugin_name: The name of the plugin that owns the reader.
        reader: The reader to register.

    Yields:
        The registered reader.
    """
    plugin = SparkthPlugin(plugin_name)
    register_storyboard_reader(plugin, reader)
    yield reader
    del plugin
    gc.collect()


def create_element(
    element_id: str,
    text: str = "",
    kind: ElementKind = ElementKind.PARAGRAPH,
    runs: tuple[TextRun, ...] | None = None,
    **fields: Any,
) -> StoryboardElement:
    """Create a storyboard element.

    Args:
        element_id: The element's id, such as `12.7`.
        text: The element's text, held in one plain run; ignored when `runs` is given.
        kind: What the element is.
        runs: The element's styled runs, when it needs more than one plain run.
        **fields: Any other field of the element, such as `level`, `children` or `url`.

    Returns:
        The element.
    """
    if runs is None:
        runs = (TextRun(text),) if text else ()
    return StoryboardElement(element_id, kind, runs, **fields)


def create_storyboard(*extra_elements: StoryboardElement, document_id: int = 12, **fields: Any) -> Storyboard:
    """Create the storyboard of the plants course, with any further elements after its own.

    It holds the course title (12.1), the titles of a section, a subsection and a unit (12.2 to 12.4), one
    paragraph of text (12.5) and the sentence that dates the section, with its time (12.6).

    Args:
        *extra_elements: The elements to put after the storyboard's own.
        document_id: The id of the attached document.
        **fields: Any other field of the storyboard, such as `unaccepted_suggestions`.

    Returns:
        The storyboard, at revision `rev-1`.
    """
    prefix = f"{document_id}."
    elements = (
        create_element(f"{prefix}1", "Plants", ElementKind.HEADING, level=0),
        create_element(f"{prefix}2", "Week 1", ElementKind.HEADING, level=1),
        create_element(f"{prefix}3", "Leaves", ElementKind.HEADING, level=2),
        create_element(f"{prefix}4", "Light", ElementKind.HEADING, level=3),
        create_element(f"{prefix}5", "Plants make glucose."),
        create_element(f"{prefix}6", "Week 1 starts on 1 March 2026 at 00:00 UTC."),
    )
    return Storyboard(document_id, "Plants", "rev-1", elements + extra_elements, **fields)


def create_outline_data(document_id: int = 12) -> dict[str, Any]:
    """Create the outline data of the plants course, which holds every storyboard element of `create_storyboard`.

    Args:
        document_id: The id of the attached document the outline cites.

    Returns:
        The data, to change and then validate with `create_outline`.
    """
    prefix = f"{document_id}."
    unit = {
        "key": "unit-1",
        "title": {"element_id": f"{prefix}4"},
        "components": [{"key": "text-1", "type": "text", "content": [{"element_id": f"{prefix}5"}]}],
    }
    subsection = {"key": "subsection-1", "title": {"element_id": f"{prefix}3"}, "units": [unit]}
    section = {
        "key": "section-1",
        "title": {"element_id": f"{prefix}2"},
        "subsections": [subsection],
        "start": {"value": "2026-03-01T00:00:00+00:00", "source": {"element_id": f"{prefix}6"}},
    }
    return {
        "writer": "openedx",
        "storyboard_revisions": [{"document_id": document_id, "revision": "rev-1"}],
        "settings": {"title": {"element_id": f"{prefix}1"}},
        "sections": [section],
    }


def create_outline(data: dict[str, Any] | None = None) -> CourseOutline:
    """Create a validated course outline.

    Args:
        data: The outline data; the plants course's when None.

    Returns:
        The outline.
    """
    return CourseOutline.model_validate(create_outline_data() if data is None else data)


def create_plan_data(document_id: int = 12) -> dict[str, Any]:
    """Create the plan data of the plants course: one module that starts at its section title.

    Args:
        document_id: The id of the attached document the plan cites.

    Returns:
        The data, to change and then validate with `create_plan`.
    """
    prefix = f"{document_id}."
    return {
        "writer": "openedx",
        "storyboard_revisions": [{"document_id": document_id, "revision": "rev-1"}],
        "title": create_reference_data(f"{prefix}1"),
        "modules": [f"{prefix}2"],
    }


def create_plan(data: dict[str, Any] | None = None) -> CoursePlan:
    """Create a validated course plan.

    Args:
        data: The plan data; the plants course's when None.

    Returns:
        The plan.
    """
    return CoursePlan.model_validate(create_plan_data() if data is None else data)


def create_chunked_elements(document_id: int = 12) -> tuple[StoryboardElement, ...]:
    """Create the elements of a plants storyboard that a course of two modules is planned from.

    The front matter is 1 and 2 (the title and the grading), module 1 is 3 to 9 and module 2 is 10 to 16; each ends
    with a question and its two choices. The answer key, 17 to 19, is the shared part: two answers and a feedback.

    Args:
        document_id: The id of the attached document.

    Returns:
        The top-level elements, in reading order.
    """
    texts = (
        ("Plants", ElementKind.HEADING, 0),
        ("Homework is 80% of the grade and Participation is 20%. Pass starts at 50%.", ElementKind.PARAGRAPH, None),
        ("Week 1", ElementKind.HEADING, 1),
        ("Leaves", ElementKind.HEADING, 2),
        ("Light", ElementKind.HEADING, 3),
        ("Plants make glucose.", ElementKind.PARAGRAPH, None),
        ("Which gas do plants take in?", ElementKind.PARAGRAPH, None),
        ("Carbon dioxide", ElementKind.PARAGRAPH, None),
        ("Oxygen", ElementKind.PARAGRAPH, None),
        ("Week 2", ElementKind.HEADING, 1),
        ("Roots", ElementKind.HEADING, 2),
        ("Water", ElementKind.HEADING, 3),
        ("Roots absorb water.", ElementKind.PARAGRAPH, None),
        ("What do roots take in?", ElementKind.PARAGRAPH, None),
        ("Water", ElementKind.PARAGRAPH, None),
        ("Light", ElementKind.PARAGRAPH, None),
        ("1. Carbon dioxide", ElementKind.PARAGRAPH, None),
        ("2. Water", ElementKind.PARAGRAPH, None),
        ("Well done.", ElementKind.PARAGRAPH, None),
    )
    return tuple(
        create_element(f"{document_id}.{number}", text, kind, level=level)
        for number, (text, kind, level) in enumerate(texts, start=1)
    )


def create_settings_outline_data(document_id: int = 12) -> dict[str, Any]:
    """Create the data of the course settings of the chunked plants course: its title, description and grading.

    The grading gives one assignment type, Homework; the front matter also names Participation.

    Args:
        document_id: The id of the attached document the settings cite.

    Returns:
        The data, to change and then validate as a `CourseSettingsOutline`; it cites the elements 1 and 2.
    """
    prefix = f"{document_id}."
    return {
        "settings": {
            "title": create_reference_data(f"{prefix}1"),
            "short_description": [create_reference_data(f"{prefix}2")],
        },
        "grading": {
            "assignment_types": [
                {"name": create_cited_data("Homework", f"{prefix}2"), "weight": create_cited_data(80, f"{prefix}2")}
            ],
            "cutoffs": [
                {"label": create_cited_data("Pass", f"{prefix}2"), "minimum": create_cited_data(50, f"{prefix}2")}
            ],
        },
    }


def create_module_data(document_id: int = 12, number: int = 1) -> dict[str, Any]:
    """Create the data of a module of the chunked plants course: a section with a text and a single select problem.

    The problem marks its correct choice from a line of the answer key and takes its feedback from the key's last
    line, so both modules cite that line. Module 1's subsection is graded as Homework.

    Args:
        document_id: The id of the attached document the module cites.
        number: The module, 1 or 2.

    Returns:
        The data, to change and then validate as a `ModuleOutline`; it cites the elements of the module and the key.
    """
    prefix = f"{document_id}."
    first = 3 + 7 * (number - 1)
    cite = [create_reference_data(f"{prefix}{first + offset}") for offset in range(7)]
    right = {
        "text": cite[5],
        "correct": True,
        "correct_source": create_reference_data(f"{prefix}{16 + number}"),
        "feedback": [create_reference_data(f"{prefix}19")],
    }
    problem = {
        "key": f"problem-{number}",
        "type": "problem",
        "problem": {
            "kind": "single_select",
            "stem": [cite[4]],
            "options": [right, {"text": cite[6], "correct": False}],
        },
    }
    unit = {
        "key": f"unit-{number}",
        "title": cite[2],
        "components": [{"key": f"text-{number}", "type": "text", "content": [cite[3]]}, problem],
    }
    subsection: dict[str, Any] = {"key": f"subsection-{number}", "title": cite[1], "units": [unit]}
    if number == 1:
        subsection["graded_as"] = create_cited_data("Homework", f"{prefix}2")
    return {"section": {"key": f"section-{number}", "title": cite[0], "subsections": [subsection]}}


def get_first_unit(data: dict[str, Any]) -> dict[str, Any]:
    """Get the first unit of the first subsection of outline data, so a test can change it in place.

    Args:
        data: The outline data.

    Returns:
        The unit's data.
    """
    unit: dict[str, Any] = data["sections"][0]["subsections"][0]["units"][0]
    return unit


def get_first_component(data: dict[str, Any]) -> dict[str, Any]:
    """Get the first component of the first unit of outline data, so a test can change it in place.

    Args:
        data: The outline data.

    Returns:
        The component's data.
    """
    component: dict[str, Any] = get_first_unit(data)["components"][0]
    return component


def create_reference_data(element_id: str) -> dict[str, str]:
    """Create the data of a reference to a whole element.

    Args:
        element_id: The element's id, such as `12.7`.

    Returns:
        The reference's data.
    """
    return {"element_id": element_id}


def create_problem_elements() -> list[StoryboardElement]:
    """Create the elements 12.7 to 12.15 that the problem of `create_problem_data` is made of.

    Returns:
        The elements, to put after the storyboard's own.
    """
    return [
        create_element("12.7", "Which gas do plants take in?"),
        create_element("12.8", "Carbon dioxide"),
        create_element("12.9", "Oxygen"),
        create_element("12.10", "Right!"),
        create_element("12.11", "Think again."),
        create_element("12.12", "Worth 2 points."),
        create_element("12.13", "3 tries."),
        create_element("12.14", "Look at the leaf."),
        create_element("12.15", "It is the raw material."),
    ]


def create_problem_data() -> dict[str, Any]:
    """Create the data of a single select problem component with two options, a hint and an explanation.

    Returns:
        The component's data, which cites the elements 12.7 to 12.15.
    """
    return {
        "key": "problem-1",
        "type": "problem",
        "problem": {
            "kind": "single_select",
            "stem": [create_reference_data("12.7")],
            "options": [
                {
                    "text": create_reference_data("12.8"),
                    "correct": True,
                    "correct_source": create_reference_data("12.10"),
                    "feedback": [create_reference_data("12.10")],
                },
                {
                    "text": create_reference_data("12.9"),
                    "correct": False,
                    "feedback": [create_reference_data("12.11")],
                },
            ],
            "hints": [create_reference_data("12.14")],
            "explanation": [create_reference_data("12.15")],
            "weight": {"value": 2, "source": create_reference_data("12.12")},
            "attempts": {"value": 3, "source": create_reference_data("12.13")},
            "show_answer": {"value": "after_attempt", "source": create_reference_data("12.13")},
        },
    }


def create_cited_data(value: Any, element_id: str = "12.4") -> dict[str, Any]:
    """Create the data of a cited value.

    Args:
        value: The value.
        element_id: The id of the element that states it.

    Returns:
        The data, with the value and a reference to the element.
    """
    return {"value": value, "source": create_reference_data(element_id)}


def create_open_response_elements() -> list[StoryboardElement]:
    """Create the elements 12.7 to 12.18 that the shared open response problem cites.

    Returns:
        The elements, to put after the storyboard's own.
    """
    return [
        create_element("12.7", "Submit your analysis notebook."),
        create_element("12.8", "Learners must upload a file."),
        create_element("12.9", "Accepted file types: .ipynb or .pdf."),
        create_element("12.10", "Clarity"),
        create_element("12.11", "Is the analysis easy to follow?"),
        create_element("12.12", "Unclear"),
        create_element("12.13", "0 points"),
        create_element("12.14", "The reader cannot follow the analysis."),
        create_element("12.15", "Clear"),
        create_element("12.16", "2 points"),
        create_element("12.17", "Course staff grade the submission."),
        create_element("12.18", "Submit by 6 July 2026, 11:59 PM UTC."),
    ]


def create_open_response_step_data(kind: str, **changes: Any) -> dict[str, Any]:
    """Create the data of an assessment step, which cites the element 12.17.

    Args:
        kind: Who assesses the response: `peer`, `self` or `staff`.
        **changes: Any field to set or replace.

    Returns:
        The step's data.
    """
    return {"kind": kind, "source": create_reference_data("12.17"), **changes}


def create_rubric_option_data(points: float = 1, **changes: Any) -> dict[str, Any]:
    """Create the data of a rubric option, which cites the elements 12.12 and 12.13.

    Args:
        points: The points the option earns.
        **changes: Any field to set or replace.

    Returns:
        The option's data.
    """
    return {"label": create_reference_data("12.12"), "points": create_cited_data(points, "12.13"), **changes}


def create_rubric_criterion_data(**changes: Any) -> dict[str, Any]:
    """Create the data of a rubric criterion of two options, which cites the elements 12.10 to 12.16.

    Args:
        **changes: Any field to set or replace.

    Returns:
        The criterion's data.
    """
    unclear = create_rubric_option_data(0, explanation=[create_reference_data("12.14")])
    clear = {"label": create_reference_data("12.15"), "points": create_cited_data(2, "12.16")}
    return {
        "label": create_reference_data("12.10"),
        "prompt": [create_reference_data("12.11")],
        "options": [unclear, clear],
        **changes,
    }


def create_open_response_data(**changes: Any) -> dict[str, Any]:
    """Create the data of a staff graded open response with a required file upload and one criterion.

    Args:
        **changes: Any field to set or replace.

    Returns:
        The open response's data, which cites the elements 12.8 and 12.10 to 12.17.
    """
    return {
        "file_upload_response": create_cited_data("required", "12.8"),
        "criteria": [create_rubric_criterion_data()],
        "steps": [create_open_response_step_data("staff")],
        **changes,
    }


def create_open_response_problem_data(**changes: Any) -> dict[str, Any]:
    """Create the data of an open response problem: a staff graded file upload of `.ipynb` and `.pdf` files.

    Args:
        **changes: Any field of the problem to set or replace.

    Returns:
        The problem's data, which cites the elements 12.7 to 12.18 and has a due date with a time zone.
    """
    open_response = create_open_response_data(
        file_types=[create_cited_data(".ipynb", "12.9"), create_cited_data(".pdf", "12.9")],
        submission_due=create_cited_data("2026-07-06T23:59:00+00:00", "12.18"),
    )
    return {
        "kind": "open_response",
        "stem": [create_reference_data("12.7")],
        "open_response": open_response,
        **changes,
    }


def create_open_response_outline_data(alone: bool = False) -> dict[str, Any]:
    """Create outline data whose first unit holds the open response component `open-response-1`.

    Args:
        alone: True to make the open response the unit's only component, False to put it after the unit's own.

    Returns:
        The outline data.
    """
    data = create_outline_data()
    unit = get_first_unit(data)
    unit["components"] = [*([] if alone else unit["components"]), create_open_response_component_data()]
    return data


def get_open_response_data(data: dict[str, Any]) -> dict[str, Any]:
    """Get the data of the open response of the component `open-response-1`, so a test can change it in place.

    Args:
        data: The outline data.

    Returns:
        The open response's data.
    """
    component = next(c for c in get_first_unit(data)["components"] if c["key"] == "open-response-1")
    open_response: dict[str, Any] = component["problem"]["open_response"]
    return open_response


def create_open_response_component_data() -> dict[str, Any]:
    """Create the data of the problem component `open-response-1`, which holds an open response problem.

    Returns:
        The component's data.
    """
    return {"key": "open-response-1", "type": "problem", "problem": create_open_response_problem_data()}


def create_reference(element_id: str, excerpt: str | None = None) -> ElementReference:
    """Create a reference to an element, or to an excerpt of it.

    Args:
        element_id: The element's id, such as `12.7`.
        excerpt: The part of the element's text the reference holds, or None for the whole element.

    Returns:
        The reference.
    """
    return ElementReference(element_id=element_id, excerpt=excerpt)


def create_cell(element_id: str, row: int, column: int, text: str, **fields: Any) -> StoryboardElement:
    """Create a table cell that holds one paragraph.

    Args:
        element_id: The cell's id; the paragraph's id is that followed by `.p`.
        row: The cell's row, from 0.
        column: The cell's column, from 0.
        text: The paragraph's text.
        **fields: Any other field of the cell, such as `row_span`.

    Returns:
        The cell.
    """
    paragraph = create_element(f"{element_id}.p", text)
    return create_element(
        element_id, kind=ElementKind.TABLE_CELL, children=(paragraph,), row=row, column=column, **fields
    )


def create_merged_table() -> StoryboardElement:
    """Create a table whose first row is one cell spanning both columns, above two cells of one row each."""
    cells = (
        create_cell("12.8", 0, 0, "Header", column_span=2),
        create_cell("12.9", 1, 0, "A"),
        create_cell("12.10", 1, 1, "B"),
    )
    return create_element("12.7", kind=ElementKind.TABLE, children=cells)


async def create_attached_document(
    session: AsyncSession,
    user_id: int,
    external_id: str,
    reader: str | None,
    source: str = STORYBOARD_PLUGIN_NAME,
) -> int:
    """Create a document of the user and, when a reader is named, the row that ties it to a storyboard.

    Args:
        session: The database session; it is committed.
        user_id: The document's owner.
        external_id: The storyboard's id in its source.
        reader: The reader of the storyboard row, or None for a document with no row.
        source: The document's source.

    Returns:
        The document's id.
    """
    document_id = cast(int, (await create_document(session, user_id, external_id, None, source)).id)
    if reader is not None:
        session.add(
            StoryboardDocument(user_id=user_id, document_id=document_id, reader=reader, external_id=external_id)
        )
    await session.commit()
    return document_id


def create_outline_of_two_components() -> CourseOutline:
    """Create the plants outline whose unit `u1` holds the text components `c1` and `c2`."""
    data = create_outline_data()
    unit = get_first_unit(data)
    unit["key"] = "u1"
    first = unit["components"][0]
    first["key"] = "c1"
    unit["components"].append({**first, "key": "c2"})
    cited_text = {"value": "Homework", "source": {"element_id": "12.5"}}
    cited_number = {"value": 100, "source": {"element_id": "12.5"}}
    data["grading"] = {
        "assignment_types": [{"name": cited_text, "weight": cited_number}],
        "cutoffs": [{"label": cited_text, "minimum": {**cited_number, "value": 50}}],
    }
    return create_outline(data)


def create_changes() -> list[CourseChange]:
    """Create the changes that add the unit `u1` and its components `c1` and `c2`."""
    return [
        CourseChange(action=ChangeAction.ADD, node_key="u1", kind=CourseNodeKind.UNIT),
        CourseChange(action=ChangeAction.ADD, node_key="c1", kind=CourseNodeKind.TEXT, parent_key="u1"),
        CourseChange(action=ChangeAction.ADD, node_key="c2", kind=CourseNodeKind.TEXT, parent_key="u1"),
    ]


def create_tools_plan(document_id: int, **changes: Any) -> CoursePlan:
    """Create the plants plan of a document for the stub writer, with a course identity.

    Args:
        document_id: The attached document the plan cites; its module starts at the section title.
        **changes: Fields that replace the plan's own.

    Returns:
        The plan.
    """
    data = create_plan_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    data.update(changes)
    return create_plan(data)


def get_saved_change_set_id(reply: str) -> int:
    """Get the id of the change set a planning reply says it saved."""
    return int(reply.split()[2])


async def create_tools_change_set_id(document_id: int, **changes: Any) -> int:
    """Plan the plants course of a document and get the id of the change set it saved.

    Args:
        document_id: The attached document the plan cites.
        **changes: Fields that replace the plan's own.

    Returns:
        The change set's id.
    """
    return get_saved_change_set_id(await storyboard_plan_course(create_tools_plan(document_id, **changes)))


def create_flags() -> list[StoryboardFlag]:
    """Create one flag the author must look at."""
    return [StoryboardFlag(kind=FlagKind.MISSING, message="No end date.")]


async def create_stored_change_set(
    session: AsyncSession,
    user_id: int,
    kind: ChangeSetKind = ChangeSetKind.CREATE,
    changes: list[CourseChange] | None = None,
    element_texts: dict[str, str] | None = None,
) -> StoryboardChangeSet:
    """Create a proposed change set of the two-component outline for the user, saved with no chunks.

    Such a change set, with its changes stored, is what was saved before courses were planned in chunks.

    Args:
        session: The database session; it is committed.
        user_id: The author.
        kind: Whether the changes create a course or update one.
        changes: The proposed changes; the ones that add the unit `u1` and its components when None.
        element_texts: The cited element texts; the text of element `12.5` when None.

    Returns:
        The saved change set.
    """
    change_set = await create_planned_change_set(
        create_outline_of_two_components(),
        [],
        [],
        create_flags(),
        {"12.5": "Plants make glucose."} if element_texts is None else element_texts,
        user_id,
        session,
    )
    change_set.kind = kind
    change_set.changes = [
        change.model_dump(mode="json") for change in (create_changes() if changes is None else changes)
    ]
    session.add(change_set)
    await session.commit()
    await session.refresh(change_set)
    return change_set


def create_chunks() -> list[CourseChunk]:
    """Create the chunks of the plants course: its settings, then one module."""
    return [
        CourseChunk(kind=ChunkKind.COURSE_SETTINGS, first_element_id=None),
        CourseChunk(kind=ChunkKind.MODULE, first_element_id="12.2"),
    ]


async def create_planned(
    session: AsyncSession, user_id: int, document_ids: Sequence[int] = (12,)
) -> StoryboardChangeSet:
    """Create a planned change set of the two-component outline, whose storyboards are the given documents."""
    data = create_outline_of_two_components().model_dump(mode="json")
    data["storyboard_revisions"] = [{"document_id": document_id, "revision": "rev-1"} for document_id in document_ids]
    return await create_planned_change_set(
        create_outline(data),
        create_chunks(),
        ["12.6"],
        create_flags(),
        {"12.5": "Plants make glucose."},
        user_id,
        session,
    )


async def create_building(
    session: AsyncSession, user_id: int, course_key: str = COURSE_KEY, document_ids: Sequence[int] = (12,)
) -> tuple[StoryboardChangeSet, StoryboardCourse]:
    """Create a planned change set of the given documents and the course being built from it."""
    change_set = await create_planned(session, user_id, document_ids)
    course = await create_building_course(change_set, CreatedCourse(course_key, COURSE_URL, True), session)
    return change_set, course


def create_module_changes() -> list[CourseChange]:
    """Create the changes that add the section `section-1` and its subsection `subsection-1`."""
    return [
        CourseChange(action=ChangeAction.ADD, node_key="section-1", kind=CourseNodeKind.SECTION),
        CourseChange(
            action=ChangeAction.ADD, node_key="subsection-1", kind=CourseNodeKind.SUBSECTION, parent_key="section-1"
        ),
    ]


def create_written_chunk(
    index: int,
    statuses: dict[str, AppliedChangeStatus] | None = None,
    flags: list[StoryboardFlag] | None = None,
    changes: list[CourseChange] | None = None,
) -> WrittenChunk:
    """Create the result of writing a chunk: its changes, each applied unless a status says otherwise.

    A chunk that is given no changes holds those of the module `section-1` for the second chunk, and none for the first.
    """
    if changes is None:
        changes = [*create_module_changes(), *create_changes()] if index == 1 else []
    statuses = {} if statuses is None else statuses
    applied = [
        AppliedChange(
            node_key=change.node_key,
            status=statuses.get(change.node_key, AppliedChangeStatus.APPLIED),
            locator=f"block-{change.node_key}",
            fingerprint=f"fp-{change.node_key}",
            message="Studio refused it." if statuses.get(change.node_key) == AppliedChangeStatus.FAILED else None,
        )
        for change in changes
    ]
    return WrittenChunk(
        index=index,
        outline=create_outline_of_two_components(),
        changes=tuple(changes),
        applied=tuple(applied),
        flags=tuple(flags or ()),
        element_texts={f"12.{index}": f"Text of chunk {index}."},
    )


async def set_written_chunk(
    change_set: StoryboardChangeSet, course: StoryboardCourse, written: WrittenChunk, session: AsyncSession
) -> None:
    """Move a chunk to writing, then write it."""
    await set_chunk_writing_or_raise(change_set, written.index, session)
    await set_chunk_written(change_set, course, written, session)


async def create_built_change_set(
    session: AsyncSession,
    user_id: int,
    flags_by_chunk: Sequence[Sequence[StoryboardFlag]],
    plan_flags: Sequence[StoryboardFlag] = (),
    course_key: str = COURSE_KEY,
) -> StoryboardChangeSet:
    """Create a building change set of the chunked plants course, with its first chunks written.

    The chunks are the course settings and the modules `Week 1` and `Week 2`. Each written chunk adds the flags of its
    entry, and a module adds its section change; the chunks after the last entry stay pending.

    Args:
        session: The database session; it is committed.
        user_id: The author.
        flags_by_chunk: The flags each written chunk raised, the course settings chunk first.
        plan_flags: The flags of the plan, which the change set holds before any chunk is written.
        course_key: The key of the course run that is created.

    Returns:
        The saved change set, whose course run exists.
    """
    plan_data = {**create_plan_data(), "identity": IDENTITY}
    outline = create_plan_outline(create_plan(plan_data), None)
    outlines = [
        create_outline_with_settings(outline, CourseSettingsOutline.model_validate(create_settings_outline_data()))
    ]
    for number in (1, 2):
        module = ModuleOutline.model_validate(create_module_data(12, number))
        outlines.append(create_outline_with_module(outlines[-1], module))
    chunks = [
        CourseChunk(kind=ChunkKind.COURSE_SETTINGS, first_element_id=None),
        CourseChunk(kind=ChunkKind.MODULE, first_element_id="12.3"),
        CourseChunk(kind=ChunkKind.MODULE, first_element_id="12.10"),
    ]
    element_texts = {element.id: element.text for element in create_chunked_elements()}
    change_set = await create_planned_change_set(
        outline, chunks, ["12.17"], plan_flags, element_texts, user_id, session
    )
    course = await create_building_course(change_set, CreatedCourse(course_key, course_key, True), session)
    for index, flags in enumerate(flags_by_chunk):
        changes = (
            ()
            if index == 0
            else (
                CourseChange(
                    action=ChangeAction.ADD,
                    node_key=f"section-{index}",
                    kind=CourseNodeKind.SECTION,
                    title=f"Week {index}",
                ),
            )
        )
        applied = tuple(
            AppliedChange(node_key=change.node_key, status=AppliedChangeStatus.APPLIED) for change in changes
        )
        written = WrittenChunk(index, outlines[index], changes, applied, tuple(flags), {})
        await set_chunk_writing_or_raise(change_set, index, session)
        await set_chunk_written(change_set, course, written, session)
    return change_set


class StubSource:
    """The storyboard the stub reader returns, and the errors it raises.

    Attributes:
        revision: The revision every read returns.
        error: An exception every read raises, or None.
        elements: The elements of the storyboard, or None for the plants storyboard's own.
        extra_elements: Elements that follow the storyboard's own.
        suggestions: The unaccepted suggestions every read reports.
        start_sentence: The text of the sentence that dates the first section, or None to keep the storyboard's own.
        fetched: The element id of each file fetched.
        file_error: An exception every file fetch raises, or None.
    """

    def __init__(self) -> None:
        self.fetched: list[str] = []
        self.file_error: Exception | None = None
        self.revision = "rev-1"
        self.error: Exception | None = None
        self.elements: tuple[StoryboardElement, ...] | None = None
        self.extra_elements: tuple[StoryboardElement, ...] = ()
        self.suggestions = 0
        self.start_sentence: str | None = None

    async def get_storyboard(self, external_id: str, document_id: int) -> Storyboard:
        """Get the plants storyboard at the current revision, or raise the set error."""
        if self.error is not None:
            raise self.error
        storyboard = create_storyboard(
            *self.extra_elements, document_id=document_id, unaccepted_suggestions=self.suggestions
        )
        own = storyboard.elements if self.elements is None else (*self.elements, *self.extra_elements)
        elements = tuple(
            create_element(e.id, self.start_sentence)
            if self.start_sentence is not None and e.id == f"{document_id}.6"
            else e
            for e in own
        )
        return Storyboard(document_id, storyboard.title, self.revision, elements, storyboard.unaccepted_suggestions)

    async def get_course_file(self, element: StoryboardElement) -> CourseFile:
        """Get a small image file of the element, or raise the set error."""
        self.fetched.append(element.id)
        if self.file_error is not None:
            raise self.file_error
        return CourseFile(element.id, "leaf.png", "image/png", b"png")


class StubCourseWriter:
    """Records what the stub course writer is given.

    Attributes:
        created: The identity and title of each course it was asked to create.
        applied: The course key, changes and files of each application.
        hidden: Whether the courses it creates are hidden from learners.
        refusal: The refusal every course creation raises, or None.
        outcomes: The status and message to report for a node key, instead of applied.
    """

    def __init__(self) -> None:
        self.created: list[tuple[CourseIdentity, str]] = []
        self.applied: list[tuple[str, list[CourseChange], list[CourseFile]]] = []
        self.hidden = True
        self.refusal: CourseNotCreated | None = None
        self.outcomes: dict[str, tuple[AppliedChangeStatus, str]] = {}

    async def create_course(self, identity: CourseIdentity, title: str) -> CreatedCourse:
        """Create a course whose key is made of the identity, or raise the set refusal."""
        if self.refusal is not None:
            raise self.refusal
        self.created.append((identity, title))
        key = f"course-v1:{identity.org}+{identity.number}+{identity.run}"
        return CreatedCourse(key, f"https://studio.example/{key}", self.hidden)

    async def apply_changes(
        self, course_key: str, changes: list[CourseChange], files: list[CourseFile]
    ) -> list[AppliedChange]:
        """Report every change as applied, but those with a set outcome."""
        self.applied.append((course_key, changes, files))
        reports: list[AppliedChange] = []
        for change in changes:
            status, message = self.outcomes.get(change.node_key, (AppliedChangeStatus.APPLIED, ""))
            locator = None if status == AppliedChangeStatus.FAILED else f"block-{change.node_key}"
            reports.append(
                AppliedChange(node_key=change.node_key, status=status, locator=locator, message=message or None)
            )
        return reports


async def attach_storyboard(session: AsyncSession, username: str = "author") -> int:
    """Create a user who has a storyboard attached, and act as them.

    Args:
        session: The database session.
        username: The user's name.

    Returns:
        The attached document's id, which the plants storyboard's element ids start with.
    """
    user_id = cast(int, (await make_user(session, username)).id)
    document_id = await create_attached_document(session, user_id, "doc-a", TOOLS_READER_NAME)
    bind_current_user_id(user_id)
    return document_id


async def create_building_tools_course(
    session: AsyncSession,
    source: StubSource,
    create_elements: Callable[[int], Sequence[StoryboardElement]] = create_chunked_elements,
) -> tuple[int, int]:
    """Plan the chunked plants course and create its run, so its course settings are the next part to write.

    Args:
        session: The database session.
        source: The source of the stub reader; it is given the elements.
        create_elements: Creates the storyboard's elements from the attached document's id; the chunked plants
            elements by default.

    Returns:
        The attached document's id and the change set's id. The modules start at the elements 3 and 10; the shared
        part starts at 17.
    """
    document_id = await attach_storyboard(session)
    source.elements = tuple(create_elements(document_id))
    prefix = f"{document_id}."
    change_set_id = await create_tools_change_set_id(
        document_id, modules=[f"{prefix}3", f"{prefix}10"], shared_parts=[f"{prefix}17"]
    )
    await storyboard_create_course(change_set_id)
    return document_id, change_set_id


async def create_written_settings(
    session: AsyncSession,
    source: StubSource,
    create_elements: Callable[[int], Sequence[StoryboardElement]] = create_chunked_elements,
) -> tuple[int, int]:
    """Plan the chunked plants course, create its run and write its course settings.

    Args:
        session: The database session.
        source: The source of the stub reader; it is given the elements.
        create_elements: Creates the storyboard's elements from the attached document's id; the chunked plants
            elements by default.

    Returns:
        The attached document's id and the change set's id.
    """
    document_id, change_set_id = await create_building_tools_course(session, source, create_elements)
    settings = CourseSettingsOutline.model_validate(create_settings_outline_data(document_id))
    await storyboard_write_course_settings(change_set_id, settings)
    return document_id, change_set_id
