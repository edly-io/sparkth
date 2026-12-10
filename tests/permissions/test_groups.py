"""Tests for the group tables and the group engine functions
(sparkth.core.permissions.groups). Authored with LLM (Claude) assistance."""

from collections.abc import Awaitable, Callable
from functools import partial
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions import groups
from sparkth.core.permissions.exceptions import (
    GroupAlreadyExists,
    GroupNotFound,
    InvalidScopeObjectId,
    PermissionNotGrantableAtScope,
    RoleAlreadyAssigned,
    RoleNotFound,
)
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    RoleAssignment,
)
from sparkth.lib.permissions import Permission, can
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, ROLE
from sparkth.lib.testing import make_role, make_user


async def test_group_round_trips(session: AsyncSession) -> None:
    group = Group(name="cs-staff", description="CS department staff")
    session.add(group)
    await session.flush()
    assert group.id is not None
    assert group.name == "cs-staff"
    assert group.description == "CS department staff"


async def test_group_membership_round_trips_with_manual_source(session: AsyncSession) -> None:
    group = Group(name="cs-staff")
    session.add(group)
    await session.flush()
    assert group.id is not None

    membership = GroupMembership(user_id=1, group_id=group.id)
    session.add(membership)
    await session.flush()
    assert membership.id is not None
    assert membership.source == "manual"
    assert membership.is_deleted is False


async def test_duplicate_active_membership_is_rejected(session: AsyncSession) -> None:
    group = Group(name="cs-staff")
    session.add(group)
    await session.flush()
    assert group.id is not None
    session.add(GroupMembership(user_id=1, group_id=group.id))
    await session.flush()
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(GroupMembership(user_id=1, group_id=group.id))


async def test_soft_deleted_membership_does_not_block_readd(session: AsyncSession) -> None:
    group = Group(name="cs-staff")
    session.add(group)
    await session.flush()
    assert group.id is not None
    removed = GroupMembership(user_id=1, group_id=group.id)
    session.add(removed)
    await session.flush()
    removed.soft_delete()
    await session.flush()
    session.add(GroupMembership(user_id=1, group_id=group.id))
    await session.flush()


async def test_group_role_assignment_round_trips(session: AsyncSession) -> None:
    group = Group(name="cs-staff")
    session.add(group)
    await session.flush()
    assert group.id is not None
    assignment = GroupRoleAssignment(group_id=group.id, role_id=1, scope=GLOBAL.name, scope_object_id=None)
    session.add(assignment)
    await session.flush()
    assert assignment.id is not None
    assert assignment.is_deleted is False


