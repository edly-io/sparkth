"""Tests for the role-management API (sparkth/api/v1/permissions)."""

import functools
import uuid
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.orm import make_transient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.api.v1.permissions.routes.roles import _build_role_response
from sparkth.core.db import get_engine
from sparkth.core.models.user import User
from sparkth.core.permissions import PERMISSIONS, Permission
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.enums import PermissionRisk
from sparkth.core.permissions.models import Role, RoleAssignment, RolePermission
from sparkth.core.permissions.types import RoleAssigneeCounts
from sparkth.lib.auth import get_current_user
from sparkth.lib.permissions.scopes import GLOBAL
from sparkth.lib.testing import (
    AddTranslation,
    AuditEventsFetcher,
    add_role_assignment,
    assign_through_group,
    grant_permissions,
    make_role,
    make_user,
    make_user_with_permissions,
)


def _record_statement(
    sink: list[str],
    conn: object,
    cursor: object,
    statement: str,
    parameters: object,
    context: object,
    executemany: bool,
) -> None:
    """SQLAlchemy before_cursor_execute listener that appends each SQL statement to sink."""
    sink.append(statement)


ROLE_PERMISSIONS = ["role.create", "role.read", "role.update", "role.delete", "permission.read"]


@pytest.fixture(autouse=True)
def _register_assignable_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    # add_role_permission validates the permission against the registry; register it on the
    # PERMISSIONS hook for one test (monkeypatch restores the backing dict afterwards).
    monkeypatch.setitem(
        PERMISSIONS._items,
        "assignment.grade",
        Permission(
            "assignment.grade",
            "Grade assignments",
            "Mark submissions.",
            "Courses",
            risks=(PermissionRisk.DELETES,),
        ),
    )


