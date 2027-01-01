"""Tests of planning a course in modules and of creating its course run."""

# This file was generated with LLM assistance.

from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import current_user_id
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.lib.time_zone import bind_user_time_zone
from sparkth.plugins.storyboard.change_sets import set_chunk_writing_or_raise
from sparkth.plugins.storyboard.constants import MISSING_COURSE_IDENTITY_REPLY
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetKind,
    ChangeSetStatus,
    ChunkKind,
    ChunkStatus,
    ElementKind,
)
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable
from sparkth.plugins.storyboard.lib.schemas import ResolvedGradingPolicy, StoryboardResult
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.tests.helpers import (
    EMPTY_READER_NAME,
    StubCourseWriter,
    StubSource,
    attach_storyboard,
    create_attached_document,
    create_chunked_elements,
    create_cited_data,
    create_element,
    create_module_data,
    create_reference_data,
    create_settings_outline_data,
    create_stored_change_set,
    create_stub_reader,
    create_tools_change_set_id,
    create_tools_plan,
    get_saved_change_set_id,
    register_stub_reader,
)
from sparkth.plugins.storyboard.tools import (
    _create_building_course,
    storyboard_plan_course,
    storyboard_read_module,
    storyboard_write_course_settings,
    storyboard_write_module,
)

pytestmark = [pytest.mark.usefixtures("default_user_roles", "stub_reader", "course_writer")]


def _add_a_second_week(source: StubSource, document_id: int) -> None:
    """Make the storyboard the source returns hold a second section title (`.7`) and its text (`.8`)."""
    source.extra_elements = (
        create_element(f"{document_id}.7", "Week 2", ElementKind.HEADING, level=1),
        create_element(f"{document_id}.8", "Plants need water."),
    )


async def _get_saved_change_set(change_set_id: int, session: AsyncSession) -> StoryboardChangeSet:
    """Get the change set as the database holds it now."""
    change_set = await session.get(StoryboardChangeSet, change_set_id)
    assert change_set is not None
    await session.refresh(change_set)
    return change_set


