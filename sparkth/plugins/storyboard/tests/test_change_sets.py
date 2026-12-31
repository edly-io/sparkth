from typing import cast

import pytest
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import make_user
from sparkth.plugins.storyboard.change_sets import (
    create_change_set,
    create_storyboard_course,
    get_change_set_or_raise,
    set_change_set_status,
)
from sparkth.plugins.storyboard.constants import COURSE_DETAILS_NODE_KEY, GRADING_POLICY_NODE_KEY
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetKind,
    ChangeSetStatus,
    CourseNodeKind,
    FlagKind,
)
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable, ChangeSetNotFound
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseOutline, StoryboardFlag
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.tests.helpers import create_outline, create_outline_data, get_first_unit

pytestmark = pytest.mark.usefixtures("default_user_roles")

COURSE_KEY = "course-v1:Edly+P101+2026"
SETTINGS_KEYS = (COURSE_DETAILS_NODE_KEY, GRADING_POLICY_NODE_KEY)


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


def create_flags() -> list[StoryboardFlag]:
    """Create one flag the author must look at."""
    return [StoryboardFlag(kind=FlagKind.MISSING, message="No end date.")]


async def create_stored_change_set(
    session: AsyncSession, user_id: int, kind: ChangeSetKind = ChangeSetKind.CREATE
) -> StoryboardChangeSet:
    """Create a proposed change set of the two-component outline for the user."""
    return await create_change_set(
        kind,
        create_outline_of_two_components(),
        create_changes(),
        create_flags(),
        {"12.5": "Plants make glucose."},
        user_id,
        session,
    )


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
        {"kind": "missing", "message": "No end date.", "references": [], "node_key": None, "kept_node_key": None}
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
