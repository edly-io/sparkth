"""Tests for the session permission cache."""

from collections.abc import Awaitable, Callable

import pytest
from sqlalchemy import delete, insert, update
from sqlalchemy.sql import util as sql_util
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.cache import (
    _PERMISSION_GRANT_MODELS,
    cache_user_permission_grants,
    get_cached_user_permission_grants_or_none,
)
from sparkth.core.permissions.constants import SESSION_PERMISSION_CACHE_KEY
from sparkth.core.permissions.engine import _get_user_permission_grants_subquery
from sparkth.core.permissions.grants import assign_role_to_users, delete_grants_at_object
from sparkth.core.permissions.groups import delete_group
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.permissions.roles import delete_role, update_role_permissions
from sparkth.core.permissions.types import UserPermissionGrants
from sparkth.lib.db import session_scope
from sparkth.lib.permissions import (
    GROUP_READ,
    GROUP_UPDATE,
    PermissionCheckQuery,
    batched_can,
    can,
    get_accessible_scope_role_assignments,
    remove_group_member,
    revoke_role,
    revoke_role_from_group,
)
from sparkth.lib.permissions.scopes import GLOBAL, GROUP
from sparkth.lib.testing import (
    add_role_assignment,
    assign_through_group,
    count_permission_grant_queries,
    make_role,
    make_user,
    make_user_with_permissions,
    record_statements,
)

PERMISSION_GRANTS = UserPermissionGrants({GROUP_READ.name: frozenset({(GLOBAL.name, None)})})

PermissionGrantRow = RoleAssignment | GroupRoleAssignment | GroupMembership | RolePermission


async def test_nothing_is_cached_on_a_new_session() -> None:
    async with session_scope() as session:
        assert get_cached_user_permission_grants_or_none(1, session) is None


async def test_cached_permission_grants_are_returned_on_the_same_session() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, PERMISSION_GRANTS, session)

        assert get_cached_user_permission_grants_or_none(1, session) == PERMISSION_GRANTS


async def test_an_empty_set_of_permission_grants_is_a_cached_answer() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, UserPermissionGrants({}), session)

        assert get_cached_user_permission_grants_or_none(1, session) == UserPermissionGrants({})


async def test_a_user_without_an_id_is_cached_too() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(None, PERMISSION_GRANTS, session)

        assert get_cached_user_permission_grants_or_none(None, session) == PERMISSION_GRANTS


async def test_permission_grants_are_kept_for_each_user() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, PERMISSION_GRANTS, session)

        assert get_cached_user_permission_grants_or_none(2, session) is None


async def test_permission_grants_are_not_shared_with_another_session() -> None:
    async with session_scope() as first, session_scope() as second:
        cache_user_permission_grants(1, PERMISSION_GRANTS, first)

        assert get_cached_user_permission_grants_or_none(1, second) is None


async def test_an_orm_write_of_a_role_assignment_drops_the_cached_permission_grants(session: AsyncSession) -> None:
    user = await make_user(session, "writer")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        await add_role_assignment(other, user, role, GLOBAL.name, None)

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_a_changed_role_assignment_drops_the_cached_permission_grants(session: AsyncSession) -> None:
    user = await make_user(session, "changer")
    role = await make_role(session, "reader", [])
    await add_role_assignment(session, user, role, "global", None)
    await session.commit()
    async with session_scope() as other:
        stored = (await other.exec(select(RoleAssignment))).one()
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        stored.soft_delete()
        await other.flush()

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_a_bulk_insert_drops_the_cached_permission_grants(session: AsyncSession) -> None:
    user = await make_user(session, "bulk")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        rows = [{"user_id": user.id, "role_id": role.id, "scope": "global", "scope_object_id": None}]
        await other.exec(insert(RoleAssignment).values(rows))

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_a_bulk_update_bypasses_the_cached_permission_grants() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, PERMISSION_GRANTS, session)

        await session.exec(update(RoleAssignment).values(is_deleted=True))

        assert get_cached_user_permission_grants_or_none(1, session) is None


