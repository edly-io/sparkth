from collections.abc import Callable
from typing import cast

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


async def _seed(session: AsyncSession, username: str, permission: str | None) -> User:
    user = await make_user(session, username)
    if permission is not None:
        await grant_global_permission(session, cast(int, user.id), permission)
    return user


async def test_dependency_allows_when_granted(session: AsyncSession, gated_client: Callable[..., AsyncClient]) -> None:
    user = await _seed(session, "alice", "assignment.grade")
    dep = Permission("assignment.grade").require_globally()
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 200


async def test_dependency_denies_without_permission(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "bob", None)
    dep = Permission("assignment.grade").require_globally()
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 403


async def test_dependency_resolves_scope_from_path_params(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "carol", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")
    dep = Permission("assignment.grade", scope=course_scope).require(course_scope, "course_id")

    async with gated_client(dep, user, "/c/{course_id}") as client:
        assert (await client.get("/c/5")).status_code == 200
        assert (await client.get("/c/9")).status_code == 403


async def test_dependency_raises_for_missing_scope_param(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    # scope_param names a path parameter the route doesn't provide — a wiring error, not an auth
    # failure. The dependency raises a plain exception (FastAPI turns it into a 500), never a
    # silent 403.
    user = await _seed(session, "dave", None)
    dep = Permission("assignment.grade", scope=course_scope).require(course_scope, "course_id")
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

    dep = Permission("assignment.grade").require_globally()
    async with gated_client(dep, user) as client:
        assert (await client.get("/probe")).status_code == 403


def test_require_objectless_scope_rejects_scope_param() -> None:
    # GLOBAL is objectless -> naming a path param is a wiring error, caught at definition time.
    with pytest.raises(ValueError):
        Permission("assignment.grade").require(GLOBAL, "course_id")


def test_require_object_bearing_scope_requires_a_scope_param(course_scope: PermissionScope) -> None:
    with pytest.raises(ValueError):
        Permission("assignment.grade", scope=course_scope).require(course_scope)


def test_require_for_object_objectless_scope_is_rejected() -> None:
    with pytest.raises(ValueError):
        Permission("assignment.grade").require_for_object(GLOBAL, "5")


def test_a_check_below_the_scope_a_permission_declares_is_a_wiring_error(course_scope: PermissionScope) -> None:
    # A grant can never be made below the permission's own scope, so such a check could never pass.
    permission = Permission("assignment.grade", scope=GLOBAL)
    with pytest.raises(ValueError, match="assignment.grade"):
        permission.require(course_scope, "course_id")
    with pytest.raises(ValueError, match="assignment.grade"):
        permission.require_for_object(course_scope, "5")
    with pytest.raises(ValueError, match="assignment.grade"):
        permission.require_for_any_object(course_scope)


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
    granted = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, "5")
    other = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, "6")

    async with gated_client(granted, user) as client:
        assert (await client.get("/probe")).status_code == 200
    async with gated_client(other, user) as client:
        assert (await client.get("/probe")).status_code == 403


async def test_require_object_id_dependency_returning_str(
    session: AsyncSession, course_scope: PermissionScope, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _seed(session, "ivy", None)
    await grant_permission_at_scope(session, cast(int, user.id), "assignment.grade", course_scope, "5")

    granted = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, course_id)
    other = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, other_id)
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

    granted = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, course)
    other = Permission("assignment.grade", scope=course_scope).require_for_object(course_scope, other_course)
    async with gated_client(granted, user) as client:
        assert (await client.get("/probe")).status_code == 200
    async with gated_client(other, user) as client:
        assert (await client.get("/probe")).status_code == 403
