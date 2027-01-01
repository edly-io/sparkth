from collections.abc import Sequence
from typing import cast

import pytest
from sqlalchemy import update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import make_user
from sparkth.plugins.storyboard.change_sets import (
    create_building_course,
    create_change_set,
    create_planned_change_set,
    create_storyboard_course,
    get_building_change_set_or_none,
    get_change_set_or_raise,
    get_chunks,
    get_next_chunk_index_or_none,
    set_change_set_status,
    set_chunk_pending,
    set_chunk_waiting,
    set_chunk_writing_or_raise,
    set_chunk_written,
)
from sparkth.plugins.storyboard.constants import COURSE_DETAILS_NODE_KEY, GRADING_POLICY_NODE_KEY
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetKind,
    ChangeSetStatus,
    ChunkKind,
    ChunkStatus,
    CourseNodeKind,
    FlagKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable, ChangeSetNotFound, ChunkNotWritable
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, StoryboardFlag
from sparkth.plugins.storyboard.lib.types import CreatedCourse
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CourseChunk
from sparkth.plugins.storyboard.tests.helpers import (
    COURSE_KEY,
    create_changes,
    create_flags,
    create_outline,
    create_outline_of_two_components,
    create_stored_change_set,
    get_first_unit,
)
from sparkth.plugins.storyboard.types import WrittenChunk

pytestmark = pytest.mark.usefixtures("default_user_roles")

SETTINGS_KEYS = (COURSE_DETAILS_NODE_KEY, GRADING_POLICY_NODE_KEY)


def create_applied(statuses: dict[str, AppliedChangeStatus]) -> list[AppliedChange]:
    """Create the applied changes of the outline: every part but the units and components, then one per given key.

    Each has the locator `block-<key>` and the fingerprint `fp-<key>`.
    """
    parents = dict.fromkeys([*SETTINGS_KEYS, "section-1", "subsection-1"], AppliedChangeStatus.APPLIED)
    return [
        AppliedChange(node_key=key, status=status, locator=f"block-{key}", fingerprint=f"fp-{key}")
        for key, status in (parents | statuses).items()
    ]


async def test_a_change_set_is_saved_proposed_with_its_outline_changes_and_flags(
    session: AsyncSession, current_user: User
) -> None:
    """A new change set is proposed and keeps its outline, changes, flags, element texts and revisions as JSON."""
    user_id = cast(int, current_user.id)

    change_set_id = cast(int, (await create_stored_change_set(session, user_id)).id)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)

    assert stored.status == ChangeSetStatus.PROPOSED
    assert stored.kind == ChangeSetKind.CREATE
    assert stored.user_id == user_id
    assert stored.outline == create_outline_of_two_components().model_dump(mode="json")
    assert [change["node_key"] for change in stored.changes] == ["u1", "c1", "c2"]
    assert stored.flags == [
        {
            "kind": "missing",
            "severity": "review_later",
            "message": "No end date.",
            "references": [],
            "node_key": None,
            "kept_node_key": None,
        }
    ]
    assert stored.element_texts == {"12.5": "Plants make glucose."}
    assert stored.revisions == [{"document_id": 12, "revision": "rev-1"}]
    assert stored.decisions == {}
    assert stored.storyboard_course_id is None


async def test_another_users_change_set_is_not_found(session: AsyncSession) -> None:
    """Only the owner reads a change set; anyone else gets the same error as for an id that does not exist."""
    owner_id = cast(int, (await make_user(session, "owner")).id)
    other_id = cast(int, (await make_user(session, "other")).id)
    change_set = await create_stored_change_set(session, owner_id)
    change_set_id = cast(int, change_set.id)

    assert (await get_change_set_or_raise(change_set_id, owner_id, session)).id == change_set_id  # positive control
    with pytest.raises(ChangeSetNotFound) as other_user:
        await get_change_set_or_raise(change_set_id, other_id, session)
    with pytest.raises(ChangeSetNotFound) as unknown:
        await get_change_set_or_raise(change_set_id + 100, owner_id, session)

    assert other_user.value.change_set_id == change_set_id
    assert unknown.value.change_set_id == change_set_id + 100


