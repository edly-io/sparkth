"""Tests for reading a role's assignments and a group's members and roles
(sparkth.core.permissions.role_assignments and sparkth.core.permissions.groups). Authored with LLM (Claude)
assistance."""

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions import groups
from sparkth.core.permissions.exceptions import RoleAssignmentNotFound, RoleNotFound
from sparkth.core.permissions.groups import (
    get_group_assignments_of_role,
    get_group_members,
    get_group_role_assignment,
    get_group_roles,
)
from sparkth.core.permissions.models import GroupMembership, RoleAssignment
from sparkth.core.permissions.role_assignments import (
    get_role_assignment,
    get_role_assignment_scopes,
    get_user_assignments_of_role,
)
from sparkth.core.permissions.scopes import GLOBAL, GROUP, ROLE
from sparkth.lib.testing import (
    add_group_role_assignment,
    add_role_assignment,
    assign_through_group,
    make_role,
    make_user,
)


async def test_get_group_members_returns_each_membership_with_its_user(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    group = await groups.create_group("cs-staff", None, session)
    assert alice.id is not None and bob.id is not None and group.id is not None
    await groups.add_group_member(alice.id, group.id, session)
    await groups.add_group_member(bob.id, group.id, session)
    pairs = await get_group_members(group.id, session, limit=50, offset=0)
    assert [(pair.membership.user_id, pair.user.username) for pair in pairs] == [
        (alice.id, "alice"),
        (bob.id, "bob"),
    ]


async def test_get_group_members_leaves_out_a_soft_deleted_user(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    group = await groups.create_group("cs-staff", None, session)
    assert alice.id is not None and bob.id is not None and group.id is not None
    await groups.add_group_member(alice.id, group.id, session)
    await groups.add_group_member(bob.id, group.id, session)
    alice.soft_delete()
    await session.flush()
    pairs = await get_group_members(group.id, session, limit=50, offset=0)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_group_members_leaves_out_a_membership_whose_user_does_not_exist(session: AsyncSession) -> None:
    bob = await make_user(session, "bob")
    group = await groups.create_group("cs-staff", None, session)
    assert bob.id is not None and group.id is not None
    await groups.add_group_member(bob.id, group.id, session)
    session.add(GroupMembership(group_id=group.id, user_id=bob.id + 1000))
    await session.flush()
    pairs = await get_group_members(group.id, session, limit=50, offset=0)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_user_assignments_of_role_lists_active_rows_with_users(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    role = await make_role(session, "grader", [])
    await add_role_assignment(session, alice, role, "global", None)
    revoked = await add_role_assignment(session, bob, role, "global", None)
    revoked.soft_delete()
    await session.flush()
    assert role.id is not None
    pairs = await get_user_assignments_of_role(role.id, session, limit=50, offset=0)
    assert [(pair.assignment.role_id, pair.user.username) for pair in pairs] == [(role.id, "alice")]


async def test_get_user_assignments_of_role_leaves_out_a_soft_deleted_user(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    role = await make_role(session, "grader", [])
    await add_role_assignment(session, alice, role, "global", None)
    await add_role_assignment(session, bob, role, "global", None)
    alice.soft_delete()
    await session.flush()
    assert role.id is not None
    pairs = await get_user_assignments_of_role(role.id, session, limit=50, offset=0)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_user_assignments_of_role_leaves_out_an_assignment_whose_user_does_not_exist(
    session: AsyncSession,
) -> None:
    bob = await make_user(session, "bob")
    role = await make_role(session, "grader", [])
    assert bob.id is not None and role.id is not None
    await add_role_assignment(session, bob, role, "global", None)
    session.add(RoleAssignment(user_id=bob.id + 1000, role_id=role.id, scope="global", scope_object_id=None))
    await session.flush()
    pairs = await get_user_assignments_of_role(role.id, session, limit=50, offset=0)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_user_assignments_of_role_pages_after_leaving_out_a_soft_deleted_user(
    session: AsyncSession,
) -> None:
    role = await make_role(session, "grader", [])
    users = [await make_user(session, name) for name in ("alice", "bob", "carol")]
    for user in users:
        await add_role_assignment(session, user, role, "global", None)
    users[0].soft_delete()
    await session.flush()
    assert role.id is not None
    pairs = await get_user_assignments_of_role(role.id, session, limit=1, offset=1)
    assert [user.username for _, user in pairs] == ["carol"]


async def test_get_user_assignments_of_role_pages(session: AsyncSession) -> None:
    role = await make_role(session, "grader", [])
    for name in ("alice", "bob", "carol"):
        await add_role_assignment(session, await make_user(session, name), role, "global", None)
    assert role.id is not None
    pairs = await get_user_assignments_of_role(role.id, session, limit=1, offset=1)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_role_assignment_returns_the_active_row(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "held", [])
    assignment = await add_role_assignment(session, user, role, "global", None)
    assert assignment.id is not None and role.id is not None
    found = await get_role_assignment(assignment.id, role.id, session)
    assert found.id == assignment.id


async def test_get_role_assignment_refuses_a_revoked_row(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "held", [])
    assignment = await add_role_assignment(session, user, role, "global", None)
    assignment.soft_delete()
    await session.flush()
    assert assignment.id is not None and role.id is not None
    with pytest.raises(RoleAssignmentNotFound):
        await get_role_assignment(assignment.id, role.id, session)


async def test_get_role_assignment_refuses_an_id_of_another_role(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    held = await make_role(session, "held", [])
    other = await make_role(session, "other", [])
    assignment = await add_role_assignment(session, user, held, "global", None)
    assert assignment.id is not None and other.id is not None
    with pytest.raises(RoleAssignmentNotFound):
        await get_role_assignment(assignment.id, other.id, session)


async def test_get_group_assignments_of_role_lists_active_rows_with_groups(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "grader", [])
    _, assignment = await assign_through_group(session, user, role, "global", None)
    assert role.id is not None
    pairs = await get_group_assignments_of_role(role.id, session, limit=50, offset=0)
    assert [(pair.assignment.id, pair.group.name) for pair in pairs] == [
        (assignment.id, "grp-ada-grader-global-None"),
    ]


async def test_get_group_role_assignment_refuses_an_id_of_another_role(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    held = await make_role(session, "held", [])
    other = await make_role(session, "other", [])
    _, assignment = await assign_through_group(session, user, held, "global", None)
    assert assignment.id is not None and other.id is not None
    with pytest.raises(RoleAssignmentNotFound):
        await get_group_role_assignment(assignment.id, other.id, session)


async def test_get_group_assignments_of_role_skips_a_revoked_row(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "grader", [])
    _, assignment = await assign_through_group(session, user, role, "global", None)
    assignment.soft_delete()
    await session.flush()
    assert role.id is not None
    assert await get_group_assignments_of_role(role.id, session, limit=50, offset=0) == []


async def test_get_group_role_assignment_returns_the_active_row(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "held", [])
    _, assignment = await assign_through_group(session, user, role, "global", None)
    assert assignment.id is not None and role.id is not None
    found = await get_group_role_assignment(assignment.id, role.id, session)
    assert found.id == assignment.id


async def test_get_group_role_assignment_refuses_a_revoked_row(session: AsyncSession) -> None:
    user = await make_user(session, "ada")
    role = await make_role(session, "held", [])
    _, assignment = await assign_through_group(session, user, role, "global", None)
    assignment.soft_delete()
    await session.flush()
    assert assignment.id is not None and role.id is not None
    with pytest.raises(RoleAssignmentNotFound):
        await get_group_role_assignment(assignment.id, role.id, session)


async def test_get_user_assignments_of_role_raises_for_an_unknown_role(session: AsyncSession) -> None:
    with pytest.raises(RoleNotFound):
        await get_user_assignments_of_role(999999, session, limit=50, offset=0)


async def test_get_group_assignments_of_role_raises_for_an_unknown_role(session: AsyncSession) -> None:
    with pytest.raises(RoleNotFound):
        await get_group_assignments_of_role(999999, session, limit=50, offset=0)


async def test_get_group_members_pages(session: AsyncSession) -> None:
    group = await groups.create_group("cs-staff", None, session)
    assert group.id is not None
    for name in ("alice", "bob", "carol"):
        user = await make_user(session, name)
        assert user.id is not None
        await groups.add_group_member(user.id, group.id, session)
    pairs = await get_group_members(group.id, session, limit=1, offset=1)
    assert [user.username for _, user in pairs] == ["bob"]


async def test_get_group_roles_pages(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    assert group.id is not None
    roles = [await make_role(session, name, []) for name in ("first", "second", "third")]
    for role in roles:
        await groups.assign_role_to_group(role.name, group.id, GLOBAL, None, session)
    assignments = await get_group_roles(group.id, session, limit=1, offset=1)
    assert [assignment.role_id for assignment in assignments] == [roles[1].id]


async def test_get_group_assignments_of_role_pages(session: AsyncSession) -> None:
    role = await make_role(session, "grader", [])
    for name in ("alice", "bob", "carol"):
        await assign_through_group(session, await make_user(session, name), role, "global", None)
    assert role.id is not None
    pairs = await get_group_assignments_of_role(role.id, session, limit=1, offset=1)
    assert [group.name for _, group in pairs] == ["grp-bob-grader-global-None"]


async def test_get_role_assignment_scopes_returns_each_scope_once_for_users_and_groups(session: AsyncSession) -> None:
    role = await make_role(session, "grader", [])
    assert role.id is not None
    await add_role_assignment(session, await make_user(session, "alice"), role, "role", "7")
    await add_role_assignment(session, await make_user(session, "bob"), role, "role", "8")
    await add_group_role_assignment(session, "tutors", role, "group", "3")
    await add_group_role_assignment(session, "staff", role, "global", None)

    assert await get_role_assignment_scopes(role.id, session) == [GLOBAL, GROUP, ROLE]


async def test_get_role_assignment_scopes_leaves_out_a_revoked_assignment(session: AsyncSession) -> None:
    role = await make_role(session, "grader", [])
    assert role.id is not None
    assignment = await add_role_assignment(session, await make_user(session, "alice"), role, "group", "3")
    assignment.is_deleted = True
    await session.flush()

    assert await get_role_assignment_scopes(role.id, session) == []


async def test_get_role_assignment_scopes_leaves_out_a_scope_that_is_no_longer_registered(
    session: AsyncSession,
) -> None:
    role = await make_role(session, "grader", [])
    assert role.id is not None
    await add_role_assignment(session, await make_user(session, "alice"), role, "retired-scope", None)
    await add_role_assignment(session, await make_user(session, "bob"), role, "global", None)

    assert await get_role_assignment_scopes(role.id, session) == [GLOBAL]