async def test_a_bulk_delete_drops_the_cached_permission_grants(session: AsyncSession) -> None:
    role = await make_role(session, "reader", [])
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        await other.exec(delete(RolePermission).where(col(RolePermission.role_id) == role.id))

        assert get_cached_user_permission_grants_or_none(1, other) is None


def _create_permission_grant_row(
    model: type[PermissionGrantRow], user_id: int, role_id: int, group_id: int
) -> PermissionGrantRow:
    """Create a row of one permission grant table.

    The row is not added to a session.

    Args:
        model: The permission grant table's model to create a row of.
        user_id: The user the row belongs to, where the table has one.
        role_id: The role the row names, where the table has one.
        group_id: The group the row names, where the table has one.

    Returns:
        The new row.

    Raises:
        AssertionError: The model is not one this helper knows how to create.
    """
    if model is RoleAssignment:
        return RoleAssignment(user_id=user_id, role_id=role_id, scope=GLOBAL.name, scope_object_id=None)
    if model is GroupRoleAssignment:
        return GroupRoleAssignment(group_id=group_id, role_id=role_id, scope=GLOBAL.name, scope_object_id=None)
    if model is GroupMembership:
        return GroupMembership(user_id=user_id, group_id=group_id)
    if model is RolePermission:
        return RolePermission(role_id=role_id, permission=GROUP_READ.name)
    raise AssertionError(model)


@pytest.mark.parametrize("model", _PERMISSION_GRANT_MODELS)
async def test_a_write_to_each_permission_grant_table_drops_the_cached_permission_grants(
    session: AsyncSession, model: type[PermissionGrantRow]
) -> None:
    user = await make_user(session, "each")
    role = await make_role(session, "reader", [])
    group = Group(name="staff")
    session.add(group)
    await session.commit()
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        assert user.id is not None and role.id is not None and group.id is not None
        other.add(_create_permission_grant_row(model, user.id, role.id, group.id))
        await other.flush()

        assert get_cached_user_permission_grants_or_none(1, other) is None


def test_the_permission_grant_query_reads_only_the_tables_a_write_is_watched_on() -> None:
    tables = sql_util.find_tables(_get_user_permission_grants_subquery(1))

    assert {table.name for table in tables} == {model.__tablename__ for model in _PERMISSION_GRANT_MODELS}


async def test_a_session_that_wrote_permission_grants_caches_nothing(session: AsyncSession) -> None:
    user = await make_user(session, "marked")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await add_role_assignment(other, user, role, GLOBAL.name, None)

        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        assert SESSION_PERMISSION_CACHE_KEY not in other.info


async def test_the_session_stays_uncached_after_a_savepoint_rollback(session: AsyncSession) -> None:
    user = await make_user(session, "savepoint")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        savepoint = await other.begin_nested()
        await add_role_assignment(other, user, role, GLOBAL.name, None)
        await savepoint.rollback()

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_the_session_stays_uncached_after_a_rollback_and_a_commit(session: AsyncSession) -> None:
    user = await make_user(session, "rolledback")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        await add_role_assignment(other, user, role, GLOBAL.name, None)
        await other.rollback()
        await other.commit()

        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        assert SESSION_PERMISSION_CACHE_KEY not in other.info


async def test_a_write_to_another_table_keeps_the_cached_permission_grants() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, PERMISSION_GRANTS, session)

        await make_user(session, "bystander")

        assert get_cached_user_permission_grants_or_none(1, session) == PERMISSION_GRANTS


async def test_a_read_keeps_the_cached_permission_grants() -> None:
    async with session_scope() as session:
        cache_user_permission_grants(1, PERMISSION_GRANTS, session)

        await session.exec(select(RoleAssignment))

        assert get_cached_user_permission_grants_or_none(1, session) == PERMISSION_GRANTS


