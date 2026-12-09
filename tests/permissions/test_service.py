import pytest
from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions import PERMISSIONS
from sparkth.core.permissions import grants as grants_module
from sparkth.core.permissions import roles as roles_module
from sparkth.core.permissions.exceptions import (
    InvalidScopeObjectId,
    PermissionNotFound,
    PermissionNotGrantableAtScope,
    PermissionScopeNotFound,
    RoleNotFound,
)
from sparkth.core.permissions.models import Role, RoleAssignment, RolePermission
from sparkth.core.permissions.scopes import PERMISSION_SCOPES
from sparkth.lib.permissions import (
    EMAIL_WHITELIST_READ,
    Permission,
    assign_role_to_user,
    can,
    get_permission,
    get_permission_scope,
    has_role,
    revoke_role,
)
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, PLUGIN, WHITELIST, PermissionScope
from sparkth.lib.testing import AuditEventsFetcher, make_role, make_user


def test_global_scope_name() -> None:
    assert GLOBAL.name == "global"


def test_role_not_found_carries_name() -> None:
    exc = RoleNotFound("teacher")
    assert exc.role_name == "teacher"
    assert "teacher" in str(exc)


async def test_role_assignment_global_scope_round_trips(session: AsyncSession) -> None:
    role = Role(name="grader")
    session.add(role)
    await session.flush()
    assert role.id is not None

    assignment = RoleAssignment(user_id=1, role_id=role.id, scope=GLOBAL.name, scope_object_id=None)
    session.add(assignment)
    await session.flush()

    assert assignment.id is not None
    assert assignment.scope == GLOBAL.name
    assert assignment.scope_object_id is None
    assert assignment.is_deleted is False


async def test_role_assignment_non_global_scope_round_trips(session: AsyncSession) -> None:
    role = Role(name="grader")
    session.add(role)
    await session.flush()
    assert role.id is not None

    assignment = RoleAssignment(user_id=1, role_id=role.id, scope="course", scope_object_id="42")
    session.add(assignment)
    await session.flush()

    assert assignment.id is not None
    assert assignment.scope == "course"
    assert assignment.scope_object_id == "42"


async def test_role_permission_round_trips(session: AsyncSession) -> None:
    role = Role(name="grader")
    session.add(role)
    await session.flush()
    assert role.id is not None

    session.add(RolePermission(role_id=role.id, permission="assignment.grade"))
    await session.flush()