async def test_a_storyboard_course_maps_each_created_node_to_its_block(
    session: AsyncSession, current_user: User
) -> None:
    """The node map holds the applied and differing nodes, and the applied outline leaves the failed one out."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    applied = create_applied(
        {"u1": AppliedChangeStatus.APPLIED, "c1": AppliedChangeStatus.DIFFERS, "c2": AppliedChangeStatus.FAILED}
    )

    course = await create_storyboard_course(change_set, COURSE_KEY, applied, session)

    assert course.user_id == current_user.id
    assert course.publishing_plugin == "openedx"
    assert course.course_key == COURSE_KEY
    assert course.document_ids == [12]
    assert course.revisions == [{"document_id": 12, "revision": "rev-1"}]
    assert set(course.node_map) == {
        COURSE_DETAILS_NODE_KEY,
        GRADING_POLICY_NODE_KEY,
        "section-1",
        "subsection-1",
        "u1",
        "c1",
    }
    assert course.node_map["c1"] == {"locator": "block-c1", "fingerprint": "fp-c1", "status": "differs"}
    kept = get_first_unit(course.applied_outline)
    assert [component["key"] for component in kept["components"]] == ["c1"]


async def test_a_storyboard_course_drops_the_children_of_a_node_that_was_not_created(
    session: AsyncSession, current_user: User
) -> None:
    """A failed unit takes its components out of the applied outline, so a later update offers them again."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    applied = create_applied({"u1": AppliedChangeStatus.FAILED})

    course = await create_storyboard_course(change_set, COURSE_KEY, applied, session)

    assert set(course.node_map) == {*SETTINGS_KEYS, "section-1", "subsection-1"}
    assert course.applied_outline["sections"][0]["subsections"][0]["units"] == []


@pytest.mark.parametrize("status", list(AppliedChangeStatus))
async def test_a_storyboard_course_keeps_every_written_node_whatever_its_verification(
    session: AsyncSession, current_user: User, status: AppliedChangeStatus
) -> None:
    """Every status but failed means the block exists, so the node is mapped, including one not verified."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    applied = create_applied({"u1": AppliedChangeStatus.APPLIED, "c1": status})

    course = await create_storyboard_course(change_set, COURSE_KEY, applied, session)

    assert ("c1" in course.node_map) is (status != AppliedChangeStatus.FAILED)
    if status != AppliedChangeStatus.FAILED:
        assert course.node_map["c1"] == {"locator": "block-c1", "fingerprint": "fp-c1", "status": status.value}


@pytest.mark.parametrize("kind", list(ChangeSetKind))
@pytest.mark.parametrize("status", list(ChangeSetStatus))
async def test_every_kind_and_status_of_a_change_set_round_trips_through_the_database(
    session: AsyncSession, current_user: User, kind: ChangeSetKind, status: ChangeSetStatus
) -> None:
    """Each member of the two native enums is stored and read back."""
    user_id = cast(int, current_user.id)
    change_set = await create_change_set(kind, create_outline(), [], [], {}, user_id, session)
    change_set_id = cast(int, change_set.id)

    await set_change_set_status(change_set, status, session)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)

    assert (stored.kind, stored.status) == (kind, status)


async def test_a_change_set_points_to_the_storyboard_course_built_from_it(
    session: AsyncSession, current_user: User
) -> None:
    """The change set keeps the id of the course made from it."""
    user_id = cast(int, current_user.id)
    change_set = await create_stored_change_set(session, user_id)
    change_set_id = cast(int, change_set.id)

    course = await create_storyboard_course(
        change_set, COURSE_KEY, create_applied({"u1": AppliedChangeStatus.APPLIED}), session
    )
    course_id = cast(int, course.id)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)

    assert stored.storyboard_course_id == course_id
    assert (await session.get(StoryboardCourse, course_id)) is not None


async def test_a_second_user_never_reaches_another_users_change_sets_or_courses(session: AsyncSession) -> None:
    """Courses are filed under the owner of the change set they come from, and no one else reads that change set."""
    owner_id = cast(int, (await make_user(session, "owner")).id)
    other_id = cast(int, (await make_user(session, "other")).id)
    owner_set = await create_stored_change_set(session, owner_id)
    other_set = await create_stored_change_set(session, other_id)
    applied = create_applied({"u1": AppliedChangeStatus.APPLIED})

    owner_course = await create_storyboard_course(owner_set, COURSE_KEY, applied, session)
    other_course = await create_storyboard_course(other_set, COURSE_KEY, applied, session)  # same key, other author

    assert (owner_course.user_id, other_course.user_id) == (owner_id, other_id)
    assert owner_set.storyboard_course_id == owner_course.id
    assert other_set.storyboard_course_id == other_course.id
    with pytest.raises(ChangeSetNotFound):
        await get_change_set_or_raise(cast(int, owner_set.id), other_id, session)
    assert (await get_change_set_or_raise(cast(int, owner_set.id), owner_id, session)).id == owner_set.id


async def test_grading_whose_change_failed_is_left_out_of_the_applied_outline(
    session: AsyncSession, current_user: User
) -> None:
    """A failed grading policy is not in the node map and its outline is cleared, so an update offers it again."""
    user_id = cast(int, current_user.id)
    kept = await create_storyboard_course(
        await create_stored_change_set(session, user_id), COURSE_KEY, create_applied({}), session
    )  # positive control: the grading stays when its change was applied
    change_set = await create_stored_change_set(session, user_id)
    applied = create_applied({GRADING_POLICY_NODE_KEY: AppliedChangeStatus.FAILED})

    course = await create_storyboard_course(change_set, "course-v1:Edly+P102+2026", applied, session)

    assert kept.applied_outline["grading"] is not None
    assert GRADING_POLICY_NODE_KEY not in course.node_map
    assert course.applied_outline["grading"] is None


async def test_course_details_whose_change_failed_are_left_out_of_the_node_map(
    session: AsyncSession, current_user: User
) -> None:
    """A failed course-details change is not mapped, so an update offers the settings again."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    applied = create_applied({COURSE_DETAILS_NODE_KEY: AppliedChangeStatus.FAILED})

    course = await create_storyboard_course(change_set, COURSE_KEY, applied, session)

    assert COURSE_DETAILS_NODE_KEY not in course.node_map
    assert GRADING_POLICY_NODE_KEY in course.node_map


