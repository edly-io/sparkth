"""Tests for the session permission cache."""

import pytest
from sqlalchemy import delete, insert
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.cache import cache_user_grants, get_cached_user_grants_or_none
from sparkth.core.permissions.grants import assign_role_to_users
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.permissions.types import UserGrants
from sparkth.lib.db import session_scope
from sparkth.lib.permissions import (
    GROUP_READ,
    GROUP_UPDATE,
    PermissionCheckQuery,
    batched_can,
    can,
    get_accessible_scope_role_assignments,
)
from sparkth.lib.permissions.scopes import GLOBAL, GROUP
from sparkth.lib.testing import add_role_assignment, make_role, make_user, record_statements

GRANTS = UserGrants({"group.read": frozenset({("global", None)})})


async def test_nothing_is_cached_on_a_new_session() -> None:
    async with session_scope() as session:
        assert await get_cached_user_grants_or_none(1, session) is None


async def test_cached_grants_are_returned_on_the_same_session() -> None:
    async with session_scope() as session:
        await cache_user_grants(1, GRANTS, session)

        assert await get_cached_user_grants_or_none(1, session) == GRANTS


async def test_an_empty_set_of_grants_is_a_cached_answer() -> None:
    async with session_scope() as session:
        await cache_user_grants(1, UserGrants({}), session)

        assert await get_cached_user_grants_or_none(1, session) == UserGrants({})


async def test_a_user_without_an_id_is_cached_too() -> None:
    async with session_scope() as session:
        await cache_user_grants(None, GRANTS, session)

        assert await get_cached_user_grants_or_none(None, session) == GRANTS


async def test_grants_are_kept_for_each_user() -> None:
    async with session_scope() as session:
        await cache_user_grants(1, GRANTS, session)

        assert await get_cached_user_grants_or_none(2, session) is None


async def test_grants_are_not_shared_with_another_session() -> None:
    async with session_scope() as first, session_scope() as second:
        await cache_user_grants(1, GRANTS, first)

        assert await get_cached_user_grants_or_none(1, second) is None


async def test_an_orm_write_of_a_role_assignment_drops_the_cached_grants(session: AsyncSession) -> None:
    user = await make_user(session, "writer")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        other.add(_build_role_assignment(user, role))
        await other.flush()

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_a_changed_role_assignment_drops_the_cached_grants(session: AsyncSession) -> None:
    user = await make_user(session, "changer")
    role = await make_role(session, "reader", [])
    await add_role_assignment(session, user, role, "global", None)
    await session.commit()
    async with session_scope() as other:
        stored = (await other.exec(select(RoleAssignment))).one()
        await cache_user_grants(1, GRANTS, other)

        stored.soft_delete()
        await other.flush()

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_a_bulk_insert_drops_the_cached_grants(session: AsyncSession) -> None:
    user = await make_user(session, "bulk")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        rows = [{"user_id": user.id, "role_id": role.id, "scope": "global", "scope_object_id": None}]
        await other.exec(insert(RoleAssignment).values(rows))

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_a_bulk_delete_drops_the_cached_grants(session: AsyncSession) -> None:
    role = await make_role(session, "reader", [])
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        await other.exec(delete(RolePermission).where(col(RolePermission.role_id) == role.id))

        assert await get_cached_user_grants_or_none(1, other) is None


def _build_role_assignment(user: User, role: Role) -> RoleAssignment:
    assert user.id is not None and role.id is not None
    return RoleAssignment(user_id=user.id, role_id=role.id, scope="global", scope_object_id=None)


def _build_grant_row(model: type, user_id: int, role_id: int, group_id: int) -> object:
    if model is RoleAssignment:
        return RoleAssignment(user_id=user_id, role_id=role_id, scope="global", scope_object_id=None)
    if model is GroupRoleAssignment:
        return GroupRoleAssignment(group_id=group_id, role_id=role_id, scope="global", scope_object_id=None)
    if model is GroupMembership:
        return GroupMembership(user_id=user_id, group_id=group_id)
    return RolePermission(role_id=role_id, permission="group.read")


@pytest.mark.parametrize("model", [RoleAssignment, GroupRoleAssignment, GroupMembership, RolePermission])
async def test_a_write_to_each_grant_table_drops_the_cached_grants(session: AsyncSession, model: type) -> None:
    user = await make_user(session, "each")
    role = await make_role(session, "reader", [])
    group = Group(name="staff")
    session.add(group)
    await session.commit()
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        assert user.id is not None and role.id is not None and group.id is not None
        other.add(_build_grant_row(model, user.id, role.id, group.id))
        await other.flush()

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_a_session_that_wrote_grants_caches_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "marked")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        other.add(_build_role_assignment(user, role))
        await other.flush()

        await cache_user_grants(1, GRANTS, other)

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_the_session_stays_uncached_after_a_savepoint_rollback(session: AsyncSession) -> None:
    user = await make_user(session, "savepoint")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        savepoint = await other.begin_nested()
        other.add(_build_role_assignment(user, role))
        await other.flush()
        await savepoint.rollback()

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_the_session_stays_uncached_after_a_rollback_and_a_commit(session: AsyncSession) -> None:
    user = await make_user(session, "rolledback")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        other.add(_build_role_assignment(user, role))
        await other.flush()
        await other.rollback()

        await cache_user_grants(1, GRANTS, other)
        await other.commit()

        assert await get_cached_user_grants_or_none(1, other) is None


async def test_a_write_to_another_table_keeps_the_cached_grants() -> None:
    async with session_scope() as session:
        await cache_user_grants(1, GRANTS, session)

        await make_user(session, "bystander")

        assert await get_cached_user_grants_or_none(1, session) == GRANTS