async def test_an_unflushed_orm_write_drops_the_cached_permission_grants(session: AsyncSession) -> None:
    user = await make_user(session, "unflushed")
    role = await make_role(session, "reader", [])
    await session.commit()
    async with session_scope() as other:
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        assert user.id is not None and role.id is not None
        other.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_an_unflushed_change_of_a_role_assignment_drops_the_cached_permission_grants(
    session: AsyncSession,
) -> None:
    user = await make_user(session, "unflushed-change")
    role = await make_role(session, "reader", [])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    async with session_scope() as other:
        stored = (await other.exec(select(RoleAssignment))).one()
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        stored.soft_delete()

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_an_unflushed_delete_of_a_role_assignment_drops_the_cached_permission_grants(
    session: AsyncSession,
) -> None:
    user = await make_user(session, "unflushed-delete")
    role = await make_role(session, "reader", [])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    async with session_scope() as other:
        stored = (await other.exec(select(RoleAssignment))).one()
        cache_user_permission_grants(1, PERMISSION_GRANTS, other)

        await other.delete(stored)

        assert get_cached_user_permission_grants_or_none(1, other) is None


async def test_two_checks_on_one_session_run_one_permission_grant_query(session: AsyncSession) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    async with session_scope() as reader:
        with record_statements() as statements:
            first = await can(user, GROUP_READ, GLOBAL, None, reader)
            second = await can(user, GROUP_READ, GROUP, "group:1", reader)

    assert (first, second) == (True, True)
    assert count_permission_grant_queries(statements) == 1


async def test_every_kind_of_check_uses_the_same_load(session: AsyncSession) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name])
    async with session_scope() as reader:
        with record_statements() as statements:
            single = await can(user, GROUP_READ, GROUP, "group:1", reader)
            batched = await batched_can(user, [PermissionCheckQuery(GROUP_READ, GROUP, None)], reader)
            accessible = await get_accessible_scope_role_assignments(user, GROUP_READ, GROUP, reader)

    assert (single, batched, accessible) == (True, [True], None)
    assert count_permission_grant_queries(statements) == 1


async def test_checks_of_different_permissions_use_the_same_load(session: AsyncSession) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name, GROUP_UPDATE.name])
    async with session_scope() as reader:
        with record_statements() as statements:
            read = await can(user, GROUP_READ, GLOBAL, None, reader)
            update = await can(user, GROUP_UPDATE, GLOBAL, None, reader)

    assert (read, update) == (True, True)
    assert count_permission_grant_queries(statements) == 1