@pytest.mark.parametrize(
    ("failed", "expected"), [(False, ChangeSetStatus.APPLIED), (True, ChangeSetStatus.PARTLY_APPLIED)]
)
async def test_a_change_set_is_saved_applied_or_partly_applied_with_its_course(
    session: AsyncSession, current_user: User, failed: bool, expected: ChangeSetStatus
) -> None:
    """The status is saved with the course, partly applied when any change failed."""
    user_id = cast(int, current_user.id)
    change_set = await create_stored_change_set(session, user_id)
    change_set_id = cast(int, change_set.id)
    c2 = AppliedChangeStatus.FAILED if failed else AppliedChangeStatus.APPLIED

    await create_storyboard_course(change_set, COURSE_KEY, create_applied({"c2": c2}), session)
    session.expire_all()

    assert (await get_change_set_or_raise(change_set_id, user_id, session)).status == expected


async def test_a_change_set_cannot_be_applied_twice(session: AsyncSession, current_user: User) -> None:
    """A change set that already has its course is refused, and no second course is saved."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    applied = create_applied({})
    await create_storyboard_course(change_set, COURSE_KEY, applied, session)

    with pytest.raises(ChangeSetNotApplicable) as raised:
        await create_storyboard_course(change_set, "course-v1:Edly+P102+2026", applied, session)

    assert raised.value.change_set_id == change_set.id
    assert len((await session.exec(select(StoryboardCourse))).all()) == 1


@pytest.mark.parametrize("status", [status for status in ChangeSetStatus if status != ChangeSetStatus.PROPOSED])
async def test_a_change_set_that_is_not_proposed_is_refused(
    session: AsyncSession, current_user: User, status: ChangeSetStatus
) -> None:
    """Only a proposed change set is applied; the same change set applies while it is proposed."""
    user_id = cast(int, current_user.id)
    change_set = await create_stored_change_set(session, user_id)
    await set_change_set_status(change_set, status, session)

    with pytest.raises(ChangeSetNotApplicable):
        await create_storyboard_course(change_set, COURSE_KEY, create_applied({}), session)

    await set_change_set_status(change_set, ChangeSetStatus.PROPOSED, session)  # positive control
    await create_storyboard_course(change_set, COURSE_KEY, create_applied({}), session)


async def test_an_update_change_set_does_not_build_a_course(session: AsyncSession, current_user: User) -> None:
    """A change set that updates a course is refused, while one that creates a course is accepted."""
    user_id = cast(int, current_user.id)
    update_set = await create_stored_change_set(session, user_id, ChangeSetKind.UPDATE)

    with pytest.raises(ChangeSetNotApplicable):
        await create_storyboard_course(update_set, COURSE_KEY, create_applied({}), session)

    create_set = await create_stored_change_set(session, user_id)
    assert (await create_storyboard_course(create_set, COURSE_KEY, create_applied({}), session)).id is not None


async def test_a_proposed_change_set_that_already_points_to_a_course_is_refused(
    session: AsyncSession, current_user: User
) -> None:
    """A proposed change set holding a course id, as after an interrupted apply, is not applied again."""
    first = await create_stored_change_set(session, cast(int, current_user.id))
    course = await create_storyboard_course(first, COURSE_KEY, create_applied({}), session)
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    change_set.storyboard_course_id = course.id

    with pytest.raises(ChangeSetNotApplicable):
        await create_storyboard_course(change_set, "course-v1:Edly+P102+2026", create_applied({}), session)

    change_set.storyboard_course_id = None  # positive control
    await create_storyboard_course(change_set, "course-v1:Edly+P102+2026", create_applied({}), session)


COURSE_URL = "https://studio.example.com/course/course-v1:Edly+P101+2026"
QUESTION = StoryboardFlag(kind=FlagKind.CONFLICT, severity=FlagSeverity.CRITICAL, message="Which date is right?")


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
    index: int, statuses: dict[str, AppliedChangeStatus] | None = None, flags: list[StoryboardFlag] | None = None
) -> WrittenChunk:
    """Create the result of writing a chunk: the module's changes, each applied unless a status says otherwise."""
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