async def test_planning_saves_a_change_set_with_the_settings_chunk_and_one_chunk_per_module(
    session: AsyncSession, source: StubSource
) -> None:
    """The change set is proposed with the title cited, no change yet, and a chunk for the settings and each module."""
    document_id = await attach_storyboard(session)
    _add_a_second_week(source, document_id)
    plan = create_tools_plan(document_id, modules=[f"{document_id}.2", f"{document_id}.7"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[0] == (
        f"Change set {get_saved_change_set_id(reply)} saved: the course settings and 2 modules. "
        "Call storyboard_create_course with it."
    )
    assert reply.splitlines()[1] == "No flags."
    change_set = await _get_saved_change_set(get_saved_change_set_id(reply), session)
    assert (change_set.kind, change_set.status) == (ChangeSetKind.CREATE, ChangeSetStatus.PROPOSED)
    assert change_set.changes == []
    assert change_set.outline["sections"] == []
    assert change_set.element_texts == {f"{document_id}.1": "Plants"}
    assert [(chunk["kind"], chunk["first_element_id"], chunk["status"]) for chunk in change_set.chunks] == [
        (ChunkKind.COURSE_SETTINGS, None, ChunkStatus.PENDING),
        (ChunkKind.MODULE, f"{document_id}.2", ChunkStatus.PENDING),
        (ChunkKind.MODULE, f"{document_id}.7", ChunkStatus.PENDING),
    ]


async def test_planning_shows_where_each_part_runs_so_a_shared_part_that_swallows_a_module_is_seen(
    session: AsyncSession, source: StubSource
) -> None:
    """The reply gives the first and last element of the front matter, each module and each shared part."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (
        create_element(f"{document_id}.7", "Answer key", ElementKind.HEADING, level=1),
        create_element(f"{document_id}.8", "1. Carbon dioxide"),
    )
    plan = create_tools_plan(document_id, shared_parts=[f"{document_id}.5", f"{document_id}.7"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[-4:] == [
        f"Front matter: [{document_id}.1] to [{document_id}.1]",
        f"Module 1: [{document_id}.2] to [{document_id}.4]",
        f"Shared part 1: [{document_id}.5] to [{document_id}.6]",
        f"Shared part 2: [{document_id}.7] to [{document_id}.8]",
    ]
    change_set = await _get_saved_change_set(get_saved_change_set_id(reply), session)
    assert change_set.shared_parts == [f"{document_id}.5", f"{document_id}.7"]


async def test_planning_shows_a_shared_part_that_starts_before_the_first_module(session: AsyncSession) -> None:
    """A shared part that starts after the front matter and before the first module is shown apart from both."""
    document_id = await attach_storyboard(session)
    plan = create_tools_plan(document_id, modules=[f"{document_id}.5"], shared_parts=[f"{document_id}.2"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[-3:] == [
        f"Front matter: [{document_id}.1] to [{document_id}.1]",
        f"Module 1: [{document_id}.5] to [{document_id}.6]",
        f"Shared part 1: [{document_id}.2] to [{document_id}.4]",
    ]


async def test_planning_says_when_the_first_module_leaves_no_front_matter(session: AsyncSession) -> None:
    """A first module that starts at the first element leaves no front matter, and the reply says so."""
    document_id = await attach_storyboard(session)

    reply = await storyboard_plan_course(create_tools_plan(document_id, modules=[f"{document_id}.1"]))

    assert reply.splitlines()[-2:] == ["Front matter: none", f"Module 1: [{document_id}.1] to [{document_id}.6]"]


async def test_planning_without_a_course_identity_asks_for_it_before_reading(
    session: AsyncSession, source: StubSource
) -> None:
    """The ask is a normal result, and comes before any storyboard is read."""
    document_id = await attach_storyboard(session)
    source.error = RuntimeError("The storyboard was read.")
    with pytest.raises(RuntimeError):  # positive control: with an identity, the storyboard is read
        await storyboard_plan_course(create_tools_plan(document_id))

    reply = await storyboard_plan_course(create_tools_plan(document_id, identity=None))

    assert reply == MISSING_COURSE_IDENTITY_REPLY
    assert (await session.exec(select(StoryboardChangeSet))).all() == []


async def test_planning_returns_every_plan_and_fidelity_error(session: AsyncSession) -> None:
    """A module start that is no element and a title that is no element are both returned, and nothing is saved."""
    document_id = await attach_storyboard(session)
    assert "saved" in await storyboard_plan_course(create_tools_plan(document_id))  # positive control
    saved = len((await session.exec(select(StoryboardChangeSet))).all())
    plan = create_tools_plan(
        document_id, modules=[f"{document_id}.98"], title=create_reference_data(f"{document_id}.99")
    )

    with pytest.raises(ToolFailure) as raised:
        await storyboard_plan_course(plan)

    assert f"Element {document_id}.98 does not exist." in str(raised.value)
    assert f"{document_id}.99" in str(raised.value)
    assert len(str(raised.value).splitlines()) > 1
    assert len((await session.exec(select(StoryboardChangeSet))).all()) == saved


@pytest.mark.parametrize("node_field", ["node_key", "kept_node_key"])
async def test_a_plan_whose_flag_names_a_node_is_refused_by_the_schema(node_field: str) -> None:
    """A plan has no nodes yet, so the tool call is refused at the schema, with a message the agent can fix."""
    flag = {"kind": "missing", "message": "No end date.", "severity": "review_later"}
    assert create_tools_plan(1, flags=[flag]).flags  # positive control: the same flag without a node

    with pytest.raises(ValidationError) as raised:
        create_tools_plan(1, flags=[{**flag, node_field: "unit-1"}])

    assert "A plan flag names no node: leave node_key and kept_node_key out." in str(raised.value)


async def test_planning_with_a_critical_flag_saves_nothing_and_asks_the_questions(session: AsyncSession) -> None:
    """A critical flag is never saved: the reply lists its question. A review-later flag is saved and shown."""
    document_id = await attach_storyboard(session)
    critical = {"kind": "conflict", "message": "Which grading policy applies?", "severity": "critical"}
    later = {"kind": "missing", "message": "No end date.", "severity": "review_later"}

    waiting = await storyboard_plan_course(create_tools_plan(document_id, flags=[later, critical]))

    assert waiting.startswith("Nothing was written: The plan waits for the author's answers.")
    assert "critical_questions" in waiting
    assert "- Which grading policy applies?" in waiting
    assert "No end date." not in waiting
    assert (await session.exec(select(StoryboardChangeSet))).all() == []

    saved = await storyboard_plan_course(create_tools_plan(document_id, flags=[later]))  # positive control

    assert "- review_later, missing: No end date." in saved
    change_set = await _get_saved_change_set(get_saved_change_set_id(saved), session)
    assert [flag["message"] for flag in change_set.flags] == ["No end date."]


async def test_planning_refuses_an_attached_storyboard_it_leaves_out(session: AsyncSession) -> None:
    """A plan that names only some of the attached storyboards is refused; naming all of them saves it."""
    first = await attach_storyboard(session)
    with register_stub_reader("stub-tools-empty-owner", create_stub_reader(EMPTY_READER_NAME)):
        second = await create_attached_document(session, current_user_id(), "doc-b", EMPTY_READER_NAME)
        bind_readable_document_ids([first, second])
        revisions = [{"document_id": first, "revision": "rev-1"}, {"document_id": second, "revision": "1"}]

        with pytest.raises(ToolFailure) as raised:
            await storyboard_plan_course(create_tools_plan(first))
        saved = await storyboard_plan_course(create_tools_plan(first, storyboard_revisions=revisions))  # control

    assert f"Document {second} is attached as a storyboard but the plan does not list it" in str(raised.value)
    assert "add its revision to storyboard_revisions" in str(raised.value)
    assert "saved" in saved


async def test_creating_a_planned_course_makes_a_staff_only_run_and_writes_nothing_else(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The run is created once and the change set is building; no block is written and no node is mapped."""
    document_id = await attach_storyboard(session)
    _add_a_second_week(source, document_id)
    change_set_id = await create_tools_change_set_id(document_id, modules=[f"{document_id}.2", f"{document_id}.7"])

    reply = await _create_building_course(change_set_id)

    assert [(identity.org, title) for identity, title in course_writer.created] == [("Edly", "Plants")]
    assert course_writer.applied == []
    course = (await session.exec(select(StoryboardCourse))).one()
    assert course.node_map == {}
    change_set = await _get_saved_change_set(change_set_id, session)
    assert (change_set.status, change_set.storyboard_course_id) == (ChangeSetStatus.BUILDING, course.id)
    lines = reply.splitlines()
    assert course.course_key in lines[0]
    assert lines[1:3] == [f"Module 1: [{document_id}.2] Week 1", f"Module 2: [{document_id}.7] Week 2"]
    assert lines[3] == "Front matter:"
    assert lines[4].startswith(f"[{document_id}.1] ")
    assert "Module 1 of 2:" not in reply
    assert "Shared parts" not in reply
    assert lines[-1].startswith("Call storyboard_write_course_settings")


async def test_a_second_call_never_creates_a_second_run(session: AsyncSession, course_writer: StubCourseWriter) -> None:
    """A retry after the run was created is refused, so the approval creates exactly one course."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_tools_change_set_id(document_id)
    await _create_building_course(change_set_id)

    with pytest.raises(ToolFailure) as raised:
        await _create_building_course(change_set_id)

    assert "go on writing the course" in str(raised.value)
    assert "storyboard_read_module" in str(raised.value)
    assert "new outline" not in str(raised.value)
    assert "storyboard_plan_course" not in str(raised.value)
    assert len(course_writer.created) == 1
    assert len((await session.exec(select(StoryboardCourse))).all()) == 1


async def test_creating_lists_the_shared_parts_to_cite_and_never_place(
    session: AsyncSession, source: StubSource
) -> None:
    """A shared part is listed after the front matter, apart from the modules' own elements."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (
        create_element(f"{document_id}.7", "Answer key", ElementKind.HEADING, level=1),
        create_element(f"{document_id}.8", "1. Carbon dioxide"),
    )
    change_set_id = await create_tools_change_set_id(document_id, shared_parts=[f"{document_id}.7"])

    reply = await _create_building_course(change_set_id)

    lines = reply.splitlines()
    shared = lines.index("Shared parts, to cite and never place:")
    assert lines[shared + 1].startswith(f"[{document_id}.7] ")
    assert lines[shared + 2].startswith(f"[{document_id}.8] ")
    assert not any(line.startswith(f"[{document_id}.7] ") for line in lines[:shared])


async def test_creating_refuses_a_change_set_saved_before_chunks(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """A change set with no chunks is refused and the LMS is never called."""
    await attach_storyboard(session)
    change_set = await create_stored_change_set(session, current_user_id())

    with pytest.raises(ToolFailure) as raised:
        await _create_building_course(cast(int, change_set.id))

    assert "was saved before courses were planned in modules" in str(raised.value)
    assert "storyboard_plan_course" in str(raised.value)
    assert course_writer.created == []


async def test_creating_with_a_changed_revision_marks_the_change_set_stale_and_creates_nothing(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A storyboard edited after the plan makes the change set stale, and no course is created."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_tools_change_set_id(document_id)
    source.revision = "rev-2"

    with pytest.raises(ToolFailure) as raised:
        await _create_building_course(change_set_id)

    assert "changed since the plan was saved" in str(raised.value)
    assert "plan the course again with storyboard_plan_course" in str(raised.value)
    assert "new outline" not in str(raised.value)
    assert (await _get_saved_change_set(change_set_id, session)).status == ChangeSetStatus.STALE
    assert course_writer.created == []
    assert course_writer.applied == []
    assert (await session.exec(select(StoryboardCourse))).all() == []


async def test_creating_a_course_applied_by_another_call_says_the_run_was_not_recorded(
    session: AsyncSession, course_writer: StubCourseWriter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the change set stops being applicable while the run is created, the author is told it was not recorded."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_tools_change_set_id(document_id)

    async def refuse_to_record(*_args: object) -> None:
        raise ChangeSetNotApplicable(change_set_id)

    monkeypatch.setattr("sparkth.plugins.storyboard.tools.create_building_course", refuse_to_record)

    with pytest.raises(ToolFailure) as raised:
        await _create_building_course(change_set_id)

    assert "course-v1:Edly+P101+2026" in str(raised.value)
    assert "was not recorded" in str(raised.value)
    assert len(course_writer.created) == 1


async def _start_building_the_chunked_course(session: AsyncSession, source: StubSource) -> tuple[int, int]:
    """Plan the chunked plants course and create its run, so its course settings are the next part to write.

    Args:
        session: The database session.
        source: The source of the stub reader; it is given the chunked storyboard.

    Returns:
        The attached document's id and the change set's id. The modules start at the elements 3 and 10; the shared
        part starts at 17.
    """
    document_id = await attach_storyboard(session)
    source.elements = create_chunked_elements(document_id)
    prefix = f"{document_id}."
    change_set_id = await create_tools_change_set_id(
        document_id, modules=[f"{prefix}3", f"{prefix}10"], shared_parts=[f"{prefix}17"]
    )
    await _create_building_course(change_set_id)
    return document_id, change_set_id


def _create_settings(document_id: int, data: dict[str, Any] | None = None) -> CourseSettingsOutline:
    """Create the course settings outline of the chunked plants course, or the one the data gives."""
    return CourseSettingsOutline.model_validate(create_settings_outline_data(document_id) if data is None else data)


async def test_the_course_settings_are_checked_against_the_front_matter_only(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The settings must account for the front matter (1 and 2), not for the elements of the modules."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    data = create_settings_outline_data(document_id)
    del data["grading"]
    data["settings"]["short_description"] = []

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_course_settings(change_set_id, _create_settings(document_id, data))

    assert f"Element {document_id}.2 is not placed, read as an instruction, or flagged." in str(raised.value)
    assert f"Element {document_id}.3 " not in str(raised.value)
    assert course_writer.applied == []
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id))  # positive control
    assert len(course_writer.applied) == 1


async def test_written_course_settings_send_only_the_course_details(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The grading policy is kept with the outline but written with the last module, once every module is counted."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)

    reply = await storyboard_write_course_settings(change_set_id, _create_settings(document_id))

    (course_key, changes, _files) = course_writer.applied[0]
    assert [(change.action, change.node_key) for change in changes] == [("add", "course_details")]
    assert course_key == "course-v1:Edly+P101+2026"
    lines = reply.splitlines()
    assert lines[0] == "The course settings is in the course: 1 parts built."
    assert "Module 1 of 2:" in lines
    assert lines[-1] == "Call storyboard_write_module with module_number 1 and module_count 2 next."
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.outline["grading"] is not None
    assert change_set.chunks[0]["status"] == ChunkStatus.WRITTEN
    course = (await session.exec(select(StoryboardCourse))).one()
    assert list(course.node_map) == ["course_details"]


async def test_the_course_settings_keep_the_title_the_course_was_created_with(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A settings title that names other text than the course's own is refused, and nothing is written."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    data = create_settings_outline_data(document_id)
    data["settings"]["title"] = create_reference_data(f"{document_id}.2")

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_course_settings(change_set_id, _create_settings(document_id, data))

    assert f"Keep the course title as the whole of element {document_id}.1" in str(raised.value)
    assert course_writer.applied == []


async def test_the_course_settings_are_never_written_twice(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A second call is refused before anything is read, so the writer is called once."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id))

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_course_settings(change_set_id, _create_settings(document_id))

    assert "The course settings are already written." in str(raised.value)
    assert len(course_writer.applied) == 1


async def test_the_course_settings_of_a_change_set_not_being_built_are_refused(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A proposed change set has no course yet, so nothing is written; a change set that does not exist is not found."""
    document_id = await attach_storyboard(session)
    source.elements = create_chunked_elements(document_id)
    change_set_id = await create_tools_change_set_id(document_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_course_settings(change_set_id, _create_settings(document_id))
    with pytest.raises(ToolFailure) as missing:
        await storyboard_write_course_settings(change_set_id + 100, _create_settings(document_id))

    assert f"Change set {change_set_id} is not being built" in str(raised.value)
    assert f"Change set {change_set_id + 100} does not exist." in str(missing.value)
    assert course_writer.applied == []


def _create_module(document_id: int, number: int = 1, data: dict[str, Any] | None = None) -> ModuleOutline:
    """Create the outline of a module of the chunked plants course, or the one the data gives."""
    return ModuleOutline.model_validate(create_module_data(document_id, number) if data is None else data)


async def _write_the_settings(session: AsyncSession, source: StubSource) -> tuple[int, int]:
    """Start building the chunked plants course and write its course settings; get the document and change set ids."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id))
    return document_id, change_set_id


def _get_node_keys(course_writer: StubCourseWriter, call: int) -> list[str]:
    """Get the node keys of the changes the course writer was given in its call, counting from 0."""
    return [change.node_key for change in course_writer.applied[call][1]]


async def test_a_module_is_written_as_soon_as_it_passes_and_only_adds(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """One writer call adds the module's own nodes, and the reply says what to write next."""
    document_id, change_set_id = await _write_the_settings(session, source)

    reply = await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert len(course_writer.applied) == 2
    assert {change.action for change in course_writer.applied[1][1]} == {ChangeAction.ADD}
    assert _get_node_keys(course_writer, 1) == ["section-1", "subsection-1", "unit-1", "text-1", "problem-1"]
    lines = reply.splitlines()
    assert lines[0] == "Module 1 is in the course: 5 parts built."
    assert "Module 2 of 2:" in lines
    assert lines[-1] == "Call storyboard_write_module with module_number 2 and module_count 2 next."
    course = (await session.exec(select(StoryboardCourse))).one()
    assert set(course.node_map) == {"course_details", *_get_node_keys(course_writer, 1)}


async def test_a_module_that_leaves_out_one_of_its_elements_writes_nothing(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A module whose text is neither placed, instructed nor flagged is refused, and the writer is not called."""
    document_id, change_set_id = await _write_the_settings(session, source)
    data = create_module_data(document_id)
    components = data["section"]["subsections"][0]["units"][0]["components"]
    without_text = [component for component in components if component["key"] != "text-1"]
    data["section"]["subsections"][0]["units"][0]["components"] = without_text

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, data))

    assert f"Element {document_id}.6 is not placed, read as an instruction, or flagged." in str(raised.value)
    assert len(course_writer.applied) == 1
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))  # positive control
    assert len(course_writer.applied) == 2


async def test_a_module_that_places_another_modules_element_writes_nothing(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Module 1 placing the text of module 2 is refused, naming the element; its own elements alone pass."""
    document_id, change_set_id = await _write_the_settings(session, source)
    data = create_module_data(document_id)
    components = data["section"]["subsections"][0]["units"][0]["components"]
    components[0]["content"].append(create_reference_data(f"{document_id}.13"))

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, data))

    assert f"Element {document_id}.13 is not in this part of the storyboard" in str(raised.value)
    assert len(course_writer.applied) == 1
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))  # positive control
    assert len(course_writer.applied) == 2


async def test_a_module_is_never_written_twice(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A second call for module 1 is refused as not next, and the writer is called once for the module."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert "Module 1 is not next: write module 2 of 2." in str(raised.value)
    assert len(course_writer.applied) == 2


async def test_a_module_cannot_be_written_before_the_one_above_it_or_the_settings(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Parts are written in order: module 2 waits for module 1, and every module waits for the course settings."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)

    with pytest.raises(ToolFailure) as before_settings:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id))
    with pytest.raises(ToolFailure) as skipping:
        await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert "write the course settings first" in str(before_settings.value)
    assert "Module 2 is not next: write module 1 of 2." in str(skipping.value)
    assert len(course_writer.applied) == 1
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))  # positive control
    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))
    assert len(course_writer.applied) == 3


async def test_a_module_count_other_than_the_plans_is_refused(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The count the agent gives must be the plan's, so a module number of another course is never written."""
    document_id, change_set_id = await _write_the_settings(session, source)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 3, _create_module(document_id))

    assert "The course has 2 modules, not 3." in str(raised.value)
    assert len(course_writer.applied) == 1
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))  # positive control
    assert len(course_writer.applied) == 2