async def test_a_user_without_permission_grants_is_loaded_once(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await session.commit()
    async with session_scope() as reader:
        with record_statements() as statements:
            first = await can(user, GROUP_READ, GLOBAL, None, reader)
            second = await can(user, GROUP_READ, GLOBAL, None, reader)

    assert (first, second) == (False, False)
    assert count_permission_grant_queries(statements) == 1


async def test_each_user_is_loaded_once_on_a_session(session: AsyncSession) -> None:
    alice = await make_user_with_permissions(session, [GROUP_READ.name])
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
    assert count_permission_grant_queries(statements) == 2


async def test_a_check_sees_an_orm_write_made_on_the_same_session(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    async with session_scope() as other:
        assert not await can(user, GROUP_READ, GLOBAL, None, other)

        await add_role_assignment(other, user, role, GLOBAL.name, None)

        assert await can(user, GROUP_READ, GLOBAL, None, other)
        await other.commit()
        assert await can(user, GROUP_READ, GLOBAL, None, other)


async def test_a_check_sees_a_bulk_write_made_on_the_same_session(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    assert user.id is not None
    async with session_scope() as other:
        assert not await can(user, GROUP_READ, GLOBAL, None, other)

        await assign_role_to_users("reader", [user.id], GLOBAL, None, other)

        assert await can(user, GROUP_READ, GLOBAL, None, other)
        await other.commit()
        assert await can(user, GROUP_READ, GLOBAL, None, other)


# Each case is one writer that takes the permission away from a user who holds the role directly.
@pytest.mark.parametrize(
    "revoke",
    [
        pytest.param(
            lambda user_id, role_id, session: revoke_role(user_id, "reader", GLOBAL, None, session),
            id="revoke_role",
        ),
        pytest.param(
            lambda user_id, role_id, session: update_role_permissions(role_id, [], session),
            id="update_role_permissions",
        ),
        pytest.param(lambda user_id, role_id, session: delete_role(role_id, session), id="delete_role"),
    ],
)
async def test_a_check_denies_after_the_users_own_access_is_removed_on_the_same_session(
    session: AsyncSession, revoke: Callable[[int, int, AsyncSession], Awaitable[object]]
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await add_role_assignment(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert user.id is not None and role.id is not None
    async with session_scope() as other:
        assert await can(user, GROUP_READ, GLOBAL, None, other)

        await revoke(user.id, role.id, other)

        assert not await can(user, GROUP_READ, GLOBAL, None, other)
        await other.commit()
        assert not await can(user, GROUP_READ, GLOBAL, None, other)


# Each case is one writer that takes the permission away from a user who holds the role through a group.
@pytest.mark.parametrize(
    "revoke",
    [
        pytest.param(
            lambda user_id, group_id, session: remove_group_member(user_id, group_id, session),
            id="remove_group_member",
        ),
        pytest.param(
            lambda user_id, group_id, session: revoke_role_from_group(group_id, "reader", GLOBAL, None, session),
            id="revoke_role_from_group",
        ),
        pytest.param(lambda user_id, group_id, session: delete_group(group_id, session), id="delete_group"),
    ],
)
async def test_a_check_denies_after_the_users_group_access_is_removed_on_the_same_session(
    session: AsyncSession, revoke: Callable[[int, int, AsyncSession], Awaitable[object]]
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    membership, _ = await assign_through_group(session, user, role, GLOBAL.name, None)
    await session.commit()
    assert user.id is not None
    async with session_scope() as other:
        assert await can(user, GROUP_READ, GLOBAL, None, other)

        await revoke(user.id, membership.group_id, other)

        assert not await can(user, GROUP_READ, GLOBAL, None, other)
        await other.commit()
        assert not await can(user, GROUP_READ, GLOBAL, None, other)


async def test_a_check_denies_after_the_role_assignments_at_an_object_are_deleted_on_the_same_session(
    session: AsyncSession,
) -> None:
    user = await make_user_with_permissions(session, [GROUP_READ.name], GROUP.name, "7")
    async with session_scope() as other:
        assert await can(user, GROUP_READ, GROUP, "group:7", other)

        await delete_grants_at_object(GROUP, "7", other)

        assert not await can(user, GROUP_READ, GROUP, "group:7", other)
        await other.commit()
        assert not await can(user, GROUP_READ, GROUP, "group:7", other)


async def test_a_check_after_a_savepoint_rollback_answers_from_the_database(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    async with session_scope() as other:
        assert not await can(user, GROUP_READ, GLOBAL, None, other)

        savepoint = await other.begin_nested()
        await add_role_assignment(other, user, role, GLOBAL.name, None)
        await savepoint.rollback()
        with record_statements() as statements:
            answer = await can(user, GROUP_READ, GLOBAL, None, other)

    assert not answer
    assert count_permission_grant_queries(statements) == 1


async def test_a_check_after_a_full_rollback_answers_from_the_database(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", [GROUP_READ.name])
    await session.commit()
    async with session_scope() as other:
        assert not await can(user, GROUP_READ, GLOBAL, None, other)

        await add_role_assignment(other, user, role, GLOBAL.name, None)
        assert await can(user, GROUP_READ, GLOBAL, None, other)
        await other.rollback()
        with record_statements() as statements:
            answer = await can(user, GROUP_READ, GLOBAL, None, other)

    assert not answer
    assert count_permission_grant_queries(statements) == 1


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
    user = await make_user_with_permissions(session, [GROUP_READ.name], GROUP.name, "7")
    async with session_scope() as reader:
        assert not await can(user, GROUP_READ, GROUP, None, reader)
