"""Tests for listing and reading users over the REST API.
Authored with LLM (Claude) assistance."""

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.permissions.scopes import USER
from sparkth.lib.testing import (
    assign_through_group,
    grant_permission_at_scope,
    login_as,
    make_role,
    make_user,
    make_user_with_permissions,
)


async def test_list_users_returns_summaries(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users")
    assert response.status_code == 200
    assert response.json() == [
        {"id": caller.id, "name": caller.name, "username": caller.username, "email": caller.email}
    ]


async def test_list_users_filters_by_identifier(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    wanted = await make_user(session, "zebra_unique")
    await make_user(session, "other_person")
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users", params={"identifier": "bra_uni"})
    assert [row["id"] for row in response.json()] == [wanted.id]


async def test_list_users_with_an_empty_identifier_lists_everyone(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    other = await make_user(session, "other_person")
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users?identifier=")
    assert response.status_code == 200
    assert [row["username"] for row in response.json()] == sorted([caller.username, other.username])


async def test_list_users_pages(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    for username in ("page_a", "page_b", "page_c"):
        await make_user(session, username)
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users", params={"identifier": "page_", "limit": 1, "offset": 1})
    assert [row["username"] for row in response.json()] == ["page_b"]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}, {"identifier": "x" * 51}])
async def test_list_users_rejects_out_of_range_params(
    params: dict[str, int | str], client: AsyncClient, session: AsyncSession
) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users", params=params)
    assert response.status_code == 422


async def test_get_user_returns_summary(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    target = await make_user(session, "lookup_target")
    await session.commit()
    login_as(client, caller)
    response = await client.get(f"/api/v1/users/{target.id}")
    assert response.status_code == 200
    assert response.json() == {
        "id": target.id,
        "name": target.name,
        "username": "lookup_target",
        "email": "lookup_target@example.com",
    }


async def test_get_unknown_user_returns_404(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, ["user.read"])
    await session.commit()
    login_as(client, caller)
    response = await client.get("/api/v1/users/999999")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found: 999999"


async def test_users_routes_refuse_a_caller_without_user_read(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user_with_permissions(session, [])
    await session.commit()
    login_as(client, caller)
    assert (await client.get("/api/v1/users")).status_code == 403
    assert (await client.get(f"/api/v1/users/{caller.id}")).status_code == 403


async def test_user_read_at_one_user_lists_only_that_user(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user(session, "scoped_reader")
    readable = await make_user(session, "readable_user")
    await make_user(session, "hidden_user")
    assert caller.id is not None
    await grant_permission_at_scope(session, caller.id, "user.read", USER, str(readable.id))
    login_as(client, caller)
    response = await client.get("/api/v1/users")
    assert response.status_code == 200
    assert [row["username"] for row in response.json()] == ["readable_user"]


async def test_user_read_at_one_user_reads_that_user(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user(session, "scoped_reader")
    readable = await make_user(session, "readable_user")
    assert caller.id is not None
    await grant_permission_at_scope(session, caller.id, "user.read", USER, str(readable.id))
    login_as(client, caller)
    response = await client.get(f"/api/v1/users/{readable.id}")
    assert response.status_code == 200
    assert response.json()["username"] == "readable_user"


async def test_user_read_at_one_user_refuses_another_user(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user(session, "scoped_reader")
    readable = await make_user(session, "readable_user")
    hidden = await make_user(session, "hidden_user")
    assert caller.id is not None
    await grant_permission_at_scope(session, caller.id, "user.read", USER, str(readable.id))
    login_as(client, caller)
    assert (await client.get(f"/api/v1/users/{hidden.id}")).status_code == 403


async def test_user_read_at_one_user_refuses_an_unknown_user(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user(session, "scoped_reader")
    readable = await make_user(session, "readable_user")
    assert caller.id is not None
    await grant_permission_at_scope(session, caller.id, "user.read", USER, str(readable.id))
    login_as(client, caller)
    assert (await client.get("/api/v1/users/999999")).status_code == 403


async def test_user_read_through_a_group_reads_only_that_user(client: AsyncClient, session: AsyncSession) -> None:
    caller = await make_user(session, "group_reader")
    readable = await make_user(session, "readable_user")
    hidden = await make_user(session, "hidden_user")
    role = await make_role(session, "user-reader", ["user.read"])
    await assign_through_group(session, caller, role, USER.name, str(readable.id))
    await session.commit()
    login_as(client, caller)
    listed = await client.get("/api/v1/users")
    assert [row["username"] for row in listed.json()] == ["readable_user"]
    assert (await client.get(f"/api/v1/users/{readable.id}")).status_code == 200
    assert (await client.get(f"/api/v1/users/{hidden.id}")).status_code == 403