async def test_a_read_keeps_the_cached_grants() -> None:
    async with session_scope() as session:
        await cache_user_grants(1, GRANTS, session)

        await session.exec(select(RoleAssignment))

        assert await get_cached_user_grants_or_none(1, session) == GRANTS


async def test_an_unflushed_orm_write_drops_the_cached_grants(session: AsyncSession) -> None:
    user = await make_user(session, "unflushed")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await cache_user_grants(1, GRANTS, other)

        other.add(_build_role_assignment(user, role))

        assert await get_cached_user_grants_or_none(1, other) is None


def _count_grant_queries(statements: list[str]) -> int:
    return len(
        [statement for statement in statements if statement.startswith("SELECT") and "role_permission" in statement]
    )


async def _create_user_with_role_assignment(
    session: AsyncSession, username: str, permissions: list[str], scope: str, scope_object_id: str | None
) -> User:
    """Create a user who holds a new role of ``permissions`` at the scope, and commit."""
    user = await make_user(session, username)
    role = await make_role(session, f"{username}-role", permissions)
    await add_role_assignment(session, user, role, scope, scope_object_id)
    await session.commit()
    return user


async def test_two_checks_on_one_session_run_one_grant_query(session: AsyncSession) -> None:
    user = await _create_user_with_role_assignment(session, "alice", [GROUP_READ.name], GLOBAL.name, None)
    async with session_scope() as reader:
        with record_statements() as statements:
            first = await can(user, GROUP_READ, GLOBAL, None, reader)
            second = await can(user, GROUP_READ, GROUP, "group:1", reader)

    assert (first, second) == (True, True)
    assert _count_grant_queries(statements) == 1


async def test_every_kind_of_check_uses_the_same_load(session: AsyncSession) -> None:
    user = await _create_user_with_role_assignment(session, "alice", [GROUP_READ.name], GLOBAL.name, None)
    async with session_scope() as reader:
        with record_statements() as statements:
            single = await can(user, GROUP_READ, GROUP, "group:1", reader)
            batched = await batched_can(user, [PermissionCheckQuery(GROUP_READ, GROUP, None)], reader)
            accessible = await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, reader)

    assert (single, batched, accessible) == (True, [True], None)
    assert _count_grant_queries(statements) == 1


async def test_checks_of_different_permissions_use_the_same_load(session: AsyncSession) -> None:
    user = await _create_user_with_role_assignment(
        session, "alice", [GROUP_READ.name, GROUP_UPDATE.name], GLOBAL.name, None
    )
    async with session_scope() as reader:
        with record_statements() as statements:
            read = await can(user, GROUP_READ, GLOBAL, None, reader)
            update = await can(user, GROUP_UPDATE, GLOBAL, None, reader)

    assert (read, update) == (True, True)
    assert _count_grant_queries(statements) == 1


async def test_a_user_without_grants_is_loaded_once(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await session.commit()
    async with session_scope() as reader:
        with record_statements() as statements:
            first = await can(user, GROUP_READ, GLOBAL, None, reader)
            second = await can(user, GROUP_READ, GLOBAL, None, reader)

    assert (first, second) == (False, False)
    assert _count_grant_queries(statements) == 1


async def test_each_user_is_loaded_once_on_a_session(session: AsyncSession) -> None:
    alice = await _create_user_with_role_assignment(session, "alice", [GROUP_READ.name], GLOBAL.name, None)
    bob = await make_user(session, "bob")
    await session.commit()
    async with session_scope() as reader:
        with record_statements() as statements:
            answers = [
                await can(alice, GROUP_READ, GLOBAL, None, reader),
                await can(bob, GROUP_READ, GLOBAL, None, reader),
                await can(alice, GROUP_READ, GLOBAL, None, reader),
            ]

    assert answers == [True, False, True]
    assert _count_grant_queries(statements) == 2


async def test_a_check_sees_an_orm_write_made_on_the_same_session(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()

    assert not await can(user, GROUP_READ, GLOBAL, None, session)
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    assert await can(user, GROUP_READ, GLOBAL, None, session)
    await session.commit()

    assert await can(user, GROUP_READ, GLOBAL, None, session)


async def test_a_check_sees_a_bulk_write_made_on_the_same_session(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None

    assert not await can(user, GROUP_READ, GLOBAL, None, session)
    await assign_role_to_users("reader", [user.id], GLOBAL, None, session)
    assert await can(user, GROUP_READ, GLOBAL, None, session)
    await session.commit()

    assert await can(user, GROUP_READ, GLOBAL, None, session)


async def test_a_check_after_a_savepoint_rollback_answers_from_the_database(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()

    assert not await can(user, GROUP_READ, GLOBAL, None, session)
    savepoint = await session.begin_nested()
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await savepoint.rollback()
    with record_statements() as statements:
        answer = await can(user, GROUP_READ, GLOBAL, None, session)

    assert not answer
    assert _count_grant_queries(statements) == 1


async def test_a_check_after_a_full_rollback_answers_from_the_database(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()

    await add_role_assignment(session, user, role, GLOBAL.name, None)
    assert await can(user, GROUP_READ, GLOBAL, None, session)
    await session.rollback()
    await session.refresh(user)

    assert not await can(user, GROUP_READ, GLOBAL, None, session)


async def test_a_second_session_sees_a_change_the_first_committed(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    async with session_scope() as reader:
        assert not await can(user, GROUP_READ, GLOBAL, None, reader)

    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()

    async with session_scope() as new_reader:
        assert await can(user, GROUP_READ, GLOBAL, None, new_reader)


async def test_can_at_an_object_bearing_scope_without_a_path(session: AsyncSession) -> None:
    user = await _create_user_with_role_assignment(session, "alice", [GROUP_READ.name], GROUP.name, "7")
    async with session_scope() as reader:
        assert not await can(user, GROUP_READ, GROUP, None, reader)