async def test_duplicate_active_group_assignment_is_rejected(session: AsyncSession) -> None:
    group = Group(name="cs-staff")
    session.add(group)
    await session.flush()
    assert group.id is not None
    session.add(GroupRoleAssignment(group_id=group.id, role_id=1, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(GroupRoleAssignment(group_id=group.id, role_id=1, scope=GLOBAL.name, scope_object_id=None))


_EMPTY_RESULT = SimpleNamespace(first=lambda: None)


async def _exec_hiding_first_call(
    statement: object,
    real_exec: Callable[..., Awaitable[object]],
    state: dict[str, bool],
) -> object:
    """``session.exec`` stand-in for race tests.

    The first call (the duplicate-name pre-check) sees an empty result; later calls
    delegate — simulating a concurrent create/rename committing between check and insert.
    """
    if not state["hidden"]:
        state["hidden"] = True
        return _EMPTY_RESULT
    return await real_exec(statement)


def _hide_duplicate_check(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the session's next exec (the duplicate-name check) see nothing."""
    fake = partial(_exec_hiding_first_call, real_exec=session.exec, state={"hidden": False})
    monkeypatch.setattr(session, "exec", fake)


def test_group_exceptions_share_name_attribute() -> None:
    assert GroupNotFound("cs-staff").name == "cs-staff"
    assert GroupAlreadyExists("cs-staff").name == "cs-staff"


async def test_create_group_persists(session: AsyncSession) -> None:
    group = await groups.create_group("cs-staff", "CS staff", session)
    assert group.id is not None
    assert group.name == "cs-staff"


async def test_create_group_duplicate_name_raises(session: AsyncSession) -> None:
    await groups.create_group("cs-staff", None, session)
    with pytest.raises(GroupAlreadyExists):
        await groups.create_group("cs-staff", None, session)


async def test_create_group_race_raises_group_already_exists(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await groups.create_group("cs-staff", None, session)
    # Hide the winner from the pre-insert check so the unique index fires — as if a
    # concurrent create committed between the check and the insert.
    _hide_duplicate_check(session, monkeypatch)
    with pytest.raises(GroupAlreadyExists):
        await groups.create_group("cs-staff", None, session)


async def test_update_group_rename_race_raises_group_already_exists(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await groups.create_group("taken", None, session)
    group = await groups.create_group("cs-staff", None, session)
    assert group.id is not None
    _hide_duplicate_check(session, monkeypatch)
    with pytest.raises(GroupAlreadyExists):
        await groups.update_group(group.id, "taken", None, session)


async def test_get_group_missing_raises(session: AsyncSession) -> None:
    with pytest.raises(GroupNotFound):
        await groups.get_group(999, session)


async def test_get_group_by_name_returns_it(session: AsyncSession) -> None:
    created = await groups.create_group("cs-staff", None, session)
    fetched = await groups.get_group_by_name("cs-staff", session)
    assert fetched.id == created.id


async def test_get_group_by_name_missing_raises(session: AsyncSession) -> None:
    with pytest.raises(GroupNotFound):
        await groups.get_group_by_name("nope", session)


async def test_list_groups_returns_all(session: AsyncSession) -> None:
    await groups.create_group("a", None, session)
    await groups.create_group("b", None, session)
    assert {g.name for g in await groups.list_groups(None, session)} == {"a", "b"}


async def test_list_groups_filters_to_the_given_ids_in_id_order(session: AsyncSession) -> None:
    first = await groups.create_group("a", None, session)
    await groups.create_group("b", None, session)
    third = await groups.create_group("c", None, session)
    assert first.id is not None and third.id is not None
    result = await groups.list_groups({third.id, first.id}, session)
    assert [g.name for g in result] == ["a", "c"]


async def test_list_groups_with_an_empty_filter_returns_nothing(session: AsyncSession) -> None:
    await groups.create_group("a", None, session)
    assert await groups.list_groups(set(), session) == []


async def test_update_group_changes_fields(session: AsyncSession) -> None:
    group = await groups.create_group("cs-staff", None, session)
    assert group.id is not None
    updated = await groups.update_group(group.id, "cs-staff2", "desc", session)
    assert updated.name == "cs-staff2"
    assert updated.description == "desc"


async def test_update_group_duplicate_name_raises(session: AsyncSession) -> None:
    await groups.create_group("taken", None, session)
    group = await groups.create_group("cs-staff", None, session)
    assert group.id is not None
    with pytest.raises(GroupAlreadyExists):
        await groups.update_group(group.id, "taken", None, session)


async def test_add_member_is_idempotent(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    group = await groups.create_group("cs-staff", None, session)
    assert user.id is not None and group.id is not None
    first = await groups.add_group_member(user.id, group.id, session)
    second = await groups.add_group_member(user.id, group.id, session)
    assert first.id == second.id
    assert first.source == "manual"


async def test_add_member_missing_group_raises(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    with pytest.raises(GroupNotFound):
        await groups.add_group_member(user.id, 999, session)


async def test_remove_member_soft_deletes(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    group = await groups.create_group("cs-staff", None, session)
    assert user.id is not None and group.id is not None
    await groups.add_group_member(user.id, group.id, session)
    await groups.remove_group_member(user.id, group.id, session)
    assert await groups.get_group_members(group.id, session, limit=50, offset=0) == []
    # History is retained, not hard-deleted.
    rows = (await session.exec(select(GroupMembership).where(GroupMembership.group_id == group.id))).all()
    assert len(rows) == 1 and rows[0].is_deleted is True


async def test_remove_member_noop_when_absent(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    group = await groups.create_group("cs-staff", None, session)
    assert user.id is not None and group.id is not None
    await groups.remove_group_member(user.id, group.id, session)


async def test_get_group_members_lists_active(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    group = await groups.create_group("cs-staff", None, session)
    assert alice.id is not None and bob.id is not None and group.id is not None
    await groups.add_group_member(alice.id, group.id, session)
    await groups.add_group_member(bob.id, group.id, session)
    members = await groups.get_group_members(group.id, session, limit=50, offset=0)
    assert sorted(membership.user_id for membership, _ in members) == sorted([alice.id, bob.id])


async def test_assign_role_to_group_grants_members_access(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and group.id is not None
    await groups.add_group_member(user.id, group.id, session)
    await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is True


async def test_assign_role_to_group_refuses_a_role_the_group_already_holds(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", [])
    assert group.id is not None
    held = await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)

    with pytest.raises(RoleAlreadyAssigned):
        await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)

    assert [assignment.id for assignment in (await session.exec(select(GroupRoleAssignment))).all()] == [held.id]


async def test_assign_role_to_group_unknown_role_raises(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    assert group.id is not None
    with pytest.raises(RoleNotFound):
        await groups.assign_role_to_group("nope", group.id, GLOBAL, None, session)


async def test_assign_role_to_group_rejects_object_id_on_objectless_scope(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", [])
    assert group.id is not None
    with pytest.raises(InvalidScopeObjectId):
        await groups.assign_role_to_group("grader", group.id, GLOBAL, "42", session)


async def test_assign_role_to_groups_stores_every_new_assignment_in_one_insert(session: AsyncSession) -> None:
    group_ids = [
        group.id
        for name in ("staff", "tutors", "graders")
        if (group := await groups.create_group(name, None, session)).id
    ]
    await make_role(session, "grader", [])
    inserts = []

    def note_insert(
        connection: Connection,
        cursor: DBAPICursor,
        statement: str,
        parameters: object,
        context: ExecutionContext,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO group_role_assignment"):
            inserts.append(statement)

    bind = session.sync_session.get_bind()
    event.listen(bind, "before_cursor_execute", note_insert)
    try:
        await groups.assign_role_to_groups("grader", group_ids, GLOBAL, None, session)
    finally:
        event.remove(bind, "before_cursor_execute", note_insert)

    assert len(inserts) == 1
    assert len((await session.exec(select(GroupRoleAssignment))).all()) == 3


async def test_assign_role_to_groups_gives_the_role_to_no_group_when_one_already_holds_it(
    session: AsyncSession,
) -> None:
    staff = await groups.create_group("staff", None, session)
    tutors = await groups.create_group("tutors", None, session)
    assert staff.id is not None and tutors.id is not None
    await make_role(session, "grader", [])
    held = await groups.assign_role_to_group("grader", staff.id, GLOBAL, None, session)

    with pytest.raises(RoleAlreadyAssigned):
        await groups.assign_role_to_groups("grader", [staff.id, tutors.id], GLOBAL, None, session)

    assert [assignment.id for assignment in (await session.exec(select(GroupRoleAssignment))).all()] == [held.id]


async def test_assign_role_to_groups_refuses_a_group_listed_twice(session: AsyncSession) -> None:
    staff = await groups.create_group("staff", None, session)
    assert staff.id is not None
    await make_role(session, "grader", [])

    with pytest.raises(RoleAlreadyAssigned):
        await groups.assign_role_to_groups("grader", [staff.id, staff.id], GLOBAL, None, session)

    assert (await session.exec(select(GroupRoleAssignment))).all() == []


async def test_assign_role_to_groups_gives_the_role_to_each_group_in_order(session: AsyncSession) -> None:
    staff = await groups.create_group("staff", None, session)
    managers = await groups.create_group("managers", None, session)
    assert staff.id is not None and managers.id is not None
    await make_role(session, "grader", [])

    assignments = await groups.assign_role_to_groups("grader", [managers.id, staff.id], GLOBAL, None, session)

    assert [assignment.group_id for assignment in assignments] == [managers.id, staff.id]


async def test_assign_role_to_group_refuses_a_scope_one_of_its_permissions_cannot_be_granted_at(
    session: AsyncSession,
) -> None:
    group = await groups.create_group("managers", None, session)
    await make_role(session, "group-manager", ["group.read", "user.read"])
    assert group.id is not None

    with pytest.raises(PermissionNotGrantableAtScope, match="user.read"):
        await groups.assign_role_to_group("group-manager", group.id, GROUP, "3", session)

    assert (await session.exec(select(GroupRoleAssignment))).all() == []


async def test_revoke_role_from_group_drops_access(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and group.id is not None
    await groups.add_group_member(user.id, group.id, session)
    await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)
    await groups.revoke_role_from_group(group.id, "grader", GLOBAL, None, session)
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is False


async def test_get_group_roles_lists_active(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", [])
    assert group.id is not None
    await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)
    role_assignments = await groups.get_group_roles(group.id, session, limit=50, offset=0)
    assert len(role_assignments) == 1
    assert role_assignments[0].scope == GLOBAL.name


async def test_delete_group_removes_active_assignments(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", [])
    assert group.id is not None
    await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)
    await groups.delete_group(group.id, session)
    rows = (await session.exec(select(GroupRoleAssignment).where(GroupRoleAssignment.group_id == group.id))).all()
    assert rows == []


async def _grant_at_group(session: AsyncSession, role_id: int, object_id: str, revoked: bool = False) -> None:
    """Add a user and a group grant of ``role_id`` at ``group:<object_id>``, optionally soft-deleted."""
    user_grant = RoleAssignment(user_id=1, role_id=role_id, scope="group", scope_object_id=object_id)
    group_grant = GroupRoleAssignment(group_id=2, role_id=role_id, scope="group", scope_object_id=object_id)
    for grant in (user_grant, group_grant):
        if revoked:
            grant.soft_delete()
        session.add(grant)
    await session.flush()


async def _grants_at_group(session: AsyncSession, object_id: str) -> list[RoleAssignment | GroupRoleAssignment]:
    users = (
        await session.exec(
            select(RoleAssignment).where(RoleAssignment.scope == "group", RoleAssignment.scope_object_id == object_id)
        )
    ).all()
    group_rows = (
        await session.exec(
            select(GroupRoleAssignment).where(
                GroupRoleAssignment.scope == "group", GroupRoleAssignment.scope_object_id == object_id
            )
        )
    ).all()
    return [*users, *group_rows]


async def test_delete_group_removes_grants_scoped_to_it(session: AsyncSession) -> None:
    group = await groups.create_group("target", None, session)
    role = await make_role(session, "manager", [])
    assert group.id is not None and role.id is not None
    other_object_id = f"{group.id}7"
    await _grant_at_group(session, role.id, str(group.id))
    await _grant_at_group(session, role.id, str(group.id), revoked=True)
    await _grant_at_group(session, role.id, other_object_id)
    await groups.delete_group(group.id, session)
    assert await _grants_at_group(session, str(group.id)) == []
    assert len(await _grants_at_group(session, other_object_id)) == 2


async def test_delete_group_removes_membership_history(session: AsyncSession) -> None:
    # Members alone do not block deletion; membership rows go with the group.
    user = await make_user(session, "alice")
    group = await groups.create_group("cs-staff", None, session)
    assert user.id is not None and group.id is not None
    await groups.add_group_member(user.id, group.id, session)
    await groups.delete_group(group.id, session)
    with pytest.raises(GroupNotFound):
        await groups.get_group(group.id, session)
    rows = (await session.exec(select(GroupMembership).where(GroupMembership.group_id == group.id))).all()
    assert rows == []


async def test_delete_group_removes_assignment_history(session: AsyncSession) -> None:
    # Revoked (soft-deleted) assignments do not block deletion; their rows go with the group.
    group = await groups.create_group("graders", None, session)
    await make_role(session, "grader", [])
    assert group.id is not None
    await groups.assign_role_to_group("grader", group.id, GLOBAL, None, session)
    await groups.revoke_role_from_group(group.id, "grader", GLOBAL, None, session)
    await groups.delete_group(group.id, session)
    rows = (await session.exec(select(GroupRoleAssignment).where(GroupRoleAssignment.group_id == group.id))).all()
    assert rows == []


async def test_get_group_member_counts_counts_active_members_whose_account_is_not_deleted(
    session: AsyncSession,
) -> None:
    group = await groups.create_group("graders", None, session)
    assert group.id is not None
    for username in ("alice", "bob", "removed", "deleted"):
        user = await make_user(session, username)
        assert user.id is not None
        await groups.add_group_member(user.id, group.id, session)
        if username == "removed":
            await groups.remove_group_member(user.id, group.id, session)
        if username == "deleted":
            user.soft_delete()
    await session.flush()

    assert await groups.get_group_member_counts([group.id], session) == {group.id: 2}


async def test_get_group_role_counts_counts_each_role_once_and_no_revoked_role(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    role = await make_role(session, "grader", [])
    await make_role(session, "revoked", [])
    assert group.id is not None and role.id is not None
    session.add(GroupRoleAssignment(group_id=group.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    session.add(GroupRoleAssignment(group_id=group.id, role_id=role.id, scope=ROLE.name, scope_object_id="7"))
    await groups.assign_role_to_group("revoked", group.id, GLOBAL, None, session)
    await groups.revoke_role_from_group(group.id, "revoked", GLOBAL, None, session)
    await session.flush()

    assert await groups.get_group_role_counts([group.id], session) == {group.id: 1}


async def test_group_counts_keep_each_groups_members_and_roles_apart(session: AsyncSession) -> None:
    graders = await groups.create_group("graders", None, session)
    authors = await groups.create_group("authors", None, session)
    assert graders.id is not None and authors.id is not None
    for username, group in (("alice", graders), ("bob", graders), ("carol", authors)):
        user = await make_user(session, username)
        assert user.id is not None and group.id is not None
        await groups.add_group_member(user.id, group.id, session)
    for role_name, group in (("grader", graders), ("author", authors), ("editor", authors)):
        await make_role(session, role_name, [])
        assert group.id is not None
        await groups.assign_role_to_group(role_name, group.id, GLOBAL, None, session)
    await session.flush()

    assert await groups.get_group_member_counts([graders.id, authors.id], session) == {graders.id: 2, authors.id: 1}
    assert await groups.get_group_role_counts([graders.id, authors.id], session) == {graders.id: 1, authors.id: 2}


async def test_group_counts_leave_out_a_group_with_no_members_or_roles(session: AsyncSession) -> None:
    group = await groups.create_group("graders", None, session)
    assert group.id is not None

    assert await groups.get_group_member_counts([group.id], session) == {}
    assert await groups.get_group_role_counts([group.id], session) == {}


async def test_delete_group_missing_raises(session: AsyncSession) -> None:
    with pytest.raises(GroupNotFound):
        await groups.delete_group(999, session)


def test_group_permissions_are_registered() -> None:
    from sparkth.lib.permissions import GROUP_CREATE, GROUP_DELETE, GROUP_READ, GROUP_UPDATE, get_permission

    assert get_permission("group.create") is GROUP_CREATE
    assert get_permission("group.read") is GROUP_READ
    assert get_permission("group.update") is GROUP_UPDATE
    assert get_permission("group.delete") is GROUP_DELETE
