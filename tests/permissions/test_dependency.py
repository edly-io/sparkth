from collections.abc import Callable
from typing import cast
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.core.permissions.models import Role, RoleAssignment
from sparkth.core.permissions.scopes import PERMISSION_SCOPES, PermissionScope
from sparkth.core.permissions.scopes.mixins import ScopeObjectMixin
from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.scopes import GLOBAL
from sparkth.lib.testing import grant_global_permission, grant_permission_at_scope, make_user
from tests.permissions.nested_scopes import COURSE, ORG, NestedCourse, register_nested_scopes


class _Course(ScopeObjectMixin):
    scope = PermissionScope("course", parent=GLOBAL)
    id: int


async def course_id() -> str:
    return "5"


async def other_id() -> str:
    return "6"


async def course() -> _Course:
    return _Course(id=42, parent_scope_path="org:5")


async def other_course() -> _Course:
    return _Course(id=42, parent_scope_path="org:6")


@pytest.fixture
def course_scope(monkeypatch: pytest.MonkeyPatch) -> PermissionScope:
    """Register a 'course' scope, under an 'org' scope, on the global hook for the duration of one test.

    PERMISSION_SCOPES is a process-wide singleton with no reset and a duplicate guard, so
    patch its backing dict via monkeypatch (auto-restored) rather than calling create()/
    add_item(), which would leak the scope into every later test.
    """
    scope = PermissionScope("course", parent=PermissionScope("org", parent=GLOBAL))
    monkeypatch.setitem(PERMISSION_SCOPES._items, "course", scope)
    return scope


