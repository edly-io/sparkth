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
from sparkth.plugins.storyboard.constants import MISSING_COURSE_IDENTITY_REPLY
from sparkth.plugins.storyboard.enums import ChangeSetKind, ChangeSetStatus, ChunkKind, ChunkStatus, ElementKind
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CoursePlan, CourseSettingsOutline
from sparkth.plugins.storyboard.tests.helpers import (
    EMPTY_READER_NAME,
    IDENTITY,
    TOOLS_WRITER_NAME,
    StubCourseWriter,
    StubSource,
    attach_storyboard,
    create_attached_document,
    create_chunked_elements,
    create_element,
    create_plan,
    create_plan_data,
    create_reference_data,
    create_settings_outline_data,
    create_stored_change_set,
    create_stub_reader,
    register_stub_reader,
)
from sparkth.plugins.storyboard.tools import (
    _create_building_course,
    storyboard_plan_course,
    storyboard_write_course_settings,
)

pytestmark = [pytest.mark.usefixtures("default_user_roles", "stub_reader", "course_writer")]


def _create_plan_of(document_id: int, **changes: Any) -> CoursePlan:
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


def _add_a_second_week(source: StubSource, document_id: int) -> None:
    """Make the storyboard the source returns hold a second section title (`.7`) and its text (`.8`)."""
    source.extra_elements = (
        create_element(f"{document_id}.7", "Week 2", ElementKind.HEADING, level=1),
        create_element(f"{document_id}.8", "Plants need water."),
    )


