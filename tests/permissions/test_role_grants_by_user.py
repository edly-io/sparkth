"""Tests for listing the active role grants of each user, a page of users at a time."""

from datetime import datetime, timedelta, timezone

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.enums import GrantSource
from sparkth.core.permissions.grants import assign_default_roles, get_role_grants_by_user
from sparkth.core.permissions.models import Group, Role, RoleAssignment
from sparkth.core.permissions.types import GroupRoleGrant, UserRoleGrant
from sparkth.lib.testing import (
    add_group_role_assignment,
    add_role_assignment,
    assign_through_group,
    make_role,
    make_user,
)

FIRST_DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def make_default_roles(session: AsyncSession) -> Role:
    """Create the two roles every account is given.

    Args:
        session: The database session to write with.

    Returns:
        The plugin user role.
    """
    await make_role(session, SPARKTH_USER_ROLE, [])
    return await make_role(session, PLUGIN_USER_ROLE, [])


async def give_role_on_day(session: AsyncSession, user: User, role: Role, day: int) -> RoleAssignment:
    """Give a user a role globally, dated ``day`` days after the first day.

    Args:
        session: The database session to write with.
        user: The user to give the role to.
        role: The role to give.
        day: How many days after the first day the role was given.

    Returns:
        The new assignment, as stored.
    """
    assignment = await add_role_assignment(session, user, role, "global", None)
    assignment.created_at = FIRST_DAY + timedelta(days=day)
    await session.flush()
    await session.refresh(assignment)
    return assignment


async def test_lists_a_role_given_to_a_person_and_one_held_through_a_group(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    direct = await give_role_on_day(session, sara, grader, 5)
    membership, group_assignment = await assign_through_group(session, sara, editor, "plugin", "openedx")
    group_assignment.created_at = FIRST_DAY
    membership.created_at = FIRST_DAY + timedelta(days=2)
    await session.flush()
    await session.refresh(membership)
    group = await session.get(Group, membership.group_id)

    page = await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)

    assert sara.id is not None and grader.id is not None and editor.id is not None
    assert direct.id is not None and group_assignment.id is not None and group is not None
    assert page.total == 1
    assert page.grants == [
        UserRoleGrant(
            id=direct.id,
            assignee_id=sara.id,
            assignee_name=sara.name,
            assignee_username="sara",
            role_id=grader.id,
            role_name="grader",
            scope="global",
            scope_object_id=None,
            source=GrantSource.GRANTED_BY_USER,
            assigned_at=direct.created_at,
        ),
        GroupRoleGrant(
            id=group_assignment.id,
            assignee_id=sara.id,
            assignee_name=sara.name,
            assignee_username="sara",
            role_id=editor.id,
            role_name="editor",
            scope="plugin",
            scope_object_id="openedx",
            source=GrantSource.GRANTED_BY_GROUP,
            assigned_at=membership.created_at,
            group_id=membership.group_id,
            group_name=group.name,
        ),
    ]


async def test_a_member_holds_a_groups_role_since_the_group_was_given_it_when_they_joined_first(
    session: AsyncSession,
) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    membership, group_assignment = await assign_through_group(session, sara, grader, "global", None)
    membership.created_at = FIRST_DAY
    group_assignment.created_at = FIRST_DAY + timedelta(days=3)
    await session.flush()
    await session.refresh(group_assignment)

    grants = (await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)).grants

    assert [grant.assigned_at for grant in grants] == [group_assignment.created_at]