async def write_chunk(
    change_set: StoryboardChangeSet, course: StoryboardCourse, written: WrittenChunk, session: AsyncSession
) -> None:
    """Move a chunk to writing, then write it."""
    await set_chunk_writing_or_raise(change_set, written.index, session)
    await set_chunk_written(change_set, course, written, session)


async def test_a_planned_change_set_keeps_its_chunks_and_shared_parts(
    session: AsyncSession, current_user: User
) -> None:
    """A planned change set is a proposed creation with no changes yet, and keeps its chunks and shared parts."""
    user_id = cast(int, current_user.id)

    change_set_id = cast(int, (await create_planned(session, user_id)).id)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)

    assert (stored.kind, stored.status) == (ChangeSetKind.CREATE, ChangeSetStatus.PROPOSED)
    assert stored.changes == []
    assert stored.shared_parts == ["12.6"]
    assert get_chunks(stored) == create_chunks()
    assert [chunk.status for chunk in get_chunks(stored)] == [ChunkStatus.PENDING, ChunkStatus.PENDING]
    assert stored.revisions == [{"document_id": 12, "revision": "rev-1"}]
    assert stored.outline == create_outline_of_two_components().model_dump(mode="json")
    assert get_next_chunk_index_or_none(stored) == 0


async def test_a_change_set_saved_before_chunks_loads_with_none(session: AsyncSession, current_user: User) -> None:
    """A change set with no chunks stored has none, and no chunk is next."""
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    change_set_id = cast(int, change_set.id)
    assert get_chunks(change_set) == []  # the default of a change set saved without chunks
    await session.exec(
        update(StoryboardChangeSet).where(col(StoryboardChangeSet.id) == change_set_id).values(chunks=None)
    )
    session.expire_all()

    stored = await get_change_set_or_raise(change_set_id, cast(int, current_user.id), session)

    assert stored.chunks is None
    assert get_chunks(stored) == []
    assert get_next_chunk_index_or_none(stored) is None


async def test_building_a_course_saves_the_course_with_no_block_and_moves_to_building(
    session: AsyncSession, current_user: User
) -> None:
    """The course row keeps the address and the whole outline minus its nodes, and the change set points to it."""
    user_id = cast(int, current_user.id)

    change_set, course = await create_building(session, user_id)
    change_set_id, course_id = cast(int, change_set.id), cast(int, course.id)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)
    course = cast(StoryboardCourse, await session.get(StoryboardCourse, course_id))

    assert stored.status == ChangeSetStatus.BUILDING
    assert stored.storyboard_course_id == course_id
    assert (course.course_key, course.url, course.publishing_plugin) == (COURSE_KEY, COURSE_URL, "openedx")
    assert course.node_map == {}
    assert course.document_ids == [12]
    assert course.revisions == stored.revisions
    assert course.applied_outline["sections"] == []
    assert course.applied_outline["grading"] is None


async def test_a_change_set_without_chunks_cannot_start_a_building_course(
    session: AsyncSession, current_user: User
) -> None:
    """A change set saved before chunks is refused, while a planned one is accepted."""
    user_id = cast(int, current_user.id)
    created = CreatedCourse(COURSE_KEY, COURSE_URL, True)
    old = await create_stored_change_set(session, user_id)

    with pytest.raises(ChangeSetNotApplicable) as raised:
        await create_building_course(old, created, session)

    assert raised.value.change_set_id == old.id
    assert old.status == ChangeSetStatus.PROPOSED
    planned = await create_planned(session, user_id)
    assert (await create_building_course(planned, created, session)).id is not None  # positive control


