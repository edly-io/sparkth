"""Tests for the dependency that requires a permission at every one of several objects of a scope.

Authored with LLM (Claude) assistance.
"""

from collections.abc import Callable

import pytest
from fastapi import Query
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.permissions import GROUP_READ
from sparkth.lib.permissions.exceptions import InvalidScopeObjectId
from sparkth.lib.permissions.scopes import GLOBAL, GROUP
from sparkth.lib.testing import (
    AuditEventsFetcher,
    add_role_assignment,
    assign_through_group,
    make_role,
    make_user,
)
from tests.permissions.nested_scopes import QUIZ, NestedQuiz


async def get_requested_ids(ids: list[str] = Query()) -> list[str]:
    """Get the object ids a probe request names in its query string."""
    return ids


GROUPS_GATE = GROUP_READ.require_for_objects(GROUP, get_requested_ids)
"""The gate under test, at the groups a request names."""


async def _make_group_reader(session: AsyncSession, scope: str, scope_object_ids: list[str | None]) -> User:
    """Create a user who holds ``group.read`` at ``scope`` for each of the given object ids."""
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", ["group.read"])
    for scope_object_id in scope_object_ids:
        await add_role_assignment(session, user, role, scope, scope_object_id)
    await session.commit()
    return user


async def test_a_holder_at_every_object_passes(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    user = await _make_group_reader(session, GROUP.name, ["7", "13"])

    async with gated_client(GROUPS_GATE, user) as client:
        response = await client.get("/probe", params={"ids": ["7", "13"]})

    assert response.status_code == 200
    assert await audit_events() == []


async def test_a_global_holder_passes_at_any_object(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _make_group_reader(session, GLOBAL.name, [None])

    async with gated_client(GROUPS_GATE, user) as client:
        response = await client.get("/probe", params={"ids": ["7", "999"]})

    assert response.status_code == 200


async def test_objects_not_held_refuse_and_record_the_first(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    user = await _make_group_reader(session, GROUP.name, ["7"])

    async with gated_client(GROUPS_GATE, user) as client:
        response = await client.get("/probe", params={"ids": ["7", "13", "21"]})

    assert response.status_code == 403
    (event,) = await audit_events()
    assert (event.action, event.target_id, event.error_detail) == ("denied", "group.read", "scope=group:13")


async def test_an_object_not_held_refuses_wherever_it_is_listed(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _make_group_reader(session, GROUP.name, ["7"])

    async with gated_client(GROUPS_GATE, user) as client:
        response = await client.get("/probe", params={"ids": ["13", "7"]})

    assert response.status_code == 403


async def test_a_holder_through_a_group_passes(session: AsyncSession, gated_client: Callable[..., AsyncClient]) -> None:
    user = await make_user(session, "alice")
    role = await make_role(session, "reader", ["group.read"])
    await assign_through_group(session, user, role, GROUP.name, "7")
    await session.commit()

    async with gated_client(GROUPS_GATE, user) as client:
        response = await client.get("/probe", params={"ids": ["7"]})

    assert response.status_code == 200


async def test_a_holder_at_an_ancestor_object_passes(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    session.add(NestedQuiz(id=1, parent_scope_path="nested_org:5/nested_course:9"))
    user = await _make_group_reader(session, "nested_org", ["5"])

    async with gated_client(GROUP_READ.require_for_objects(QUIZ, get_requested_ids), user) as client:
        response = await client.get("/probe", params={"ids": ["1"]})

    assert response.status_code == 200


async def test_an_id_with_a_slash_is_rejected(session: AsyncSession, gated_client: Callable[..., AsyncClient]) -> None:
    user = await _make_group_reader(session, GROUP.name, ["7"])

    async with gated_client(GROUPS_GATE, user) as client:
        with pytest.raises(InvalidScopeObjectId):
            await client.get("/probe", params={"ids": ["7/8"]})


def test_an_objectless_scope_is_rejected_when_the_route_is_defined() -> None:
    with pytest.raises(ValueError):
        GROUP_READ.require_for_objects(GLOBAL, get_requested_ids)