async def test_returns_whole_people_a_page_at_a_time_with_the_total_of_people(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    for day, username in enumerate(("first", "second", "third")):
        user = await make_user(session, username)
        await give_role_on_day(session, user, grader, day)
        await give_role_on_day(session, user, editor, day)

    first_page = await get_role_grants_by_user(None, None, None, limit=2, offset=0, session=session)
    second_page = await get_role_grants_by_user(None, None, None, limit=2, offset=2, session=session)

    assert first_page.total == second_page.total == 3
    assert [grant.assignee_username for grant in first_page.grants] == ["third", "third", "second", "second"]
    assert [grant.assignee_username for grant in second_page.grants] == ["first", "first"]


async def test_lists_people_with_only_system_granted_roles_after_the_others(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    await make_default_roles(session)
    newcomer = await make_user(session, "newcomer")
    sara = await make_user(session, "sara")
    assert newcomer.id is not None and sara.id is not None
    await assign_default_roles(newcomer.id, session)
    await assign_default_roles(sara.id, session)
    await give_role_on_day(session, sara, grader, 0)

    page = await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)

    assert [grant.assignee_username for grant in page.grants] == ["sara", "sara", "sara", "newcomer", "newcomer"]
    assert page.total == 2


async def test_lists_a_person_with_only_a_group_role_among_those_given_a_role(session: AsyncSession) -> None:
    await make_default_roles(session)
    grader = await make_role(session, "grader", [])
    newcomer = await make_user(session, "newcomer")
    member = await make_user(session, "member")
    assert newcomer.id is not None
    await assign_default_roles(newcomer.id, session)
    await assign_through_group(session, member, grader, "global", None)

    grants = (await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)).grants

    assert [grant.assignee_username for grant in grants] == ["member", "newcomer", "newcomer"]


