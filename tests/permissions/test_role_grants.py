"""Tests for listing the active role grants of users and groups across roles."""

from datetime import datetime, timedelta, timezone

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.enums import AssigneeType, GrantSource
from sparkth.core.permissions.grants import assign_default_roles, get_role_grant_page
from sparkth.core.permissions.types import RoleGrant, RoleGrantPage
from sparkth.lib.testing import add_group_role_assignment, add_role_assignment, make_role, make_user

FIRST_DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def test_lists_user_and_group_grants_newest_first(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    user_assignment = await add_role_assignment(session, sara, grader, "global", None)
    user_assignment.created_at = FIRST_DAY
    group_assignment = await add_group_role_assignment(session, "cs-staff", grader, "plugin", "openedx")
    group_assignment.created_at = FIRST_DAY + timedelta(days=1)
    await session.flush()
    await session.refresh(user_assignment)
    await session.refresh(group_assignment)

    grants = (await get_role_grant_page(None, session, limit=10, offset=0)).grants

    assert group_assignment.id is not None and user_assignment.id is not None
    assert sara.id is not None and grader.id is not None
    assert grants == [
        RoleGrant(
            id=group_assignment.id,
            assignee_type=AssigneeType.GROUP,
            assignee_id=group_assignment.group_id,
            assignee_name="cs-staff",
            role_id=grader.id,
            role_name="grader",
            scope="plugin",
            scope_object_id="openedx",
            source=GrantSource.GRANTED_BY_USER,
            assigned_at=group_assignment.created_at,
        ),
        RoleGrant(
            id=user_assignment.id,
            assignee_type=AssigneeType.USER,
            assignee_id=sara.id,
            assignee_name=sara.name,
            role_id=grader.id,
            role_name="grader",
            scope="global",
            scope_object_id=None,
            source=GrantSource.GRANTED_BY_USER,
            assigned_at=user_assignment.created_at,
        ),
    ]


async def test_keeps_only_the_grants_of_the_roles_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    await add_group_role_assignment(session, "cs-staff", editor, "global", None)
    assert grader.id is not None

    grants = (await get_role_grant_page({grader.id}, session, limit=10, offset=0)).grants

    assert [(grant.assignee_type, grant.role_name) for grant in grants] == [(AssigneeType.USER, "grader")]


async def test_leaves_out_revoked_grants_and_grants_to_deleted_users(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    revoked = await add_role_assignment(session, sara, grader, "global", None)
    revoked.is_deleted = True
    deleted_user = await make_user(session, "gone")
    await add_role_assignment(session, deleted_user, grader, "global", None)
    deleted_user.is_deleted = True
    revoked_from_group = await add_group_role_assignment(session, "cs-staff", grader, "global", None)
    revoked_from_group.is_deleted = True
    await session.flush()

    assert await get_role_grant_page(None, session, limit=10, offset=0) == RoleGrantPage(grants=[], total=0)


async def test_returns_one_page_with_the_total_of_all_pages(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    assignments = []
    for day, username in enumerate(["first", "second", "third"]):
        assignment = await add_role_assignment(session, await make_user(session, username), grader, "global", None)
        assignment.created_at = FIRST_DAY + timedelta(days=day)
        assignments.append(assignment)
    await session.flush()

    page = await get_role_grant_page(None, session, limit=1, offset=1)

    assert [grant.id for grant in page.grants] == [assignments[1].id]
    assert page.total == 3


async def test_orders_grants_given_at_the_same_time_by_assignee_type_then_newest_id(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    first_user = await add_role_assignment(session, await make_user(session, "first"), grader, "global", None)
    second_user = await add_role_assignment(session, await make_user(session, "second"), grader, "global", None)
    group = await add_group_role_assignment(session, "cs-staff", grader, "global", None)
    for assignment in (first_user, second_user, group):
        assignment.created_at = FIRST_DAY
    await session.flush()

    grants = (await get_role_grant_page(None, session, limit=10, offset=0)).grants

    assert [(grant.assignee_type, grant.id) for grant in grants] == [
        (AssigneeType.GROUP, group.id),
        (AssigneeType.USER, second_user.id),
        (AssigneeType.USER, first_user.id),
    ]


async def test_totals_only_the_active_grants_of_the_roles_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_group_role_assignment(session, "cs-staff", grader, "global", None)
    await add_role_assignment(session, sara, editor, "global", None)
    revoked = await add_role_assignment(session, await make_user(session, "omar"), grader, "global", None)
    revoked.is_deleted = True
    await session.flush()
    assert grader.id is not None

    assert (await get_role_grant_page(None, session, limit=1, offset=0)).total == 3
    assert (await get_role_grant_page({grader.id}, session, limit=1, offset=0)).total == 2


async def test_a_page_past_the_last_one_is_empty_with_a_total_of_zero(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    await add_role_assignment(session, await make_user(session, "sara"), grader, "global", None)

    assert await get_role_grant_page(None, session, limit=10, offset=5) == RoleGrantPage(grants=[], total=0)


async def test_keeps_only_the_grants_at_the_scope_kind_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, sara, grader, "plugin", "openedx")
    await add_group_role_assignment(session, "cs-staff", grader, "plugin", "pxc")

    page = await get_role_grant_page(None, session, scope="plugin", limit=10, offset=0)

    assert sorted(grant.scope_object_id or "" for grant in page.grants) == ["openedx", "pxc"]
    assert page.total == 2


async def test_keeps_only_the_grants_whose_assignee_name_contains_the_search(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    sara.name = "Sara Ahmed"
    omar = await make_user(session, "omar")
    omar.name = "Omar Farooq"
    await add_role_assignment(session, sara, grader, "global", None)
    await add_role_assignment(session, omar, grader, "global", None)
    await add_group_role_assignment(session, "Sarah's team", grader, "global", None)
    await session.flush()

    page = await get_role_grant_page(None, session, search="SARA", limit=10, offset=0)

    assert sorted(grant.assignee_name for grant in page.grants) == ["Sara Ahmed", "Sarah's team"]
    assert page.total == 2


async def test_search_matches_a_percent_sign_literally(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    await add_group_role_assignment(session, "100% remote", grader, "global", None)
    await add_group_role_assignment(session, "cs-staff", grader, "global", None)

    page = await get_role_grant_page(None, session, search="%", limit=10, offset=0)

    assert [grant.assignee_name for grant in page.grants] == ["100% remote"]


async def test_marks_only_the_roles_given_at_sign_up_as_granted_by_the_system(session: AsyncSession) -> None:
    sparkth_user = await make_role(session, SPARKTH_USER_ROLE, [])
    plugin_user = await make_role(session, PLUGIN_USER_ROLE, [])
    sara = await make_user(session, "sara")
    omar = await make_user(session, "omar")
    assert sara.id is not None
    await assign_default_roles(sara.id, session)
    await add_role_assignment(session, sara, sparkth_user, "user", str(omar.id))
    await add_role_assignment(session, sara, plugin_user, "plugin", "pxc")
    await add_group_role_assignment(session, "cs-staff", plugin_user, "global", None)
    await add_role_assignment(session, sara, await make_role(session, "grader", []), "global", None)

    page = await get_role_grant_page(None, session, limit=10, offset=0)

    assert {
        (grant.assignee_type, grant.role_name, grant.scope, grant.scope_object_id, grant.source)
        for grant in page.grants
    } == {
        (AssigneeType.USER, SPARKTH_USER_ROLE, "user", str(sara.id), GrantSource.GRANTED_BY_SYSTEM),
        (AssigneeType.USER, PLUGIN_USER_ROLE, "global", None, GrantSource.GRANTED_BY_SYSTEM),
        (AssigneeType.USER, SPARKTH_USER_ROLE, "user", str(omar.id), GrantSource.GRANTED_BY_USER),
        (AssigneeType.USER, PLUGIN_USER_ROLE, "plugin", "pxc", GrantSource.GRANTED_BY_USER),
        (AssigneeType.GROUP, PLUGIN_USER_ROLE, "global", None, GrantSource.GRANTED_BY_USER),
        (AssigneeType.USER, "grader", "global", None, GrantSource.GRANTED_BY_USER),
    }


async def test_lists_the_grants_given_by_the_system_after_the_others(session: AsyncSession) -> None:
    await make_role(session, SPARKTH_USER_ROLE, [])
    await make_role(session, PLUGIN_USER_ROLE, [])
    sara = await make_user(session, "sara")
    assert sara.id is not None
    given_by_someone = await add_role_assignment(session, sara, await make_role(session, "grader", []), "global", None)
    given_by_someone.created_at = FIRST_DAY
    await session.flush()
    await assign_default_roles(sara.id, session)

    page = await get_role_grant_page(None, session, limit=10, offset=0)

    assert [grant.source for grant in page.grants] == [
        GrantSource.GRANTED_BY_USER,
        GrantSource.GRANTED_BY_SYSTEM,
        GrantSource.GRANTED_BY_SYSTEM,
    ]
    assert page.total == 3
