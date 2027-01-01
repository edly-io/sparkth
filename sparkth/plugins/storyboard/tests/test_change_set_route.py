from typing import cast

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.testing import make_user, restrict_plugin_use
from sparkth.plugins.storyboard.change_sets import (
    get_storyboard_course_or_none,
    set_change_set_status,
    set_chunk_waiting,
)
from sparkth.plugins.storyboard.constants import COURSE_DETAILS_NODE_KEY, STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetStatus,
    CourseNodeKind,
    FlagKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.lib.schemas import (
    CourseChange,
    ResolvedAssignmentType,
    ResolvedGradingPolicy,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.models import StoryboardChangeSet
from sparkth.plugins.storyboard.tests.helpers import (
    COURSE_KEY,
    create_building,
    create_built_change_set,
    create_stored_change_set,
    create_written_chunk,
    set_written_chunk,
)

pytestmark = pytest.mark.usefixtures("default_user_roles")

URL = "/api/v1/storyboard/change-sets"
STUDIO_URL = "https://studio.example.com/course/course-v1:Edly+P101+2026"
ELEMENT_TEXTS = {"12.3": "Plants make glucose."}


@pytest.fixture
async def author(session: AsyncSession, current_user: User) -> User:
    """Create and commit the author row that the logged-in user stands for."""
    author = await make_user(session, "author")
    assert author.id == current_user.id  # the roles fixture and the logged-in user are user 1
    await session.commit()
    return author


def create_route_changes() -> list[CourseChange]:
    """Create the changes that add the course details, a section, a subsection, a unit and a text component."""
    return [
        CourseChange(action=ChangeAction.ADD, node_key=key, kind=kind, parent_key=parent_key)
        for key, kind, parent_key in (
            (COURSE_DETAILS_NODE_KEY, CourseNodeKind.COURSE_DETAILS, None),
            ("s1", CourseNodeKind.SECTION, None),
            ("ss1", CourseNodeKind.SUBSECTION, "s1"),
            ("u1", CourseNodeKind.UNIT, "ss1"),
            ("c1", CourseNodeKind.TEXT, "u1"),
        )
    ]


async def create_written_course_change_set(
    session: AsyncSession, user_id: int, statuses: dict[str, AppliedChangeStatus]
) -> StoryboardChangeSet:
    """Create a change set whose route changes are written in its two chunks with the given statuses."""
    change_set, course = await create_building(session, user_id)
    route_changes = create_route_changes()
    for index, changes in enumerate((route_changes[:1], route_changes[1:])):
        await set_written_chunk(change_set, course, create_written_chunk(index, statuses, changes=changes), session)
    return change_set


@pytest.mark.usefixtures("author")
async def test_the_owner_reads_a_change_sets_preview(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(
        session, cast(int, current_user.id), changes=create_route_changes(), element_texts=ELEMENT_TEXTS
    )

    response = await client.get(f"{URL}/{change_set.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == change_set.id
    assert (body["kind"], body["status"]) == ("create", "proposed")
    assert [c["node_key"] for c in body["changes"]] == [COURSE_DETAILS_NODE_KEY, "s1", "ss1", "u1", "c1"]
    assert [(f["kind"], f["message"]) for f in body["flags"]] == [("missing", "No end date.")]
    assert body["element_texts"]["12.3"] == "Plants make glucose."
    assert body["outline"]["writer"] == "openedx"
    assert body["decisions"] == {}
    assert body["destination_lms"] == "Open edX"
    assert body["course_key"] is None
    assert body["studio_url"] is None
    assert body["block_statuses"] == {}
    assert body["unsettled_parts"] == []


@pytest.mark.usefixtures("author")
async def test_a_preview_carries_the_text_each_grading_value_was_read_from(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    grading = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=40, weight_source_text="Homework is 40%.")],
        cutoffs=[],
    )
    change = CourseChange(
        action=ChangeAction.ADD, node_key="grading_policy", kind=CourseNodeKind.GRADING_POLICY, grading=grading
    )
    change_set = await create_stored_change_set(
        session, cast(int, current_user.id), changes=[change], element_texts=ELEMENT_TEXTS
    )

    response = await client.get(f"{URL}/{change_set.id}")

    assert response.status_code == 200
    stored = response.json()["changes"][0]["grading"]["assignment_types"][0]
    assert stored["weight_source_text"] == "Homework is 40%."


@pytest.mark.usefixtures("author")
async def test_an_applied_change_set_carries_its_course_key_and_each_blocks_status(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    applied = {
        COURSE_DETAILS_NODE_KEY: AppliedChangeStatus.APPLIED,
        "s1": AppliedChangeStatus.APPLIED,
        "ss1": AppliedChangeStatus.APPLIED,
        "u1": AppliedChangeStatus.DIFFERS,
        "c1": AppliedChangeStatus.NOT_VERIFIED,
    }
    change_set = await create_written_course_change_set(session, cast(int, current_user.id), applied)

    body = (await client.get(f"{URL}/{change_set.id}")).json()

    assert body["status"] == ChangeSetStatus.APPLIED
    assert body["course_key"] == COURSE_KEY
    assert body["block_statuses"] == {
        COURSE_DETAILS_NODE_KEY: "applied",
        "s1": "applied",
        "ss1": "applied",
        "u1": "differs",
        "c1": "not_verified",
    }
    assert body["unsettled_parts"] == [
        {"title": None, "unit_title": None, "kind": "unit", "status": "differs"},
        {"title": None, "unit_title": None, "kind": "text", "status": "not_verified"},
    ]


@pytest.mark.usefixtures("author")
async def test_a_failed_change_of_a_partly_applied_change_set_is_reported_failed(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    applied = {
        COURSE_DETAILS_NODE_KEY: AppliedChangeStatus.APPLIED,
        "s1": AppliedChangeStatus.APPLIED,
        "ss1": AppliedChangeStatus.APPLIED,
        "u1": AppliedChangeStatus.APPLIED,
        "c1": AppliedChangeStatus.FAILED,
    }
    change_set = await create_written_course_change_set(session, cast(int, current_user.id), applied)

    body = (await client.get(f"{URL}/{change_set.id}")).json()

    assert body["status"] == ChangeSetStatus.PARTLY_APPLIED
    assert body["block_statuses"] == {
        COURSE_DETAILS_NODE_KEY: "applied",
        "s1": "applied",
        "ss1": "applied",
        "u1": "applied",
        "c1": "failed",
    }
    assert body["unsettled_parts"] == [{"title": None, "unit_title": None, "kind": "text", "status": "failed"}]


@pytest.mark.usefixtures("author")
async def test_the_change_set_route_returns_the_course_card_fields(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    question = StoryboardFlag(kind=FlagKind.CONFLICT, severity=FlagSeverity.CRITICAL, message="Which date is right?")
    change_set = await create_built_change_set(
        session,
        cast(int, current_user.id),
        [
            [StoryboardFlag(kind=FlagKind.MISSING, message="No end date.")],
            [StoryboardFlag(kind=FlagKind.MISSING, message="No answer.", kept_node_key="problem-1")],
        ],
    )
    await set_chunk_waiting(change_set, 2, [question], session)

    body = (await client.get(f"{URL}/{change_set.id}")).json()

    assert body["status"] == ChangeSetStatus.BUILDING
    assert (body["course_title"], body["course_run"]) == ("Plants", "2026")
    assert (body["module_count"], body["modules_written"]) == (2, 1)
    assert [(q["kind"], q["severity"], q["message"]) for q in body["questions"]] == [
        ("conflict", "critical", "Which date is right?")
    ]
    assert body["review_groups"] == [
        {"module": None, "title": None, "items": [{"unit": None, "message": "No end date."}]},
        {"module": 1, "title": "Week 1", "items": [{"unit": "Light", "message": "No answer."}]},
    ]


@pytest.mark.usefixtures("author")
@pytest.mark.parametrize("status", [ChangeSetStatus.BUILDING, ChangeSetStatus.APPLIED])
async def test_a_change_set_with_a_course_carries_the_studio_url(
    status: ChangeSetStatus, client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    change_set = await create_built_change_set(session, cast(int, current_user.id), [[]])
    course = await get_storyboard_course_or_none(cast(int, change_set.storyboard_course_id), session)
    assert course is not None
    course.url = STUDIO_URL
    session.add(course)
    await set_change_set_status(change_set, status, session)

    body = (await client.get(f"{URL}/{change_set.id}")).json()

    assert body["status"] == status
    assert body["studio_url"] == STUDIO_URL


@pytest.mark.usefixtures("author")
async def test_another_authors_change_set_is_not_found(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    other_id = cast(int, (await make_user(session, "other")).id)
    own = await create_stored_change_set(
        session, cast(int, current_user.id), changes=create_route_changes(), element_texts=ELEMENT_TEXTS
    )
    others = await create_stored_change_set(
        session, other_id, changes=create_route_changes(), element_texts=ELEMENT_TEXTS
    )
    assert (await client.get(f"{URL}/{own.id}")).status_code == 200  # positive control: the owner reads theirs

    response = await client.get(f"{URL}/{others.id}")

    assert response.status_code == 404
    assert response.json() == {"detail": f"Change set {others.id} not found"}


@pytest.mark.usefixtures("author")
async def test_an_unknown_change_set_is_not_found(client: AsyncClient) -> None:
    response = await client.get(f"{URL}/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Change set 999 not found"}


@pytest.mark.usefixtures("author")
async def test_an_author_without_plugin_use_cannot_read_a_change_set(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(
        session, cast(int, current_user.id), changes=create_route_changes(), element_texts=ELEMENT_TEXTS
    )
    await restrict_plugin_use(session, None)

    response = await client.get(f"{URL}/{change_set.id}")

    assert response.status_code == 403


@pytest.mark.usefixtures("author")
async def test_an_author_granted_plugin_use_for_storyboard_can_read_a_change_set(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(
        session, cast(int, current_user.id), changes=create_route_changes(), element_texts=ELEMENT_TEXTS
    )
    await restrict_plugin_use(session, STORYBOARD_PLUGIN_NAME)

    response = await client.get(f"{URL}/{change_set.id}")

    assert response.status_code == 200