def _uniq(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _override_current_user(client: AsyncClient, user: User) -> None:
    transport = cast(ASGITransport, client._transport)
    app_instance = cast(FastAPI, transport.app)
    snapshot = User(
        id=user.id,
        name=user.name,
        username=user.username,
        email=user.email,
        hashed_password=user.hashed_password,
    )
    make_transient(snapshot)

    async def override() -> User:
        return snapshot

    app_instance.dependency_overrides[get_current_user] = override


async def test_create_role_returns_201(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.post("/api/v1/permissions/roles", json={"name": "grader", "description": "Grades"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "grader"
    assert body["description"] == "Grades"
    assert body["permissions"] == []


async def test_create_role_with_permissions_returns_them(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.post(
        "/api/v1/permissions/roles", json={"name": "grader", "permissions": ["role.update", "role.read"]}
    )
    assert response.status_code == 201
    assert sorted(response.json()["permissions"]) == ["role.read", "role.update"]
    assert response.json()["risks"] == ["delegates_access", "private_data"]


async def test_create_role_with_an_unregistered_permission_returns_422_and_creates_nothing(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.post(
        "/api/v1/permissions/roles", json={"name": "grader", "permissions": ["bogus.unregistered"]}
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Permission not found: bogus.unregistered"
    assert (await session.exec(select(Role).where(Role.name == "grader"))).first() is None


async def test_create_role_duplicating_a_role_grants_its_registered_permissions(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    source = Role(name="course_author")
    session.add(source)
    await session.flush()
    assert source.id is not None
    session.add_all(
        RolePermission(role_id=source.id, permission=permission)
        for permission in ["role.read", "role.update", "retired.permission"]
    )
    await session.commit()

    response = await client.post("/api/v1/permissions/roles", json={"name": "grader", "duplicate_of": source.id})

    assert response.status_code == 201
    assert sorted(response.json()["permissions"]) == ["role.read", "role.update"]


async def test_create_role_duplicating_a_missing_role_returns_404_and_creates_nothing(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.post("/api/v1/permissions/roles", json={"name": "grader", "duplicate_of": 999999})
    assert response.status_code == 404
    assert (await session.exec(select(Role).where(Role.name == "grader"))).first() is None


async def test_create_role_with_both_permissions_and_a_role_to_duplicate_returns_422(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.post(
        "/api/v1/permissions/roles", json={"name": "grader", "permissions": ["role.read"], "duplicate_of": 1}
    )
    assert response.status_code == 422
    assert (await session.exec(select(Role).where(Role.name == "grader"))).first() is None


@pytest.mark.parametrize("body", [{"name": "grader"}, {"name": "grader", "permissions": ["role.read"]}])
async def test_creating_a_role_needs_role_update_too(
    body: dict[str, object], client: AsyncClient, session: AsyncSession, audit_events: AuditEventsFetcher
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ["role.create"]))
    response = await client.post("/api/v1/permissions/roles", json=body)

    assert response.status_code == 403
    assert (await session.exec(select(Role).where(Role.name == "grader"))).first() is None
    event = (await audit_events())[-1]
    assert (event.category, event.action, event.target_id, event.error_detail) == (
        "permission",
        "denied",
        "role.update",
        "scope=global",
    )


async def test_create_duplicate_role_returns_409(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    await client.post("/api/v1/permissions/roles", json={"name": "grader"})
    response = await client.post("/api/v1/permissions/roles", json={"name": "grader"})
    assert response.status_code == 409
    assert response.json()["detail"] == "Role already exists: grader"


async def test_list_roles_returns_them(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    await client.post("/api/v1/permissions/roles", json={"name": "grader"})
    response = await client.get("/api/v1/permissions/roles")
    assert response.status_code == 200
    assert any(r["name"] == "grader" for r in response.json())


async def test_role_response_says_whether_the_role_is_builtin(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    custom = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    builtin = Role(name="admin", description="Ships with Sparkth", is_builtin=True)
    session.add(builtin)
    await session.commit()

    assert custom["is_builtin"] is False
    got = (await client.get(f"/api/v1/permissions/roles/{builtin.id}")).json()
    assert got["is_builtin"] is True
    listed = {role["name"]: role["is_builtin"] for role in (await client.get("/api/v1/permissions/roles")).json()}
    assert listed["grader"] is False
    assert listed["admin"] is True


async def test_get_role_returns_it(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    response = await client.get(f"/api/v1/permissions/roles/{created['id']}")
    assert response.status_code == 200
    assert response.json()["name"] == "grader"


async def test_get_missing_role_returns_404(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    response = await client.get("/api/v1/permissions/roles/99999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Role not found: 99999"


async def test_update_role(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    response = await client.patch(f"/api/v1/permissions/roles/{created['id']}", json={"description": "Updated"})
    assert response.status_code == 200
    assert response.json()["description"] == "Updated"


async def test_update_role_empty_body_returns_422(client: AsyncClient, session: AsyncSession) -> None:
    # A fully-empty update would silently no-op; it must be rejected before hitting the DB.
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    assert (await client.patch(f"/api/v1/permissions/roles/{created['id']}", json={})).status_code == 422


async def test_update_role_only_null_fields_returns_422(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    response = await client.patch(f"/api/v1/permissions/roles/{created['id']}", json={"description": None})
    assert response.status_code == 422


async def test_delete_role_returns_204(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    response = await client.delete(f"/api/v1/permissions/roles/{created['id']}")
    assert response.status_code == 204
    assert (await client.get(f"/api/v1/permissions/roles/{created['id']}")).status_code == 404


async def test_delete_assigned_role_returns_204(client: AsyncClient, session: AsyncSession) -> None:
    user = await make_user_with_permissions(session, ROLE_PERMISSIONS)
    assert user.id is not None
    _override_current_user(client, user)
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    session.add(RoleAssignment(user_id=user.id, role_id=created["id"], scope="global", scope_object_id=None))
    await session.flush()
    assert (await client.delete(f"/api/v1/permissions/roles/{created['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/permissions/roles/{created['id']}")).status_code == 404


async def test_set_permissions_replaces_the_roles_permissions(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    path = f"/api/v1/permissions/roles/{created['id']}/permissions"
    await client.put(path, json={"permissions": ["assignment.grade"]})

    response = await client.put(path, json={"permissions": ["role.read", "role.update"]})

    assert response.status_code == 200
    assert sorted(response.json()["permissions"]) == ["role.read", "role.update"]


async def test_set_unregistered_permission_returns_422_and_changes_nothing(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    path = f"/api/v1/permissions/roles/{created['id']}/permissions"
    await client.put(path, json={"permissions": ["assignment.grade"]})

    response = await client.put(path, json={"permissions": ["role.read", "bogus.unregistered"]})

    assert response.status_code == 422
    assert response.json()["detail"] == "Permission not found: bogus.unregistered"
    assert (await client.get(f"/api/v1/permissions/roles/{created['id']}")).json()["permissions"] == [
        "assignment.grade"
    ]


async def test_set_permissions_needs_role_update(client: AsyncClient, session: AsyncSession) -> None:
    role = await _add_role_with_permission(session, "assignment.grade")
    _override_current_user(client, await make_user_with_permissions(session, ["role.read"]))

    response = await client.put(f"/api/v1/permissions/roles/{role.id}/permissions", json={"permissions": []})

    assert response.status_code == 403


async def _get_listed_permission(
    client: AsyncClient, name: str, headers: dict[str, str] | None = None
) -> dict[str, object]:
    """Return the entry ``GET /api/v1/permissions`` lists for the permission named ``name``."""
    response = await client.get("/api/v1/permissions", headers=headers)
    assert response.status_code == 200
    return cast(dict[str, object], next(entry for entry in response.json() if entry["name"] == name))


async def test_available_permissions_lists_registered(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))

    assert await _get_listed_permission(client, "assignment.grade") == {
        "name": "assignment.grade",
        "label": "Grade assignments",
        "description": "Mark submissions.",
        "category": "Courses",
        "risks": ["deletes"],
        "requires": [],
    }


async def test_a_core_permission_is_listed_with_what_it_is_for(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))

    assert await _get_listed_permission(client, "role.update") == {
        "name": "role.update",
        "label": "Edit roles",
        "description": "Rename roles and change their permissions.",
        "category": "Users & access",
        "risks": ["delegates_access"],
        "requires": [],
    }


async def test_a_permission_is_listed_in_the_request_language(
    client: AsyncClient, session: AsyncSession, translation_catalog: AddTranslation
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    translation_catalog("Edit roles", "Editar roles")
    translation_catalog("Users & access", "Usuarios y acceso")

    listed = await _get_listed_permission(client, "role.update", {"Accept-Language": "es"})

    assert (listed["label"], listed["category"]) == ("Editar roles", "Usuarios y acceso")


async def test_available_requires_permission_read(client: AsyncClient, session: AsyncSession) -> None:
    # The permission listing is gated on permission.read — holding the role.* permissions (which
    # manage roles) does not grant access to it.
    _override_current_user(client, await make_user_with_permissions(session, ["role.read"]))
    assert (await client.get("/api/v1/permissions")).status_code == 403


async def test_regular_user_is_forbidden(client: AsyncClient, session: AsyncSession) -> None:
    # A user without any of the gating permissions cannot reach the endpoints.
    _override_current_user(client, await make_user_with_permissions(session, []))
    assert (await client.get("/api/v1/permissions/roles")).status_code == 403
    assert (await client.post("/api/v1/permissions/roles", json={"name": "x"})).status_code == 403
    assert (await client.get("/api/v1/permissions")).status_code == 403


async def _add_role_with_permission(session: AsyncSession, permission: str) -> Role:
    role = Role(name=_uniq("role"))
    session.add(role)
    await session.flush()
    assert role.id is not None
    session.add(RolePermission(role_id=role.id, permission=permission))
    await session.flush()
    return role


async def test_list_roles_returns_each_roles_own_permissions(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    grader = await _add_role_with_permission(session, "assignment.grade")
    viewer = await _add_role_with_permission(session, "assignment.view")
    body = {role["id"]: role["permissions"] for role in (await client.get("/api/v1/permissions/roles")).json()}
    assert body[grader.id] == ["assignment.grade"]
    assert body[viewer.id] == ["assignment.view"]


async def test_list_roles_does_not_n_plus_1_on_permissions(client: AsyncClient, session: AsyncSession) -> None:
    # Grants for all roles must be fetched in a single batched query, not one SELECT per role.
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    for _ in range(5):
        await _add_role_with_permission(session, "assignment.grade")

    statements: list[str] = []
    listener = functools.partial(_record_statement, statements)
    sync_engine = get_engine().sync_engine
    event.listen(sync_engine, "before_cursor_execute", listener)
    try:
        response = await client.get("/api/v1/permissions/roles")
    finally:
        event.remove(sync_engine, "before_cursor_execute", listener)

    assert response.status_code == 200
    role_permission_selects = [
        s for s in statements if s.lstrip().lower().startswith("select") and "role_permission" in s.lower()
    ]
    # One permission-gate check (can()) + one batched grants query — not one grants query per role.
    assert len(role_permission_selects) <= 2, role_permission_selects


def test_build_role_response_without_id_raises() -> None:
    # A persisted role always has an id; if it is missing we fail loudly with a real guard, not a
    # bare assert (which `python -O` would strip), so RoleResponse is never built from bad data.
    with pytest.raises(RuntimeError):
        _build_role_response(Role(name="x"), [], RoleAssigneeCounts(user_count=0, group_count=0))


async def test_setting_permissions_fetches_role_once(client: AsyncClient, session: AsyncSession) -> None:
    # Setting a role's permissions must not re-fetch the role: set_role_permissions already loads and
    # returns it, so the handler builds the response from that instance (a single role-by-id SELECT).
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()

    statements: list[str] = []
    listener = functools.partial(_record_statement, statements)
    sync_engine = get_engine().sync_engine
    event.listen(sync_engine, "before_cursor_execute", listener)
    try:
        response = await client.put(
            f"/api/v1/permissions/roles/{created['id']}/permissions", json={"permissions": ["assignment.grade"]}
        )
    finally:
        event.remove(sync_engine, "before_cursor_execute", listener)

    assert response.status_code == 200
    role_by_id_selects = [s for s in statements if "from role where" in " ".join(s.lower().split())]
    assert len(role_by_id_selects) == 1, role_by_id_selects


# --- Per-role scoping (issue #490) -------------------------------------------------------------
# The endpoints addressing one role by {role_id} authorize at the object-bearing `role` scope, so a
# grant can be delegated to a single role. A global grant still satisfies them via the cascade.


async def _create_target_role(session: AsyncSession) -> Role:
    """A plain role with an id, used as the object a per-role grant is scoped to."""
    role = Role(name=_uniq("target"))
    session.add(role)
    await session.flush()
    assert role.id is not None
    return role


async def test_role_scoped_manager_can_manage_only_that_role(client: AsyncClient, session: AsyncSession) -> None:
    target = await _create_target_role(session)
    other = await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.update"], "role", str(target.id)))
    # Commit the setup so it survives each request's session close (a read request rolls back the
    # shared in-memory transaction, which would otherwise wipe uncommitted setup rows).
    await session.commit()
    # Can update the role it is scoped to.
    ok = await client.patch(f"/api/v1/permissions/roles/{target.id}", json={"description": "d"})
    assert ok.status_code == 200
    # Cannot touch a different role.
    denied = await client.patch(f"/api/v1/permissions/roles/{other.id}", json={"description": "d"})
    assert denied.status_code == 403


async def test_role_scoped_manager_can_edit_that_roles_permissions(client: AsyncClient, session: AsyncSession) -> None:
    target = await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.update"], "role", str(target.id)))
    await session.commit()
    path = f"/api/v1/permissions/roles/{target.id}/permissions"
    added = await client.put(path, json={"permissions": ["assignment.grade"]})
    assert added.status_code == 200
    assert added.json()["permissions"] == ["assignment.grade"]
    removed = await client.put(path, json={"permissions": []})
    assert removed.status_code == 200
    assert removed.json()["permissions"] == []


async def test_role_scoped_reader_can_get_only_that_role(client: AsyncClient, session: AsyncSession) -> None:
    target = await _create_target_role(session)
    other = await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.read"], "role", str(target.id)))
    await session.commit()
    assert (await client.get(f"/api/v1/permissions/roles/{target.id}")).status_code == 200
    assert (await client.get(f"/api/v1/permissions/roles/{other.id}")).status_code == 403


async def test_role_scoped_deleter_can_delete_that_role(client: AsyncClient, session: AsyncSession) -> None:
    target = await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.delete"], "role", str(target.id)))
    await session.commit()
    assert (await client.delete(f"/api/v1/permissions/roles/{target.id}")).status_code == 204


async def test_role_scoped_reader_lists_only_that_role(client: AsyncClient, session: AsyncSession) -> None:
    target = await _create_target_role(session)
    await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.read"], "role", str(target.id)))
    await session.commit()
    response = await client.get("/api/v1/permissions/roles")
    assert response.status_code == 200
    assert [role["id"] for role in response.json()] == [target.id]


async def test_reader_at_two_roles_lists_both(client: AsyncClient, session: AsyncSession) -> None:
    first = await _create_target_role(session)
    second = await _create_target_role(session)
    await _create_target_role(session)
    user = await make_user_with_permissions(session, ["role.read"], "role", str(first.id))
    await grant_permissions(session, user, ["role.read"], "role", str(second.id))
    _override_current_user(client, user)
    await session.commit()
    response = await client.get("/api/v1/permissions/roles")
    assert response.status_code == 200
    assert [role["id"] for role in response.json()] == [first.id, second.id]


async def test_role_reader_at_no_role_is_refused_listing(client: AsyncClient, session: AsyncSession) -> None:
    await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ["role.update"]))
    await session.commit()
    assert (await client.get("/api/v1/permissions/roles")).status_code == 403


async def test_role_scoped_grant_does_not_authorize_create_or_vocabulary_endpoints(
    client: AsyncClient, session: AsyncSession
) -> None:
    # Creating a role and listing the permission vocabulary stay gated at the global scope (a
    # role-scoped grant does not cascade UP to global).
    target = await _create_target_role(session)
    _override_current_user(
        client,
        await make_user_with_permissions(session, ["role.create", "permission.read"], "role", str(target.id)),
    )
    await session.commit()
    assert (await client.post("/api/v1/permissions/roles", json={"name": _uniq("x")})).status_code == 403
    assert (await client.get("/api/v1/permissions")).status_code == 403


async def test_global_admin_still_manages_every_role(client: AsyncClient, session: AsyncSession) -> None:
    # Existing global admins keep full authority over per-role endpoints via the global->role cascade.
    target = await _create_target_role(session)
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    await session.commit()
    assert (await client.get(f"/api/v1/permissions/roles/{target.id}")).status_code == 200
    assert (await client.patch(f"/api/v1/permissions/roles/{target.id}", json={"description": "d"})).status_code == 200
    assert (await client.delete(f"/api/v1/permissions/roles/{target.id}")).status_code == 204


async def test_unauthorized_user_gets_403_before_404_on_missing_role(
    client: AsyncClient, session: AsyncSession
) -> None:
    # The permission gate runs before the route's role lookup: an unauthorized user hitting a
    # nonexistent role id is denied (403), not told it is missing (404).
    _override_current_user(client, await make_user_with_permissions(session, []))
    await session.commit()
    assert (await client.get("/api/v1/permissions/roles/99999")).status_code == 403


class TestPermissionExceptionRegistration:
    def test_domain_exceptions_are_registered(self) -> None:
        """The API package registers its role-management domain exceptions on the central registry."""
        from sparkth.core.exceptions.handlers import EXCEPTION_HANDLERS
        from sparkth.lib.permissions.exceptions import (
            PermissionNotFound,
            RoleAlreadyExists,
            RoleIsBuiltin,
            RoleNotFound,
        )

        registered = dict(EXCEPTION_HANDLERS.iter_values())
        assert RoleNotFound in registered
        assert RoleAlreadyExists in registered
        assert RoleIsBuiltin in registered
        assert PermissionNotFound in registered


_BUILTIN_ROLE_REQUESTS: dict[str, tuple[str, str, dict[str, object] | None]] = {
    "rename": ("PATCH", "", {"name": "renamed"}),
    "describe": ("PATCH", "", {"description": "Changed"}),
    "set_permissions": ("PUT", "/permissions", {"permissions": ["role.read"]}),
    "delete": ("DELETE", "", None),
}


@pytest.mark.parametrize(("method", "path", "body"), _BUILTIN_ROLE_REQUESTS.values(), ids=_BUILTIN_ROLE_REQUESTS.keys())
async def test_changing_a_builtin_role_returns_409(
    client: AsyncClient, session: AsyncSession, method: str, path: str, body: dict[str, object] | None
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    role = Role(name="admin", description="Ships with Sparkth", is_builtin=True)
    session.add(role)
    await session.flush()
    assert role.id is not None
    session.add(RolePermission(role_id=role.id, permission="assignment.grade"))
    await session.commit()
    url = f"/api/v1/permissions/roles/{role.id}"
    response = await client.request(method, url + path, json=body)
    assert response.status_code == 409
    assert response.json()["detail"] == "The admin role comes with Sparkth and can't be changed or deleted."
    after = (await client.get(url)).json()
    assert (after["name"], after["description"], after["permissions"]) == (
        "admin",
        "Ships with Sparkth",
        ["assignment.grade"],
    )


async def test_role_response_says_whether_every_account_gets_the_role(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    existing = set((await session.exec(select(Role.name))).all())
    for name in {SPARKTH_USER_ROLE, PLUGIN_USER_ROLE, "admin"} - existing:
        session.add(Role(name=name, is_builtin=True))
    await session.commit()
    custom = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()

    listed = {role["name"]: role["is_default"] for role in (await client.get("/api/v1/permissions/roles")).json()}

    assert custom["is_default"] is False
    assert listed[SPARKTH_USER_ROLE] is True
    assert listed[PLUGIN_USER_ROLE] is True
    assert listed["admin"] is False
    assert listed["grader"] is False


async def test_role_response_counts_the_people_and_groups_holding_it(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    grader = await make_role(session, "grader", [])
    await add_role_assignment(session, await make_user(session, "alice"), grader, GLOBAL.name, None)
    await assign_through_group(session, await make_user(session, "bob"), grader, GLOBAL.name, None)
    await session.commit()

    listed = {role["id"]: role for role in (await client.get("/api/v1/permissions/roles")).json()}
    fetched = (await client.get(f"/api/v1/permissions/roles/{grader.id}")).json()

    assert (listed[grader.id]["user_count"], listed[grader.id]["group_count"]) == (1, 1)
    assert (fetched["user_count"], fetched["group_count"]) == (1, 1)


async def test_a_role_response_tags_the_risks_of_its_permissions(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    risky = await make_role(session, "risky", ["role.read", "role.delete", "role.update", "audit.read"])
    harmless = await make_role(session, "harmless", ["permission.read"])
    await session.commit()

    listed = {role["id"]: role["risks"] for role in (await client.get("/api/v1/permissions/roles")).json()}
    fetched = (await client.get(f"/api/v1/permissions/roles/{risky.id}")).json()

    assert listed[risky.id] == ["delegates_access", "private_data", "deletes"]
    assert listed[harmless.id] == []
    assert fetched["risks"] == ["delegates_access", "private_data", "deletes"]


async def test_granting_a_permission_updates_the_roles_risks(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()
    assert created["risks"] == []

    response = await client.put(
        f"/api/v1/permissions/roles/{created['id']}/permissions", json={"permissions": ["assignment.grade"]}
    )

    assert response.json()["risks"] == ["deletes"]


async def test_a_new_role_is_held_by_nobody(client: AsyncClient, session: AsyncSession) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))

    created = (await client.post("/api/v1/permissions/roles", json={"name": "grader"})).json()

    assert (created["user_count"], created["group_count"]) == (0, 0)


async def _count_list_roles_statements(client: AsyncClient) -> int:
    """Return how many SQL statements one ``GET /api/v1/permissions/roles`` runs."""
    statements: list[str] = []
    listener = functools.partial(_record_statement, statements)
    sync_engine = get_engine().sync_engine
    event.listen(sync_engine, "before_cursor_execute", listener)
    try:
        response = await client.get("/api/v1/permissions/roles")
    finally:
        event.remove(sync_engine, "before_cursor_execute", listener)
    assert response.status_code == 200
    return len(statements)


async def test_list_roles_runs_as_many_queries_for_many_held_roles_as_for_one(
    client: AsyncClient, session: AsyncSession
) -> None:
    _override_current_user(client, await make_user_with_permissions(session, ROLE_PERMISSIONS))
    assignee = await make_user(session, "alice")

    async def add_held_role() -> None:
        role = await _add_role_with_permission(session, "assignment.grade")
        await add_role_assignment(session, assignee, role, GLOBAL.name, None)
        await assign_through_group(session, assignee, role, GLOBAL.name, None)
        await session.commit()

    await add_held_role()
    with_one = await _count_list_roles_statements(client)
    for _ in range(4):
        await add_held_role()

    assert await _count_list_roles_statements(client) == with_one
