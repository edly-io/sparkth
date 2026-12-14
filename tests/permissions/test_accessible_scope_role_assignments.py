"""Tests for the role assignments that cover the objects of a scope, held at the scope or at its ancestor objects.

Authored with LLM (Claude) assistance.
"""

import logging
from unittest.mock import patch

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.permissions import GROUP_READ, GROUP_UPDATE, get_accessible_scope_role_assignments
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, ROLE, PermissionScopeObject
from sparkth.lib.testing import add_role_assignment, assign_through_group, make_role, make_user
from tests.permissions.nested_scopes import COURSE, ORG, QUIZ


async def test_returns_role_assignments_at_the_scope_and_at_its_ancestor_objects(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, QUIZ.name, "1")
    await add_role_assignment(session, user, role, COURSE.name, "9")
    await add_role_assignment(session, user, role, ORG.name, "5")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == {
        PermissionScopeObject(QUIZ, "1"),
        PermissionScopeObject(COURSE, "9"),
        PermissionScopeObject(ORG, "5"),
    }


async def test_returns_role_assignments_held_through_a_group(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await assign_through_group(session, user, role, ORG.name, "5")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == {
        PermissionScopeObject(ORG, "5")
    }


async def test_one_object_held_twice_gives_one_entry(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, ORG.name, "5")
    await assign_through_group(session, user, role, ORG.name, "5")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == {
        PermissionScopeObject(ORG, "5")
    }


async def test_a_global_role_assignment_returns_none(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await add_role_assignment(session, user, role, ORG.name, "5")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) is None


async def test_nothing_held_returns_an_empty_set(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == set()


async def test_a_row_without_an_object_id_at_an_ancestor_object_scope_gives_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, ORG.name, None)
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == set()


async def test_a_row_whose_object_id_holds_a_slash_is_dropped_and_logged(
    session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, ORG.name, "5/nested_course:9")
    await add_role_assignment(session, user, role, COURSE.name, "9")

    with caplog.at_level(logging.WARNING):
        role_assignments = await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session)

    assert role_assignments == {PermissionScopeObject(COURSE, "9")}
    assert "5/nested_course:9" in caplog.text


async def test_revoked_role_assignments_other_permissions_and_other_users_are_left_out(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    other = await make_user(session, "bob")
    reader = await make_role(session, "reader", [GROUP_READ.name])
    writer = await make_role(session, "writer", [GROUP_UPDATE.name])
    revoked = await add_role_assignment(session, user, reader, ORG.name, "5")
    revoked.soft_delete()
    await add_role_assignment(session, user, writer, ORG.name, "6")
    await add_role_assignment(session, other, reader, ORG.name, "7")
    await session.flush()
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == set()


async def test_reads_the_role_assignments_in_one_query(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, COURSE.name, "9")
    await assign_through_group(session, user, role, ORG.name, "5")
    with patch.object(session, "exec", wraps=session.exec) as spy:
        role_assignments = await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session)
    assert role_assignments == {PermissionScopeObject(COURSE, "9"), PermissionScopeObject(ORG, "5")}
    assert spy.call_count == 1


async def test_a_row_at_the_scope_itself_without_an_object_id_gives_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, QUIZ.name, None)
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == set()


async def test_a_row_at_an_objectless_scope_that_carries_an_object_id_gives_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, "7")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, QUIZ, session) == set()


async def test_returns_the_objects_of_a_scope_with_no_ancestor_object(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GROUP.name, "7")
    await add_role_assignment(session, user, role, GROUP.name, "13")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, session) == {
        PermissionScopeObject(GROUP, "7"),
        PermissionScopeObject(GROUP, "13"),
    }


async def test_a_global_role_assignment_through_a_group_returns_none(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await assign_through_group(session, user, role, GLOBAL.name, None)
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, session) is None


async def test_a_role_assignment_at_an_unrelated_scope_is_left_out(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, ROLE.name, "3")
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, session) == set()


async def test_a_removed_group_membership_gives_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    membership, _ = await assign_through_group(session, user, role, GROUP.name, "7")
    membership.soft_delete()
    await session.flush()
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, session) == set()


async def test_a_revoked_group_role_assignment_gives_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    _, assignment = await assign_through_group(session, user, role, GROUP.name, "7")
    assignment.soft_delete()
    await session.flush()
    assert await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, session) == set()