async def test_a_module_left_writing_by_a_stopped_call_is_not_written_again(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A chunk found writing may hold blocks in Studio, so the tool tells the author to check it and writes nothing."""
    document_id, change_set_id = await _write_the_settings(session, source)
    change_set = await _get_saved_change_set(change_set_id, session)
    await set_chunk_writing_or_raise(change_set, 1, session)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert "Module 1 was being written when an earlier call stopped" in str(raised.value)
    assert "tell the author to check it in Studio" in str(raised.value)
    assert len(course_writer.applied) == 1


async def test_a_chunk_left_writing_is_refused_before_any_tool_does_its_work(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Reading and both write tools refuse at once, naming the course, even when the storyboards changed since."""
    document_id, change_set_id = await _write_the_settings(session, source)
    change_set = await _get_saved_change_set(change_set_id, session)
    await set_chunk_writing_or_raise(change_set, 1, session)
    source.revision = "rev-2"  # the writing refusal comes before the storyboards are read, so not the stale one
    calls = (
        storyboard_read_module(change_set_id),
        storyboard_write_module(change_set_id, 1, 2, _create_module(document_id)),
        storyboard_write_course_settings(change_set_id, _create_settings(document_id)),
    )

    for call in calls:
        with pytest.raises(ToolFailure) as raised:
            await call
        assert "Module 1 was being written when an earlier call stopped" in str(raised.value)
        assert "course-v1:Edly+P101+2026" in str(raised.value)
        assert "https://studio.example/course-v1:Edly+P101+2026" in str(raised.value)
        assert "changed while the course was built" not in str(raised.value)

    assert len(course_writer.applied) == 1
    assert (await _get_saved_change_set(change_set_id, session)).status == ChangeSetStatus.BUILDING


async def test_a_module_whose_every_change_failed_with_nothing_created_can_be_written_again(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """With no block left, the chunk goes back to pending and the same call succeeds once Studio answers."""
    document_id, change_set_id = await _write_the_settings(session, source)
    failed = (AppliedChangeStatus.FAILED, "Studio is not reachable.")
    course_writer.outcomes = {key: failed for key in ("section-1", "subsection-1", "unit-1", "text-1", "problem-1")}

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert "Nothing of Module 1 was written: section-1: Studio is not reachable." in str(raised.value)
    assert "Try again later." in str(raised.value)
    assert (await _get_saved_change_set(change_set_id, session)).chunks[1]["status"] == ChunkStatus.PENDING
    course_writer.outcomes = {}
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    assert (await _get_saved_change_set(change_set_id, session)).chunks[1]["status"] == ChunkStatus.WRITTEN


async def test_a_module_with_one_failed_change_is_written_and_names_it(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A change that failed while the rest left blocks is named with its reason, and the chunk is written."""
    document_id, change_set_id = await _write_the_settings(session, source)
    course_writer.outcomes = {"text-1": (AppliedChangeStatus.FAILED, "Studio refused the text.")}

    reply = await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert reply.splitlines()[:2] == [
        "Module 1 is in the course: 4 parts built.",
        "Not built: text-1: Studio refused the text.",
    ]
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.chunks[1]["status"] == ChunkStatus.WRITTEN
    assert change_set.chunks[1]["failed_nodes"] == [{"key": "text-1", "reason": "Studio refused the text."}]


CRITICAL_QUESTION = "Is module 1 graded as Homework or as an exam?"


def _create_critical_flag(document_id: int) -> dict[str, Any]:
    """Create the data of a critical flag about the text of module 1."""
    return {
        "kind": "conflict",
        "severity": "critical",
        "message": CRITICAL_QUESTION,
        "references": [create_reference_data(f"{document_id}.6")],
    }


async def test_a_module_with_a_critical_flag_waits_and_keeps_its_questions(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Nothing is written or saved; the chunk keeps the flag for the course card, and the reply asks its question."""
    document_id, change_set_id = await _write_the_settings(session, source)
    data = {**create_module_data(document_id), "flags": [_create_critical_flag(document_id)]}

    reply = await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, data))

    assert reply.startswith("Nothing was written: Module 1 waits for the author's answers.")
    assert f"- {CRITICAL_QUESTION}" in reply
    assert len(course_writer.applied) == 1
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.chunks[1]["status"] == ChunkStatus.PENDING
    assert [flag["message"] for flag in change_set.chunks[1]["critical_flags"]] == [CRITICAL_QUESTION]
    assert change_set.flags == []
    assert len(change_set.outline["sections"]) == 0


async def test_a_module_written_after_the_answers_clears_its_questions(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Writing the module again with no critical flag writes it, and the card no longer lists its questions."""
    document_id, change_set_id = await _write_the_settings(session, source)
    data = {**create_module_data(document_id), "flags": [_create_critical_flag(document_id)]}
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, data))

    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    change_set = await _get_saved_change_set(change_set_id, session)
    assert (change_set.chunks[1]["status"], change_set.chunks[1]["critical_flags"]) == (ChunkStatus.WRITTEN, [])
    assert len(course_writer.applied) == 2


async def test_a_flag_already_saved_is_not_saved_again(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Every chunk's check raises the flag for the unaccepted suggestions, and the change set keeps it once."""
    source.suggestions = 2
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    change_set = await _get_saved_change_set(change_set_id, session)

    assert [flag["message"] for flag in change_set.flags] == [
        "Plants has 2 unaccepted suggestions: Sparkth left them out."
    ]
    assert len(course_writer.applied) == 3


async def test_a_node_the_course_already_maps_is_not_written_again(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A block the course already holds for a node is never added a second time, whatever the chunk's state says."""
    document_id, change_set_id = await _write_the_settings(session, source)
    course = (await session.exec(select(StoryboardCourse))).one()
    course.node_map = {
        **course.node_map,
        "section-1": {"locator": "block-old", "fingerprint": None, "status": "applied"},
    }
    session.add(course)
    await session.commit()

    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    assert "section-1" not in _get_node_keys(course_writer, 1)
    assert _get_node_keys(course_writer, 1) == ["subsection-1", "unit-1", "text-1", "problem-1"]
    await session.refresh(course)
    assert course.node_map["section-1"]["locator"] == "block-old"


async def test_a_module_marks_an_answer_from_a_shared_answer_key(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The correct choice cites a line of the shared key; the check accepts it and the problem is built answered."""
    document_id, change_set_id = await _write_the_settings(session, source)

    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    problem = next(change.problem for change in course_writer.applied[1][1] if change.node_key == "problem-1")
    assert problem is not None
    assert [(option.text, option.correct) for option in problem.options] == [
        ("Carbon dioxide", True),
        ("Oxygen", False),
    ]
    assert [option.correct_source_text for option in problem.options] == ["1. Carbon dioxide", None]
    assert problem.options[0].feedback_html is not None
    assert "Well done." in problem.options[0].feedback_html


async def test_the_last_module_writes_the_grading_policy_with_the_counts_of_every_module(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Both modules grade a subsection as Homework, so the policy counts 2, and no earlier call sent it."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    data = create_module_data(document_id, 2)
    data["section"]["subsections"][0]["graded_as"] = {
        "value": "Homework",
        "source": create_reference_data(f"{document_id}.2"),
    }

    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, data))

    assert "grading_policy" not in _get_node_keys(course_writer, 0) + _get_node_keys(course_writer, 1)
    grading = next(change.grading for change in course_writer.applied[2][1] if change.node_key == "grading_policy")
    assert grading is not None
    assert [(kind.name, kind.graded_count) for kind in grading.assignment_types] == [("Homework", 2)]
    assert _get_node_keys(course_writer, 2)[-1] == "grading_policy"


async def test_the_last_module_returns_the_course_result_with_every_modules_counts(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The reply ends the build with the counts, what failed in module 1 and the flags to review later."""
    document_id, change_set_id = await _write_the_settings(session, source)
    course_writer.outcomes = {"text-1": (AppliedChangeStatus.FAILED, "Studio refused the text.")}
    later = {"kind": "missing", "message": "No end date.", "severity": "review_later"}
    await storyboard_write_module(
        change_set_id, 1, 2, _create_module(document_id, 1, {**create_module_data(document_id), "flags": [later]})
    )
    course_writer.outcomes = {"unit-2": (AppliedChangeStatus.NOT_VERIFIED, "")}

    reply = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    head, body = reply.split("\n", 1)
    assert head == "The course is built. End with this result:"
    result = StoryboardResult.model_validate_json(body)
    assert result.course_key == "course-v1:Edly+P101+2026"
    assert result.studio_url == "https://studio.example/course-v1:Edly+P101+2026"
    assert (result.sections, result.subsections, result.units, result.components) == (2, 2, 2, 3)
    assert [(node.key, node.reason) for node in result.not_created] == [("text-1", "Studio refused the text.")]
    assert (result.differs, result.not_verified) == ([], ["unit-2"])
    assert result.review_later_count == 1
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.status == ChangeSetStatus.PARTLY_APPLIED


async def test_a_storyboard_changed_between_modules_stops_the_build(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Module 2 is refused after the revision changed; the change set is stale and module 1's blocks stay mapped."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    source.revision = "rev-2"

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert "The storyboards changed while the course was built" in str(raised.value)
    assert "End with problem, course_key and studio_url." in str(raised.value)
    assert "course-v1:Edly+P101+2026" in str(raised.value)
    assert "https://studio.example/course-v1:Edly+P101+2026" in str(raised.value)
    assert len(course_writer.applied) == 2
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.status == ChangeSetStatus.STALE
    course = (await session.exec(select(StoryboardCourse))).one()
    assert "section-1" in course.node_map
    assert "section-2" not in course.node_map


async def test_reading_a_module_returns_the_first_part_not_written(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """After the settings and module 1, the next part is module 2 with the shared part, and never module 1."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    reply = await storyboard_read_module(change_set_id)

    lines = reply.splitlines()
    assert "Module 2 of 2:" in lines
    module = lines[lines.index("Module 2 of 2:") + 1 :]
    assert module[0].startswith(f"[{document_id}.10] ")
    assert not any(line.startswith(f"[{document_id}.3] ") for line in module)
    assert lines[lines.index("Shared parts, to cite and never place:") + 1].startswith(f"[{document_id}.17] ")
    assert lines[-1] == "Call storyboard_write_module with module_number 2 and module_count 2 next."
    assert len(course_writer.applied) == 2


async def test_reading_a_module_before_the_settings_returns_the_front_matter(
    session: AsyncSession, source: StubSource
) -> None:
    """A run that stopped right after the course was created reads the front matter first."""
    _document_id, change_set_id = await _start_building_the_chunked_course(session, source)

    reply = await storyboard_read_module(change_set_id)

    assert "Front matter:" in reply.splitlines()
    assert reply.splitlines()[-1] == "Call storyboard_write_course_settings next."


async def test_reading_a_module_after_the_storyboards_changed_marks_the_change_set_stale(
    session: AsyncSession, source: StubSource
) -> None:
    """The ranges are never computed from the ids of a changed storyboard: the read is refused first."""
    _document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    assert "Front matter:" in await storyboard_read_module(change_set_id)  # positive control
    source.revision = "rev-2"

    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_module(change_set_id)

    assert "The storyboards changed while the course was built" in str(raised.value)
    assert "course-v1:Edly+P101+2026" in str(raised.value)
    assert "https://studio.example/course-v1:Edly+P101+2026" in str(raised.value)
    assert (await _get_saved_change_set(change_set_id, session)).status == ChangeSetStatus.STALE


async def test_reading_a_built_course_returns_its_result(session: AsyncSession, source: StubSource) -> None:
    """When every chunk is written, the read gives the same result text as the last module's reply."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    last = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert await storyboard_read_module(change_set_id) == last
    assert last.startswith("The course is built. End with this result:")


async def test_a_change_set_that_is_not_building_cannot_be_read(session: AsyncSession, source: StubSource) -> None:
    """A proposed change set has no course to read a part of."""
    document_id = await attach_storyboard(session)
    source.elements = create_chunked_elements(document_id)
    change_set_id = await create_tools_change_set_id(document_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_module(change_set_id)

    assert f"Change set {change_set_id} is not being built" in str(raised.value)


def _leave_out_the_shared_feedback(data: dict[str, Any]) -> None:
    """Make a module's problem stop taking its feedback from the last line of the shared answer key."""
    for component in data["section"]["subsections"][0]["units"][0]["components"]:
        if component["type"] == "problem":
            component["problem"]["options"][0]["feedback"] = []


async def test_the_last_module_checks_that_every_shared_element_is_accounted_for(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A line of the shared key that no module cites is an error of the last module, naming it."""
    document_id, change_set_id = await _write_the_settings(session, source)
    first = create_module_data(document_id)
    _leave_out_the_shared_feedback(first)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, first))
    second = create_module_data(document_id, 2)
    _leave_out_the_shared_feedback(second)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, second))

    assert f"Element {document_id}.19 is not placed, read as an instruction, or flagged." in str(raised.value)
    assert len(course_writer.applied) == 2
    flag = {
        "kind": "missing",
        "message": "The last feedback is not used.",
        "references": [{"element_id": f"{document_id}.19"}],
    }
    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, {**second, "flags": [flag]}))
    assert len(course_writer.applied) == 3  # positive control: flagged, it is accounted for


async def test_a_shared_feedback_cited_by_two_modules_is_not_a_duplicate(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Both modules give the same line of the shared key as feedback, and the last module is still written."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert len(course_writer.applied) == 3
    for call in (1, 2):
        problem = next(c.problem for c in course_writer.applied[call][1] if c.problem is not None)
        assert problem.options[0].feedback_html is not None
        assert "Well done." in problem.options[0].feedback_html


def _use_participation(document_id: int) -> dict[str, Any]:
    """Create the course settings data that add the assignment type Participation, cited from the grading line."""
    data = create_settings_outline_data(document_id)
    data["grading"]["assignment_types"].append(
        {
            "name": create_cited_data("Participation", f"{document_id}.2"),
            "weight": create_cited_data(20, f"{document_id}.2"),
        }
    )
    return data


async def test_the_last_module_refuses_an_assignment_type_that_no_subsection_is_graded_as(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Studio refuses a count of 0, so the policy is never written with one: the last module must use every type."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    await storyboard_write_course_settings(
        change_set_id, _create_settings(document_id, _use_participation(document_id))
    )
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert "Assignment type Participation grades no subsection." in str(raised.value)
    assert len(course_writer.applied) == 2
    data = create_module_data(document_id, 2)
    data["section"]["subsections"][0]["graded_as"] = create_cited_data("Participation", f"{document_id}.2")
    await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, data))  # positive control
    grading = next(c.grading for c in course_writer.applied[2][1] if c.node_key == "grading_policy")
    assert grading is not None
    assert [(kind.name, kind.graded_count) for kind in grading.assignment_types] == [
        ("Homework", 1),
        ("Participation", 1),
    ]


async def test_a_critical_flag_on_the_grading_holds_the_last_module_and_keeps_the_policy_unwritten(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The flag clears the error, so the author is asked; the module waits and no policy is sent, with no count of 0."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    await storyboard_write_course_settings(
        change_set_id, _create_settings(document_id, _use_participation(document_id))
    )
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    question = {
        "kind": "conflict",
        "severity": "critical",
        "message": "Which subsections does Participation grade?",
        "references": [create_reference_data(f"{document_id}.2")],
    }
    data = {**create_module_data(document_id, 2), "flags": [question]}

    reply = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, data))

    assert reply.startswith("Nothing was written: Module 2 waits for the author's answers.")
    assert "- Which subsections does Participation grade?" in reply
    assert len(course_writer.applied) == 2
    assert "grading_policy" not in _get_node_keys(course_writer, 0) + _get_node_keys(course_writer, 1)
    change_set = await _get_saved_change_set(change_set_id, session)
    assert [flag["message"] for flag in change_set.chunks[2]["critical_flags"]] == [question["message"]]
    assert change_set.status == ChangeSetStatus.BUILDING


async def _write_up_to_the_last_module_with_participation(session: AsyncSession, source: StubSource) -> tuple[int, int]:
    """Write the settings, which add Participation to the grading, and module 1; get the document and change set ids."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    await storyboard_write_course_settings(
        change_set_id, _create_settings(document_id, _use_participation(document_id))
    )
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))
    return document_id, change_set_id


def _create_participation_flag(document_id: int, severity: str) -> dict[str, Any]:
    """Create the data of a flag of the given severity about Participation, cited from the grading line."""
    return {
        "kind": "missing" if severity == "review_later" else "conflict",
        "severity": severity,
        "message": "Participation grades no subsection.",
        "references": [create_reference_data(f"{document_id}.2")],
    }


def _get_grading_change(course_writer: StubCourseWriter, call: int) -> ResolvedGradingPolicy:
    """Get the grading policy the course writer was given in its call, counting from 0."""
    grading = next(change.grading for change in course_writer.applied[call][1] if change.node_key == "grading_policy")
    assert grading is not None
    return grading


# What Sparkth tells the author about Participation (20%), which the fixture's grading leaves out of the policy.
LEFT_OUT_PARTICIPATION = (
    "Participation (20%) is not in Studio's grading policy: no subsection is graded as it. "
    "The graded types add up to 80%."
)


async def test_a_review_later_flag_on_the_grading_clears_an_unused_assignment_type_and_leaves_it_out_of_the_policy(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """RC17: the last module is written, the policy keeps Homework as written, and no count of 0 is ever sent."""
    document_id, change_set_id = await _write_up_to_the_last_module_with_participation(session, source)
    data = {**create_module_data(document_id, 2), "flags": [_create_participation_flag(document_id, "review_later")]}

    reply = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, data))

    assert reply.startswith("The course is built.")
    assert "section-2" in _get_node_keys(course_writer, 2)
    grading = _get_grading_change(course_writer, 2)
    assert [(kind.name, kind.weight, kind.graded_count) for kind in grading.assignment_types] == [("Homework", 80, 1)]
    assert StoryboardResult.model_validate_json(reply.split("\n", 1)[1]).review_later_count == 2
    flags = (await _get_saved_change_set(change_set_id, session)).flags
    assert [flag["message"] for flag in flags] == [
        "Participation grades no subsection.",
        LEFT_OUT_PARTICIPATION,
    ]
    assert [reference["element_id"] for reference in flags[1]["references"]] == [f"{document_id}.2"]
    assert flags[1]["severity"] == "review_later"


async def test_a_critical_flag_on_the_grading_holds_the_module_until_a_review_later_flag_answers_it(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The critical flag pauses the module, and the same module written with a review-later flag finishes the build."""
    document_id, change_set_id = await _write_up_to_the_last_module_with_participation(session, source)
    asked = {**create_module_data(document_id, 2), "flags": [_create_participation_flag(document_id, "critical")]}
    answered = {
        **create_module_data(document_id, 2),
        "flags": [_create_participation_flag(document_id, "review_later")],
    }

    waiting = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, asked))
    assert waiting.startswith("Nothing was written: Module 2 waits for the author's answers.")
    assert len(course_writer.applied) == 2
    done = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2, answered))

    assert done.startswith("The course is built.")
    assert [kind.name for kind in _get_grading_change(course_writer, 2).assignment_types] == ["Homework"]
    change_set = await _get_saved_change_set(change_set_id, session)
    assert change_set.chunks[2]["critical_flags"] == []


async def test_a_flag_that_cites_another_element_leaves_the_unused_assignment_type_an_error(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A flag clears the error only when it cites the grading element that names the type."""
    document_id, change_set_id = await _write_up_to_the_last_module_with_participation(session, source)
    elsewhere = _create_participation_flag(document_id, "review_later")
    elsewhere["references"] = [create_reference_data(f"{document_id}.9")]

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(
            change_set_id,
            2,
            2,
            _create_module(document_id, 2, {**create_module_data(document_id, 2), "flags": [elsewhere]}),
        )

    assert "Assignment type Participation grades no subsection." in str(raised.value)
    assert len(course_writer.applied) == 2


async def test_a_course_settings_excerpt_of_a_modules_element_is_judged_by_that_modules_check(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The settings check leaves the rest of the element to its module, and the module must still account for it."""
    document_id, change_set_id = await _start_building_the_chunked_course(session, source)
    data = create_settings_outline_data(document_id)
    data["settings"]["short_description"] = [{"element_id": f"{document_id}.6", "excerpt": "Plants"}]
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id, data))
    module = create_module_data(document_id)
    components = module["section"]["subsections"][0]["units"][0]["components"]
    module["section"]["subsections"][0]["units"][0]["components"] = [c for c in components if c["key"] != "text-1"]

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, module))

    assert f"Part 'make glucose.' of element {document_id}.6 is not placed, read as an instruction, or flagged." in str(
        raised.value
    )
    assert len(course_writer.applied) == 1
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))  # positive control
    assert len(course_writer.applied) == 2


async def test_sparkth_raises_no_grading_flag_when_every_assignment_type_is_used(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The fixture's own grading uses Homework, so the last module saves no flag about a type left out."""
    document_id, change_set_id = await _write_the_settings(session, source)
    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id))

    reply = await storyboard_write_module(change_set_id, 2, 2, _create_module(document_id, 2))

    assert reply.startswith("The course is built.")
    flags = (await _get_saved_change_set(change_set_id, session)).flags
    assert [flag["message"] for flag in flags if "grading policy" in flag["message"]] == []
    assert [(kind.name, kind.weight) for kind in _get_grading_change(course_writer, 2).assignment_types] == [
        ("Homework", 80)
    ]


async def test_a_module_date_without_a_time_zone_is_set_in_the_authors_time_zone_and_flagged(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """R29: the zone the turn named when planning is read back from the stored outline for a module's date."""
    document_id = await attach_storyboard(session)
    prefix = f"{document_id}."
    source.elements = tuple(
        create_element(element.id, "Week 1 starts on 1 March 2026.") if element.id == f"{prefix}6" else element
        for element in create_chunked_elements(document_id)
    )
    bind_user_time_zone("Asia/Karachi")
    try:
        change_set_id = await create_tools_change_set_id(
            document_id, modules=[f"{prefix}3", f"{prefix}10"], shared_parts=[f"{prefix}17"]
        )
    finally:
        bind_user_time_zone(None)
    await _create_building_course(change_set_id)
    await storyboard_write_course_settings(change_set_id, _create_settings(document_id))
    data = create_module_data(document_id)
    data["section"]["start"] = create_cited_data("2026-03-01", f"{prefix}6")

    await storyboard_write_module(change_set_id, 1, 2, _create_module(document_id, 1, data))

    section = next(change for change in course_writer.applied[1][1] if change.node_key == "section-1")
    assert section.schedule is not None and section.schedule.start is not None
    assert section.schedule.start.value.isoformat() == "2026-03-01T00:00:00+05:00"
    flags = (await _get_saved_change_set(change_set_id, session)).flags
    assert [flag["message"] for flag in flags] == [
        "Date without a time or a time zone, set as 1 Mar 2026 00:00, Asia/Karachi time: Week 1 starts on 1 March 2026."
    ]