async def test_a_chunk_is_written_only_after_every_earlier_chunk(session: AsyncSession, current_user: User) -> None:
    """The second chunk waits for the first, which is marked writing; the chunks stay in order."""
    change_set, course = await create_building(session, cast(int, current_user.id))

    with pytest.raises(ChunkNotWritable) as raised:
        await set_chunk_writing_or_raise(change_set, 1, session)

    assert (raised.value.change_set_id, raised.value.index) == (change_set.id, 1)
    assert [chunk.status for chunk in get_chunks(change_set)] == [ChunkStatus.PENDING, ChunkStatus.PENDING]
    await set_chunk_writing_or_raise(change_set, 0, session)  # positive control
    assert get_chunks(change_set)[0].status == ChunkStatus.WRITING
    await set_chunk_written(change_set, course, create_written_chunk(0), session)
    await set_chunk_writing_or_raise(change_set, 1, session)
    assert get_chunks(change_set)[1].status == ChunkStatus.WRITING


async def test_a_chunk_of_a_change_set_not_building_is_not_writable(session: AsyncSession, current_user: User) -> None:
    """A planned change set has no course yet, so no chunk is written, until it is building."""
    change_set = await create_planned(session, cast(int, current_user.id))

    with pytest.raises(ChunkNotWritable):
        await set_chunk_writing_or_raise(change_set, 0, session)

    await create_building_course(change_set, CreatedCourse(COURSE_KEY, COURSE_URL, True), session)
    await set_chunk_writing_or_raise(change_set, 0, session)  # positive control


async def test_a_chunk_being_written_cannot_be_written_again(session: AsyncSession, current_user: User) -> None:
    """A chunk found writing is refused, and is written only once it goes back to pending."""
    change_set, _ = await create_building(session, cast(int, current_user.id))
    await set_chunk_writing_or_raise(change_set, 0, session)

    with pytest.raises(ChunkNotWritable) as raised:
        await set_chunk_writing_or_raise(change_set, 0, session)

    assert (raised.value.change_set_id, raised.value.index) == (change_set.id, 0)
    await set_chunk_pending(change_set, 0, session)  # positive control
    await set_chunk_writing_or_raise(change_set, 0, session)


async def test_a_written_chunk_adds_its_blocks_flags_and_outline(session: AsyncSession, current_user: User) -> None:
    """The node map holds only the blocks that exist, and the chunk keeps its flag count and failed changes."""
    user_id = cast(int, current_user.id)
    change_set, course = await create_building(session, user_id)
    change_set_id, course_id = cast(int, change_set.id), cast(int, course.id)
    await write_chunk(change_set, course, create_written_chunk(0), session)
    written = create_written_chunk(1, {"c2": AppliedChangeStatus.FAILED}, [QUESTION])

    await write_chunk(change_set, course, written, session)
    session.expire_all()
    stored = await get_change_set_or_raise(change_set_id, user_id, session)
    stored_course = cast(StoryboardCourse, await session.get(StoryboardCourse, course_id))

    assert set(stored_course.node_map) == {"section-1", "subsection-1", "u1", "c1"}
    assert stored_course.node_map["c1"] == {"locator": "block-c1", "fingerprint": "fp-c1", "status": "applied"}
    assert [component["key"] for component in get_first_unit(stored_course.applied_outline)["components"]] == ["c1"]
    assert stored_course.applied_outline["sections"][0]["key"] == "section-1"
    assert [change["node_key"] for change in stored.changes] == ["section-1", "subsection-1", "u1", "c1", "c2"]
    assert [flag["message"] for flag in stored.flags] == ["No end date.", "Which date is right?"]
    assert stored.element_texts == {
        "12.5": "Plants make glucose.",
        "12.0": "Text of chunk 0.",
        "12.1": "Text of chunk 1.",
    }
    first, second = get_chunks(stored)
    assert (first.status, first.flags_end, first.failed_nodes) == (ChunkStatus.WRITTEN, 1, [])
    assert (second.status, second.flags_end) == (ChunkStatus.WRITTEN, 2)
    assert [(node.key, node.reason) for node in second.failed_nodes] == [("c2", "Studio refused it.")]
    assert stored.outline == written.outline.model_dump(mode="json")