async def test_lists_people_given_a_role_at_the_same_time_newest_account_first(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    older = await make_user(session, "older")
    newer = await make_user(session, "newer")
    await give_role_on_day(session, older, grader, 0)
    await give_role_on_day(session, newer, grader, 0)

    page = await get_role_grants_by_user(None, None, None, limit=1, offset=0, session=session)

    assert [grant.assignee_username for grant in page.grants] == ["newer"]
    assert page.total == 2


async def test_lists_a_persons_given_roles_then_group_roles_then_system_roles(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    await make_default_roles(session)
    sara = await make_user(session, "sara")
    assert sara.id is not None
    await assign_default_roles(sara.id, session)
    await assign_through_group(session, sara, editor, "global", None)
    await give_role_on_day(session, sara, grader, 0)

    grants = (await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)).grants

    assert [grant.source for grant in grants] == [
        GrantSource.GRANTED_BY_USER,
        GrantSource.GRANTED_BY_GROUP,
        GrantSource.GRANTED_BY_SYSTEM,
        GrantSource.GRANTED_BY_SYSTEM,
    ]


async def test_a_group_without_members_adds_no_one(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    await add_group_role_assignment(session, "cs-staff", grader, "global", None)

    page = await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)

    assert page.grants == []
    assert page.total == 0


async def test_leaves_out_revoked_roles_left_groups_and_deleted_users(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    sara = await make_user(session, "sara")
    gone = await make_user(session, "gone")
    kept = await give_role_on_day(session, sara, grader, 0)
    revoked = await add_role_assignment(session, sara, editor, "global", None)
    revoked.soft_delete()
    left_membership, _ = await assign_through_group(session, sara, editor, "plugin", "openedx")
    left_membership.soft_delete()
    _, revoked_from_group = await assign_through_group(session, sara, editor, "plugin", "pxc")
    revoked_from_group.soft_delete()
    await give_role_on_day(session, gone, grader, 0)
    gone.soft_delete()
    await session.flush()

    page = await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)

    assert [grant.id for grant in page.grants] == [kept.id]
    assert page.total == 1


async def test_keeps_only_the_roles_asked_for_given_directly_or_through_a_group(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    editor = await make_role(session, "editor", [])
    viewer = await make_role(session, "viewer", [])
    sara = await make_user(session, "sara")
    omar = await make_user(session, "omar")
    await give_role_on_day(session, sara, grader, 0)
    await assign_through_group(session, sara, editor, "global", None)
    await give_role_on_day(session, sara, viewer, 0)
    await give_role_on_day(session, omar, viewer, 0)
    assert grader.id is not None and editor.id is not None

    page = await get_role_grants_by_user({grader.id, editor.id}, None, None, limit=10, offset=0, session=session)

    assert {(grant.assignee_username, grant.role_name) for grant in page.grants} == {
        ("sara", "grader"),
        ("sara", "editor"),
    }
    assert page.total == 1


async def test_keeps_only_the_roles_at_the_scope_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    at_plugin = await add_role_assignment(session, sara, grader, "plugin", "openedx")

    page = await get_role_grants_by_user(None, scopes=["plugin"], search=None, limit=10, offset=0, session=session)

    assert [grant.id for grant in page.grants] == [at_plugin.id]


async def test_keeps_the_roles_at_any_of_the_scopes_asked_for(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    await add_role_assignment(session, sara, grader, "global", None)
    at_plugin = await add_role_assignment(session, sara, grader, "plugin", "openedx")
    at_user = await add_role_assignment(session, sara, grader, "user", str(sara.id))

    page = await get_role_grants_by_user(
        None, scopes=["plugin", "user"], search=None, limit=10, offset=0, session=session
    )

    assert {grant.id for grant in page.grants} == {at_plugin.id, at_user.id}


async def test_keeps_only_the_people_whose_name_contains_the_search(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    sara = await make_user(session, "sara")
    omar = await make_user(session, "omar")
    sara.name = "Sara Ahmed"
    omar.name = "Omar Farooq"
    await give_role_on_day(session, sara, grader, 0)
    await give_role_on_day(session, omar, grader, 0)

    page = await get_role_grants_by_user(None, scopes=None, search="AHM", limit=10, offset=0, session=session)

    assert [grant.assignee_name for grant in page.grants] == ["Sara Ahmed"]
    assert page.total == 1


async def test_keeps_the_people_whose_name_contains_every_word_of_the_search(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    for username, name in (("sara", "Sara Ahmed"), ("sana", "Sana Ahmed"), ("omar", "Omar Farooq")):
        user = await make_user(session, username)
        user.name = name
        await give_role_on_day(session, user, grader, 0)

    page = await get_role_grants_by_user(None, scopes=None, search="ahmed SAR", limit=10, offset=0, session=session)

    assert [grant.assignee_name for grant in page.grants] == ["Sara Ahmed"]


async def test_search_matches_a_percent_sign_literally(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    remote = await make_user(session, "remote")
    remote.name = "100% remote"
    await give_role_on_day(session, remote, grader, 0)
    await give_role_on_day(session, await make_user(session, "sara"), grader, 0)

    page = await get_role_grants_by_user(None, scopes=None, search="%", limit=10, offset=0, session=session)

    assert [grant.assignee_name for grant in page.grants] == ["100% remote"]


async def test_marks_only_the_roles_given_at_sign_up_as_granted_by_the_system(session: AsyncSession) -> None:
    plugin_user = await make_default_roles(session)
    sparkth_user = (await session.exec(select(Role).where(Role.name == SPARKTH_USER_ROLE))).one()
    sara = await make_user(session, "sara")
    omar = await make_user(session, "omar")
    assert sara.id is not None
    await assign_default_roles(sara.id, session)
    await add_role_assignment(session, sara, sparkth_user, "user", str(omar.id))
    await add_role_assignment(session, sara, plugin_user, "plugin", "pxc")

    grants = (await get_role_grants_by_user(None, None, None, limit=10, offset=0, session=session)).grants

    assert {(grant.role_name, grant.scope, grant.scope_object_id, grant.source) for grant in grants} == {
        (SPARKTH_USER_ROLE, "user", str(sara.id), GrantSource.GRANTED_BY_SYSTEM),
        (PLUGIN_USER_ROLE, "global", None, GrantSource.GRANTED_BY_SYSTEM),
        (SPARKTH_USER_ROLE, "user", str(omar.id), GrantSource.GRANTED_BY_USER),
        (PLUGIN_USER_ROLE, "plugin", "pxc", GrantSource.GRANTED_BY_USER),
    }


async def test_a_default_role_held_through_a_group_is_not_granted_by_the_system(session: AsyncSession) -> None:
    plugin_user = await make_default_roles(session)
    sara = await make_user(session, "sara")
    assert sara.id is not None and plugin_user.id is not None
    await assign_default_roles(sara.id, session)
    await assign_through_group(session, sara, plugin_user, "global", None)

    grants = (await get_role_grants_by_user({plugin_user.id}, None, None, limit=10, offset=0, session=session)).grants

    assert [grant.source for grant in grants] == [GrantSource.GRANTED_BY_GROUP, GrantSource.GRANTED_BY_SYSTEM]


async def test_a_page_past_the_last_person_is_empty_with_a_total_of_zero(session: AsyncSession) -> None:
    grader = await make_role(session, "grader", [])
    await give_role_on_day(session, await make_user(session, "sara"), grader, 0)

    page = await get_role_grants_by_user(None, None, None, limit=10, offset=5, session=session)

    assert page.grants == []
    assert page.total == 0