def _get_change_set_id(reply: str) -> int:
    """Get the id of the change set a planning reply says it saved."""
    return int(reply.split()[2])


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
    plan = _create_plan_of(document_id, modules=[f"{document_id}.2", f"{document_id}.7"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[0] == (
        f"Change set {_get_change_set_id(reply)} saved: the course settings and 2 modules. "
        "Call storyboard_create_course with it."
    )
    assert reply.splitlines()[1] == "No flags."
    change_set = await _get_saved_change_set(_get_change_set_id(reply), session)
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
    plan = _create_plan_of(document_id, shared_parts=[f"{document_id}.5", f"{document_id}.7"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[-4:] == [
        f"Front matter: [{document_id}.1] to [{document_id}.1]",
        f"Module 1: [{document_id}.2] to [{document_id}.4]",
        f"Shared part 1: [{document_id}.5] to [{document_id}.6]",
        f"Shared part 2: [{document_id}.7] to [{document_id}.8]",
    ]
    change_set = await _get_saved_change_set(_get_change_set_id(reply), session)
    assert change_set.shared_parts == [f"{document_id}.5", f"{document_id}.7"]


async def test_planning_shows_a_shared_part_that_starts_before_the_first_module(session: AsyncSession) -> None:
    """A shared part that starts after the front matter and before the first module is shown apart from both."""
    document_id = await attach_storyboard(session)
    plan = _create_plan_of(document_id, modules=[f"{document_id}.5"], shared_parts=[f"{document_id}.2"])

    reply = await storyboard_plan_course(plan)

    assert reply.splitlines()[-3:] == [
        f"Front matter: [{document_id}.1] to [{document_id}.1]",
        f"Module 1: [{document_id}.5] to [{document_id}.6]",
        f"Shared part 1: [{document_id}.2] to [{document_id}.4]",
    ]


async def test_planning_says_when_the_first_module_leaves_no_front_matter(session: AsyncSession) -> None:
    """A first module that starts at the first element leaves no front matter, and the reply says so."""
    document_id = await attach_storyboard(session)

    reply = await storyboard_plan_course(_create_plan_of(document_id, modules=[f"{document_id}.1"]))

    assert reply.splitlines()[-2:] == ["Front matter: none", f"Module 1: [{document_id}.1] to [{document_id}.6]"]


async def test_planning_without_a_course_identity_asks_for_it_before_reading(
    session: AsyncSession, source: StubSource
) -> None:
    """The ask is a normal result, and comes before any storyboard is read."""
    document_id = await attach_storyboard(session)
    source.error = RuntimeError("The storyboard was read.")
    with pytest.raises(RuntimeError):  # positive control: with an identity, the storyboard is read
        await storyboard_plan_course(_create_plan_of(document_id))

    reply = await storyboard_plan_course(_create_plan_of(document_id, identity=None))

    assert reply == MISSING_COURSE_IDENTITY_REPLY
    assert (await session.exec(select(StoryboardChangeSet))).all() == []


async def test_planning_returns_every_plan_and_fidelity_error(session: AsyncSession) -> None:
    """A module start that is no element and a title that is no element are both returned, and nothing is saved."""
    document_id = await attach_storyboard(session)
    assert "saved" in await storyboard_plan_course(_create_plan_of(document_id))  # positive control
    saved = len((await session.exec(select(StoryboardChangeSet))).all())
    plan = _create_plan_of(document_id, modules=[f"{document_id}.98"], title=create_reference_data(f"{document_id}.99"))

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
    assert _create_plan_of(1, flags=[flag]).flags  # positive control: the same flag without a node

    with pytest.raises(ValidationError) as raised:
        _create_plan_of(1, flags=[{**flag, node_field: "unit-1"}])

    assert "A plan flag names no node: leave node_key and kept_node_key out." in str(raised.value)


async def test_planning_with_a_critical_flag_saves_nothing_and_asks_the_questions(session: AsyncSession) -> None:
    """A critical flag is never saved: the reply lists its question. A review-later flag is saved and shown."""
    document_id = await attach_storyboard(session)
    critical = {"kind": "conflict", "message": "Which grading policy applies?", "severity": "critical"}
    later = {"kind": "missing", "message": "No end date.", "severity": "review_later"}

    waiting = await storyboard_plan_course(_create_plan_of(document_id, flags=[later, critical]))

    assert waiting.startswith("Nothing was written: The plan waits for the author's answers.")
    assert "critical_questions" in waiting
    assert "- Which grading policy applies?" in waiting
    assert "No end date." not in waiting
    assert (await session.exec(select(StoryboardChangeSet))).all() == []

    saved = await storyboard_plan_course(_create_plan_of(document_id, flags=[later]))  # positive control

    assert "- review_later, missing: No end date." in saved
    change_set = await _get_saved_change_set(_get_change_set_id(saved), session)
    assert [flag["message"] for flag in change_set.flags] == ["No end date."]


async def test_planning_refuses_an_attached_storyboard_it_leaves_out(session: AsyncSession) -> None:
    """A plan that names only some of the attached storyboards is refused; naming all of them saves it."""
    first = await attach_storyboard(session)
    with register_stub_reader("stub-tools-empty-owner", create_stub_reader(EMPTY_READER_NAME)):
        second = await create_attached_document(session, current_user_id(), "doc-b", EMPTY_READER_NAME)
        bind_readable_document_ids([first, second])
        revisions = [{"document_id": first, "revision": "rev-1"}, {"document_id": second, "revision": "1"}]

        with pytest.raises(ToolFailure) as raised:
            await storyboard_plan_course(_create_plan_of(first))
        saved = await storyboard_plan_course(_create_plan_of(first, storyboard_revisions=revisions))  # control

    assert f"Document {second} is attached as a storyboard but the plan does not list it" in str(raised.value)
    assert "add its revision to storyboard_revisions" in str(raised.value)
    assert "saved" in saved


async def _plan_a_course(document_id: int, **changes: Any) -> int:
    """Plan the plants course and get the id of its change set."""
    return _get_change_set_id(await storyboard_plan_course(_create_plan_of(document_id, **changes)))


async def test_creating_a_planned_course_makes_a_staff_only_run_and_writes_nothing_else(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """The run is created once and the change set is building; no block is written and no node is mapped."""
    document_id = await attach_storyboard(session)
    _add_a_second_week(source, document_id)
    change_set_id = await _plan_a_course(document_id, modules=[f"{document_id}.2", f"{document_id}.7"])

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
    change_set_id = await _plan_a_course(document_id)
    await _create_building_course(change_set_id)

    with pytest.raises(ToolFailure) as raised:
        await _create_building_course(change_set_id)

    assert "go on writing the course" in str(raised.value)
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
    change_set_id = await _plan_a_course(document_id, shared_parts=[f"{document_id}.7"])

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
    change_set_id = await _plan_a_course(document_id)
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
    change_set_id = await _plan_a_course(document_id)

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
    change_set_id = await _plan_a_course(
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
    change_set_id = await _plan_a_course(document_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_write_course_settings(change_set_id, _create_settings(document_id))
    with pytest.raises(ToolFailure) as missing:
        await storyboard_write_course_settings(change_set_id + 100, _create_settings(document_id))

    assert f"Change set {change_set_id} is not being built" in str(raised.value)
    assert f"Change set {change_set_id + 100} does not exist." in str(missing.value)
    assert course_writer.applied == []