@pytest.mark.parametrize(
    ("failed", "expected"), [(False, ChangeSetStatus.APPLIED), (True, ChangeSetStatus.PARTLY_APPLIED)]
)
async def test_the_last_written_chunk_applies_the_change_set_or_marks_it_partly_applied(
    session: AsyncSession, current_user: User, failed: bool, expected: ChangeSetStatus
) -> None:
    """The change set stays building until its last chunk is written, then it is applied or partly applied."""
    change_set, course = await create_building(session, cast(int, current_user.id))
    await write_chunk(change_set, course, create_written_chunk(0), session)
    assert change_set.status == ChangeSetStatus.BUILDING
    assert get_next_chunk_index_or_none(change_set) == 1
    statuses = {"c2": AppliedChangeStatus.FAILED} if failed else {}

    await write_chunk(change_set, course, create_written_chunk(1, statuses), session)

    assert change_set.status == expected
    assert get_next_chunk_index_or_none(change_set) is None


async def test_a_chunk_that_wrote_nothing_goes_back_to_pending(session: AsyncSession, current_user: User) -> None:
    """A chunk put back keeps no block, and a chunk that is not writing is refused."""
    change_set, _ = await create_building(session, cast(int, current_user.id))

    with pytest.raises(ChunkNotWritable):
        await set_chunk_pending(change_set, 0, session)

    await set_chunk_writing_or_raise(change_set, 0, session)
    await set_chunk_pending(change_set, 0, session)
    assert get_chunks(change_set)[0].status == ChunkStatus.PENDING
    assert get_next_chunk_index_or_none(change_set) == 0


async def test_a_chunk_that_is_not_writing_is_not_written(session: AsyncSession, current_user: User) -> None:
    """A chunk is written only from writing, so a pending chunk is refused and nothing is saved."""
    change_set, course = await create_building(session, cast(int, current_user.id))

    with pytest.raises(ChunkNotWritable):
        await set_chunk_written(change_set, course, create_written_chunk(0), session)

    assert change_set.status == ChangeSetStatus.BUILDING
    assert get_chunks(change_set)[0].status == ChunkStatus.PENDING


async def test_waiting_questions_are_kept_on_the_chunk_and_cleared_once_it_is_written(
    session: AsyncSession, current_user: User
) -> None:
    """A pending chunk keeps the critical flags it waits on until it is written."""
    change_set, course = await create_building(session, cast(int, current_user.id))

    await set_chunk_waiting(change_set, 0, [QUESTION], session)
    assert get_chunks(change_set)[0].critical_flags == [QUESTION]
    assert get_chunks(change_set)[0].status == ChunkStatus.PENDING

    await write_chunk(change_set, course, create_written_chunk(0), session)
    assert get_chunks(change_set)[0].critical_flags == []
    assert get_chunks(change_set)[1].critical_flags == []
    with pytest.raises(ChunkNotWritable):
        await set_chunk_waiting(change_set, 0, [QUESTION], session)  # a written chunk waits for nothing


async def test_the_building_change_set_is_found_by_the_same_documents_in_order(
    session: AsyncSession, current_user: User
) -> None:
    """The latest building change set of the author whose revisions name the same documents, in that order."""
    user_id = cast(int, current_user.id)
    older, _ = await create_building(session, user_id)
    newer, _ = await create_building(session, user_id, "course-v1:Edly+P104+2026")
    other = await create_planned(session, user_id, [13])
    await create_building_course(other, CreatedCourse("course-v1:Edly+P103+2026", COURSE_URL, True), session)
    both, _ = await create_building(session, user_id, "course-v1:Edly+P105+2026", [12, 13])

    found = await get_building_change_set_or_none(user_id, [12], session)

    assert found is not None and found.id == newer.id and found.id != older.id
    assert (await get_building_change_set_or_none(user_id, [13], session)) == other
    assert await get_building_change_set_or_none(user_id, [12, 13], session) == both
    assert await get_building_change_set_or_none(user_id, [13, 12], session) is None
    assert await get_building_change_set_or_none(user_id + 1, [12], session) is None


async def test_a_change_set_that_is_not_building_is_not_found_as_building(
    session: AsyncSession, current_user: User
) -> None:
    """A planned or finished change set is not the one being built."""
    user_id = cast(int, current_user.id)
    await create_planned(session, user_id)
    change_set, _ = await create_building(session, user_id)

    assert (await get_building_change_set_or_none(user_id, [12], session)) == change_set
    await set_change_set_status(change_set, ChangeSetStatus.STALE, session)
    assert await get_building_change_set_or_none(user_id, [12], session) is None