@pytest.fixture
def nested_scopes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register the nested org, course and quiz scopes for one test."""
    register_nested_scopes(monkeypatch)


async def get_course_id_42() -> int:
    return 42


async def _seed_course_and_holder(session: AsyncSession, org_id: str) -> User:
    """Store course 42 under ``nested_org:5`` and make a user who holds ``assignment.grade`` at an org.

    Args:
        session: The database session to write through.
        org_id: The id of the org the user holds the permission at.

    Returns:
        The user who holds the permission.
    """
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    user = await make_user(session, "ora")
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", ORG, org_id)
    await session.commit()
    return user


async def _seed(session: AsyncSession, username: str, permission: str | None) -> User:
    user = await make_user(session, username)
    if permission is not None:
        await grant_global_permission(session, cast(int, user.id), permission)
    return user


async def test_dependency_allows_when_granted(session: AsyncSession, gated_client: Callable[..., AsyncClient]) -> None:
    user = await _seed(session, "alice", "assignment.grade")
    dep = Permission("assignment.grade").require(GLOBAL)
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 200


async def test_dependency_denies_without_permission(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "bob", None)
    dep = Permission("assignment.grade").require(GLOBAL)
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 403


async def test_dependency_resolves_scope_from_path_params(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "carol", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")
    dep = Permission("assignment.grade").require_for_object(course_scope, path_param="course_id")

    async with gated_client(dep, user, "/c/{course_id}") as client:
        assert (await client.get("/c/5")).status_code == 200
        assert (await client.get("/c/9")).status_code == 403


async def test_dependency_raises_for_missing_path_param(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    # path_param names a path parameter the route doesn't provide — a wiring error, not an auth
    # failure. The dependency raises a plain exception (FastAPI turns it into a 500), never a
    # silent 403.
    user = await _seed(session, "dave", None)
    dep = Permission("assignment.grade").require_for_object(course_scope, path_param="course_id")
    async with gated_client(dep, user) as client:
        with pytest.raises(RuntimeError):
            await client.get("/probe")


async def test_dependency_denies_admin_role_without_the_checked_permission(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    # Holding the global admin role is not a bypass: authorization is purely permission-based,
    # so an admin role that does not grant the checked permission is still denied.
    user = await _seed(session, "erin", None)
    assert user.id is not None
    role = Role(name="admin")
    session.add(role)
    await session.flush()
    assert role.id is not None
    session.add(RoleAssignment(user_id=user.id, role_id=role.id, scope=GLOBAL.name, scope_object_id=None))
    await session.flush()

    dep = Permission("assignment.grade").require(GLOBAL)
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 403


def test_require_object_bearing_scope_is_rejected(course_scope: PermissionScope) -> None:
    with pytest.raises(ValueError, match="is object-bearing"):
        Permission("assignment.grade").require(course_scope)


def test_require_for_object_objectless_scope_is_rejected() -> None:
    with pytest.raises(ValueError, match="is objectless"):
        Permission("assignment.grade").require_for_object(GLOBAL, object_id="5")


def test_require_for_object_without_an_object_is_rejected(course_scope: PermissionScope) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        Permission("assignment.grade").require_for_object(course_scope)


def test_require_for_object_with_more_than_one_object_is_rejected(course_scope: PermissionScope) -> None:
    permission = Permission("assignment.grade")
    with pytest.raises(ValueError, match="exactly one"):
        permission.require_for_object(course_scope, object_id="5", path_param="course_id")
    with pytest.raises(ValueError, match="exactly one"):
        permission.require_for_object(course_scope, object_id="5", dependency=course_id)
    with pytest.raises(ValueError, match="exactly one"):
        permission.require_for_object(course_scope, path_param="course_id", dependency=course_id)
    with pytest.raises(ValueError, match="exactly one"):
        permission.require_for_object(course_scope, object_id="5", path_param="course_id", dependency=course_id)


async def test_require_objectless_scope_allows_no_param(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    # require(GLOBAL) with no object id authorizes a global grant.
    user = await _seed(session, "gwen", "assignment.grade")
    dep = Permission("assignment.grade").require(GLOBAL)
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 200


async def test_require_fixed_object_id(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "hank", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")
    granted = Permission("assignment.grade").require_for_object(course_scope, object_id="5")
    other = Permission("assignment.grade").require_for_object(course_scope, object_id="6")

    async with gated_client(granted, user) as client:
        assert (await client.get("/probe")).status_code == 200
    async with gated_client(other, user) as client:
        assert (await client.get("/probe")).status_code == 403


async def test_require_object_id_dependency_returning_str(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "ivy", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")

    granted = Permission("assignment.grade").require_for_object(course_scope, dependency=course_id)
    other = Permission("assignment.grade").require_for_object(course_scope, dependency=other_id)
    async with gated_client(granted, user) as client:
        assert (await client.get("/probe")).status_code == 200
    async with gated_client(other, user) as client:
        assert (await client.get("/probe")).status_code == 403


async def test_require_object_id_dependency_returning_a_scope_object_cascades(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "jay", None)
    await grant_permission_at_scope(
        session, cast(int, user.id), "assignment.grade", PermissionScope("org", parent=GLOBAL), "5"
    )

    granted = Permission("assignment.grade").require_for_object(course_scope, dependency=course)
    other = Permission("assignment.grade").require_for_object(course_scope, dependency=other_course)
    async with gated_client(granted, user) as client:
        assert (await client.get("/probe")).status_code == 200
    async with gated_client(other, user) as client:
        assert (await client.get("/probe")).status_code == 403


@pytest.mark.usefixtures("nested_scopes")
@pytest.mark.parametrize(("org_id", "expected"), [("5", 200), ("6", 403)])
async def test_a_path_parameter_guard_checks_the_stored_path(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], org_id: str, expected: int
) -> None:
    user = await _seed_course_and_holder(session, org_id)
    dep = Permission("assignment.grade").require_for_object(COURSE, path_param="course_id")
    async with gated_client(dep, user, path="/probe/{course_id}") as client:
        assert (await client.get("/probe/42")).status_code == expected


@pytest.mark.usefixtures("nested_scopes")
@pytest.mark.parametrize(("org_id", "expected"), [("5", 200), ("6", 403)])
async def test_a_fixed_id_guard_checks_the_stored_path(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], org_id: str, expected: int
) -> None:
    user = await _seed_course_and_holder(session, org_id)
    dep = Permission("assignment.grade").require_for_object(COURSE, object_id="42")
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == expected


@pytest.mark.usefixtures("nested_scopes")
@pytest.mark.parametrize(("org_id", "expected"), [("5", 200), ("6", 403)])
async def test_a_guard_given_an_id_by_a_dependency_checks_the_stored_path(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], org_id: str, expected: int
) -> None:
    user = await _seed_course_and_holder(session, org_id)
    dep = Permission("assignment.grade").require_for_object(COURSE, dependency=get_course_id_42)
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == expected


async def test_a_guard_on_a_scope_without_a_model_runs_only_the_permission_query(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "kim", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")
    await session.commit()
    dep = Permission("assignment.grade").require_for_object(course_scope, object_id="5")
    with patch.object(session, "exec", wraps=session.exec) as spy:
        async with gated_client(dep, user) as client:
            assert (await client.get("/probe")).status_code == 200
    assert spy.call_count == 1


@pytest.mark.usefixtures("nested_scopes")
async def test_an_unauthenticated_request_is_refused_before_the_path_is_looked_up(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    dep = Permission("assignment.grade").require_for_object(COURSE, path_param="course_id")
    with patch.object(session, "exec", wraps=session.exec) as spy:
        async with gated_client(dep, path="/probe/{course_id}") as client:
            assert (await client.get("/probe/42")).status_code == 401
    assert spy.call_count == 0