async def test_assign_role_rejects_object_id_on_objectless_scope(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", [])
    with pytest.raises(InvalidScopeObjectId):
        await assign_role_to_user(user.id, "grader", GLOBAL, "42", session)


async def test_assign_role_requires_object_id_on_object_bearing_scope(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", [])
    # PermissionScope is object-bearing, so an assignment must be given an object id.
    with pytest.raises(InvalidScopeObjectId):
        await assign_role_to_user(user.id, "grader", PermissionScope("course"), None, session)


async def test_assign_role_refuses_a_scope_one_of_its_permissions_cannot_be_granted_at(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "group-manager", ["group.read", "user.read"])

    with pytest.raises(PermissionNotGrantableAtScope, match="user.read"):
        await assign_role_to_user(user.id, "group-manager", GROUP, "3", session)

    assert (await session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_to_users_gives_the_role_to_each_user_in_order(session: AsyncSession) -> None:
    alice, bob = await make_user(session, "alice"), await make_user(session, "bob")
    assert alice.id is not None and bob.id is not None
    await make_role(session, "grader", [])

    assignments = await grants_module.assign_role_to_users([bob.id, alice.id], "grader", GLOBAL, None, session)

    assert [assignment.user_id for assignment in assignments] == [bob.id, alice.id]
    assert await has_role(alice, "grader", GLOBAL, None, session)
    assert await has_role(bob, "grader", GLOBAL, None, session)


async def test_assign_role_to_users_reads_the_role_permissions_once_for_all_the_users(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    alice, bob = await make_user(session, "alice"), await make_user(session, "bob")
    assert alice.id is not None and bob.id is not None
    role = await make_role(session, "grader", [])
    read_role_ids = []
    get_role_permissions = roles_module.get_role_permissions

    async def count_and_get(role_id: int, session: AsyncSession) -> list[str]:
        read_role_ids.append(role_id)
        return await get_role_permissions(role_id, session)

    monkeypatch.setattr(roles_module, "get_role_permissions", count_and_get)

    await grants_module.assign_role_to_users([alice.id, bob.id], "grader", GLOBAL, None, session)

    assert read_role_ids == [role.id]


async def test_assign_role_to_users_gives_the_role_to_no_one_when_the_scope_is_refused(session: AsyncSession) -> None:
    alice, bob = await make_user(session, "alice"), await make_user(session, "bob")
    assert alice.id is not None and bob.id is not None
    await make_role(session, "group-manager", ["group.read", "user.read"])

    with pytest.raises(PermissionNotGrantableAtScope, match="user.read"):
        await grants_module.assign_role_to_users([alice.id, bob.id], "group-manager", GROUP, "3", session)

    assert (await session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_allows_a_scope_every_permission_can_be_granted_at(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "group-manager", ["group.read", "user.read"])
    await make_role(session, "group-editor", ["group.read", "group.update"])

    everywhere = await assign_role_to_user(user.id, "group-manager", GLOBAL, None, session)
    at_one_group = await assign_role_to_user(user.id, "group-editor", GROUP, "3", session)

    assert (everywhere.scope, at_one_group.scope) == ("global", "group")


async def test_assign_role_refuses_a_role_with_a_permission_that_is_no_longer_registered(
    session: AsyncSession,
) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "group-editor", ["group.read"])
    assert user.id is not None and role.id is not None
    session.add(RolePermission(role_id=role.id, permission="retired.permission"))
    await session.flush()

    with pytest.raises(PermissionNotFound, match="retired.permission"):
        await assign_role_to_user(user.id, "group-editor", GROUP, "3", session)

    assert (await session.exec(select(RoleAssignment))).all() == []


async def test_assign_role_allows_objectless_whitelist_scope(session: AsyncSession) -> None:
    # The former ck_role_assignment_scope CHECK forbade (non-global, NULL); it has been dropped,
    # and the whitelist scope is objectless, so a (whitelist, NULL) grant is valid.
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "wl", ["email.whitelist.read"])
    assignment = await assign_role_to_user(user.id, "wl", WHITELIST, None, session)
    assert assignment.id is not None
    assert assignment.scope == "whitelist"
    assert assignment.scope_object_id is None


async def test_can_denies_without_assignment(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is False


async def test_can_allows_with_assigned_role(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is True


async def test_can_denies_permission_at_other_scope(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope="course", scope_object_id="1"))
    await session.flush()
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is False


async def test_assign_role_creates_assignment(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", ["assignment.grade"])
    assignment = await assign_role_to_user(user.id, "grader", GLOBAL, None, session)
    assert assignment.id is not None
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is True


async def test_assign_role_unknown_role_raises(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    with pytest.raises(RoleNotFound):
        await assign_role_to_user(user.id, "nope", GLOBAL, None, session)


async def test_assign_role_to_users_stores_every_new_assignment_in_one_insert(session: AsyncSession) -> None:
    users = [await make_user(session, name) for name in ("alice", "bob", "carol")]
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
        if statement.startswith("INSERT INTO role_assignment"):
            inserts.append(statement)

    bind = session.sync_session.get_bind()
    event.listen(bind, "before_cursor_execute", note_insert)
    try:
        await grants_module.assign_role_to_users(
            [user.id for user in users if user.id], "grader", GLOBAL, None, session
        )
    finally:
        event.remove(bind, "before_cursor_execute", note_insert)

    assert len(inserts) == 1
    assert len((await session.exec(select(RoleAssignment))).all()) == 3


async def test_assign_role_to_users_keeps_the_assignment_a_user_already_holds(
    session: AsyncSession, audit_events: AuditEventsFetcher
) -> None:
    alice, bob = await make_user(session, "alice"), await make_user(session, "bob")
    assert alice.id is not None and bob.id is not None
    await make_role(session, "grader", [])
    held = await assign_role_to_user(alice.id, "grader", GLOBAL, None, session)

    assignments = await grants_module.assign_role_to_users([alice.id, bob.id], "grader", GLOBAL, None, session)

    assert [assignment.user_id for assignment in assignments] == [alice.id, bob.id]
    assert assignments[0].id == held.id
    assert [recorded.target_id for recorded in await audit_events()] == [str(alice.id), str(bob.id)]


async def test_assign_role_to_users_gives_the_role_once_to_a_user_listed_twice(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    assert alice.id is not None
    await make_role(session, "grader", [])

    first, second = await grants_module.assign_role_to_users([alice.id, alice.id], "grader", GLOBAL, None, session)

    assert first.id == second.id
    assert len((await session.exec(select(RoleAssignment))).all()) == 1


async def test_get_or_create_role_assignment_recovers_from_concurrent_insert(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate the check-then-insert race: a concurrent request already created the
    # assignment, but this call's existence check misses it (the TOCTOU window), so it
    # tries to insert and hits the unique index. It must recover by re-querying
    # and returning the existing row, not surface the IntegrityError as a 500.
    user = await make_user(session, "alice")
    role = await make_role(session, "grader", [])
    assert user.id is not None and role.id is not None
    existing = RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None)
    session.add(existing)
    await session.flush()

    real_find = grants_module._get_role_assignment_or_none
    calls = {"n": 0}

    async def find_missing_first(
        user_id: int,
        role_id: int,
        permission_scope: PermissionScope,
        scope_object_id: str | None,
        db: AsyncSession,
    ) -> RoleAssignment | None:
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # the existence check misses, as if the concurrent row isn't visible yet
        return await real_find(user_id, role_id, permission_scope, scope_object_id, db)

    monkeypatch.setattr(grants_module, "_get_role_assignment_or_none", find_missing_first)

    result = await grants_module._get_or_create_role_assignment(user.id, role.id, "grader", GLOBAL, None, session)

    assert result.id == existing.id


async def test_revoke_role_revokes_access(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", ["assignment.grade"])
    await assign_role_to_user(user.id, "grader", GLOBAL, None, session)
    await revoke_role(user.id, "grader", GLOBAL, None, session)
    assert await can(user, Permission("assignment.grade"), GLOBAL, None, session) is False


async def test_revoke_role_returns_the_number_of_assignments_revoked(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", ["assignment.grade"])
    await assign_role_to_user(user.id, "grader", GLOBAL, None, session)
    assert await revoke_role(user.id, "grader", GLOBAL, None, session) == 1
    assert await revoke_role(user.id, "grader", GLOBAL, None, session) == 0


async def test_revoke_role_returns_zero_for_an_unknown_role(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    assert await revoke_role(user.id, "nope", GLOBAL, None, session) == 0


async def test_revoke_role_rejects_an_object_id_on_an_objectless_scope(session: AsyncSession) -> None:
    with pytest.raises(InvalidScopeObjectId):
        await revoke_role(1, "grader", GLOBAL, "42", session)


async def test_revoke_role_rejects_a_missing_object_id_on_an_object_bearing_scope(session: AsyncSession) -> None:
    with pytest.raises(InvalidScopeObjectId):
        await revoke_role(1, "grader", PLUGIN, None, session)


async def test_revoke_role_noop_when_no_assignment(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", ["assignment.grade"])
    await revoke_role(user.id, "grader", GLOBAL, None, session)


async def test_has_role_false_without_assignment(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await make_role(session, "admin", [])
    assert await has_role(user, "admin", GLOBAL, None, session) is False


async def test_has_role_true_when_assigned(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "admin", [])
    await assign_role_to_user(user.id, "admin", GLOBAL, None, session)
    assert await has_role(user, "admin", GLOBAL, None, session) is True


async def test_has_role_is_scope_specific(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", [])
    await assign_role_to_user(user.id, "grader", PermissionScope("course"), "1", session)
    # The same role at a different scope must not satisfy the global check.
    assert await has_role(user, "grader", GLOBAL, None, session) is False
    assert await has_role(user, "grader", PermissionScope("course"), "course:1", session) is True


async def test_has_role_false_after_revoke(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "admin", [])
    await assign_role_to_user(user.id, "admin", GLOBAL, None, session)
    await revoke_role(user.id, "admin", GLOBAL, None, session)
    assert await has_role(user, "admin", GLOBAL, None, session) is False


async def test_can_cascades_from_global_to_whitelist(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "admin", ["email.whitelist.read"])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()
    # A global grant satisfies a check at the descendant whitelist scope.
    assert await can(user, EMAIL_WHITELIST_READ, WHITELIST, None, session) is True


async def test_can_allows_direct_whitelist_grant(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "wl", ["email.whitelist.read"])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope="whitelist", scope_object_id=None))
    await session.flush()
    assert await can(user, EMAIL_WHITELIST_READ, WHITELIST, None, session) is True


async def test_can_denies_whitelist_without_grant(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert await can(user, EMAIL_WHITELIST_READ, WHITELIST, None, session) is False


async def test_can_child_grant_does_not_satisfy_parent_check(session: AsyncSession) -> None:
    # Cascade is parent->child only: a whitelist (child) grant must NOT satisfy a GLOBAL check.
    user = await make_user(session, "alice")
    role = await make_role(session, "wl", ["email.whitelist.read"])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope="whitelist", scope_object_id=None))
    await session.flush()
    assert await can(user, EMAIL_WHITELIST_READ, GLOBAL, None, session) is False


ORG = PermissionScope("org", parent=GLOBAL)
COURSE = PermissionScope("course", parent=ORG)
QUIZ = PermissionScope("quiz", parent=COURSE)
QUIZ_PATH = "org:5/course:123/quiz:777"


async def grant_at(session: AsyncSession, username: str, permission: str, scope: str, object_id: str | None) -> User:
    user = await make_user(session, username)
    role = await make_role(session, f"role-{username}", [permission])
    assert user.id is not None and role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=scope, scope_object_id=object_id))
    await session.flush()
    return user


async def test_can_cascades_from_ancestor_object_through_scope_path(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "org", "5")
    assert await can(user, Permission("quiz.grade"), QUIZ, QUIZ_PATH, session) is True


async def test_can_denies_grant_at_a_different_ancestor_object(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "org", "6")
    assert await can(user, Permission("quiz.grade"), QUIZ, QUIZ_PATH, session) is False


async def test_can_with_a_path_ending_at_another_object_raises(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "org", "5")
    with pytest.raises(ValueError):
        await can(user, Permission("quiz.grade"), COURSE, QUIZ_PATH, session)


async def test_can_does_not_cascade_upward(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "quiz", "777")
    assert await can(user, Permission("quiz.grade"), COURSE, "org:5/course:123", session) is False


async def test_can_at_a_single_segment_path_ignores_object_bearing_grants_on_ancestors(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "org", "5")
    assert await can(user, Permission("quiz.grade"), QUIZ, "quiz:777", session) is False


async def test_can_still_cascades_global_grant_with_path(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "global", None)
    assert await can(user, Permission("quiz.grade"), QUIZ, QUIZ_PATH, session) is True


async def test_has_role_cascades_from_ancestor_object_through_scope_path(session: AsyncSession) -> None:
    user = await grant_at(session, "alice", "quiz.grade", "org", "5")
    assert await has_role(user, "role-alice", QUIZ, QUIZ_PATH, session) is True
    assert await has_role(user, "role-alice", QUIZ, "quiz:777", session) is False


def test_facade_exposes_public_surface() -> None:
    from sparkth.core.permissions.scopes import GLOBAL, ObjectlessPermissionScope, PermissionScope
    from sparkth.lib import permissions as facade
    from sparkth.lib.permissions import exceptions as exceptions_facade
    from sparkth.lib.permissions import hooks as hooks_facade
    from sparkth.lib.permissions import scopes as scopes_facade

    assert facade.can is can
    assert facade.assign_role_to_user is assign_role_to_user
    assert facade.revoke_role is revoke_role
    assert facade.has_role is has_role
    assert facade.get_permission is get_permission
    assert facade.get_permission_scope is get_permission_scope
    # Permission exception classes are re-exported from the sparkth.lib.permissions.exceptions
    # submodule (not the package facade), mirroring the hooks and scopes submodules.
    assert not hasattr(facade, "RoleNotFound")
    assert exceptions_facade.RoleNotFound is RoleNotFound
    assert exceptions_facade.PermissionNotFound is PermissionNotFound
    assert exceptions_facade.PermissionScopeNotFound is PermissionScopeNotFound
    from sparkth.core.permissions.exceptions import GroupAlreadyExists, GroupNotFound

    assert exceptions_facade.GroupNotFound is GroupNotFound
    assert exceptions_facade.GroupAlreadyExists is GroupAlreadyExists
    # The registration hooks are re-exported from the sparkth.lib.permissions.hooks submodule
    # (not the package facade), so plugins import them from there.
    assert hooks_facade.PERMISSIONS is PERMISSIONS
    assert hooks_facade.PERMISSION_SCOPES is PERMISSION_SCOPES
    # The scope class and the GLOBAL root are re-exported from the sparkth.lib.permissions.scopes
    # submodule (not the package facade), so plugins import them from there.
    assert scopes_facade.PermissionScope is PermissionScope
    assert scopes_facade.ObjectlessPermissionScope is ObjectlessPermissionScope
    assert scopes_facade.GLOBAL is GLOBAL


async def test_assign_role_is_idempotent(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    assert user.id is not None
    await make_role(session, "grader", ["assignment.grade"])

    first = await assign_role_to_user(user.id, "grader", GLOBAL, None, session)
    second = await assign_role_to_user(user.id, "grader", GLOBAL, None, session)

    assert first.id == second.id
    active = (
        await session.exec(
            select(RoleAssignment).where(
                RoleAssignment.user_id == user.id,
                RoleAssignment.is_deleted == False,
            )
        )
    ).all()
    assert len(active) == 1


async def test_duplicate_active_global_assignment_is_rejected(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and role.id is not None

    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()

    # Savepoint so the expected violation rolls back without poisoning the
    # fixture's outer transaction.
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))


async def test_soft_deleted_assignment_does_not_block_reassignment(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "grader", ["assignment.grade"])
    assert user.id is not None and role.id is not None

    revoked = RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None)
    session.add(revoked)
    await session.flush()
    revoked.soft_delete()
    session.add(revoked)
    await session.flush()

    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()


def test_get_permission_returns_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PERMISSIONS, "_items", {})
    permission = Permission("assignment.grade")
    PERMISSIONS.add_item(permission)

    assert get_permission("assignment.grade") is permission


def test_get_permission_raises_for_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PERMISSIONS, "_items", {})

    with pytest.raises(PermissionNotFound):
        get_permission("nope")


def test_get_permission_scope_returns_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PERMISSION_SCOPES, "_items", {})
    scope = PermissionScope("course")
    PERMISSION_SCOPES.add_item(scope)

    assert get_permission_scope("course") is scope


def test_get_permission_scope_raises_for_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PERMISSION_SCOPES, "_items", {})

    with pytest.raises(PermissionScopeNotFound):
        get_permission_scope("course")


def test_get_permission_reads_the_global_hook() -> None:
    # Unpatched: resolves against the real PERMISSIONS hook, which carries the core
    # email-whitelist permissions registered at import.
    assert get_permission("email.whitelist.read") is EMAIL_WHITELIST_READ
