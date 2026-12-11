"""Tests for the gate of a route that names no object, which tells the route where the caller holds the permission.

Authored with LLM (Claude) assistance.
"""

from collections.abc import Callable
from typing import cast

import pytest
from fastapi import Depends
from httpx import AsyncClient
from pytest import raises
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import GROUP_READ, RoleAssignmentScope, get_scope_object_ids
from sparkth.lib.permissions.scopes import GLOBAL, GROUP
from sparkth.lib.testing import AuditEventsFetcher, add_role_assignment, make_role, make_user
from tests.permissions.nested_scopes import QUIZ, NestedQuiz

QUIZ_PATHS = {
    1: "nested_org:5/nested_course:9",
    2: "nested_org:50/nested_course:10",
    3: "nested_org:5/nested_course:11",
    4: "nested_course:9",
    5: None,
}


async def _user_with_grants(session: AsyncSession, username: str, grants: list[tuple[str, str | None]]) -> User:
    """A committed user holding ``group.read`` at each ``(scope, scope_object_id)`` in ``grants``."""
    user = await make_user(session, username)
    for scope, scope_object_id in grants:
        role = await make_role(session, f"{username}-{scope}-{scope_object_id}", ["group.read"])
        await add_role_assignment(session, user, role, scope, scope_object_id)
    await session.commit()
    await session.refresh(user)
    return user


async def ids_route(
    role_assignments: set[RoleAssignmentScope] | None = Depends(GROUP_READ.require_for_any_object(GROUP)),
) -> dict[str, list[str] | None]:
    """Echo the ids of the groups the dependency says the caller holds the permission at."""
    object_ids = get_scope_object_ids(role_assignments)
    return {"ids": None if object_ids is None else sorted(object_ids)}


async def list_quiz_ids(
    role_assignments: set[RoleAssignmentScope] | None = Depends(GROUP_READ.require_for_any_object(QUIZ)),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, list[int]]:
    """List the ids of the quizzes the caller may see."""
    statement = select(NestedQuiz.id)
    if role_assignments is not None:
        statement = statement.where(NestedQuiz.get_accessible_scope_object_filter(role_assignments))
    return {"ids": sorted(cast(int, quiz_id) for quiz_id in (await session.exec(statement)).all())}


@pytest.fixture
async def quizzes(session: AsyncSession) -> None:
    for quiz_id, path in QUIZ_PATHS.items():
        session.add(NestedQuiz(id=quiz_id, parent_scope_path=path))
    await session.commit()


async def test_holder_at_two_objects_gets_exactly_those_ids(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _user_with_grants(session, "alice", [("group", "7"), ("group", "13")])
    async with gated_client(user=user, endpoint=ids_route) as client:
        response = await client.get("/probe")
    assert response.status_code == 200
    assert response.json() == {"ids": ["13", "7"]}


async def test_global_holder_gets_no_restriction(
    session: AsyncSession, gated_client: Callable[..., AsyncClient]
) -> None:
    user = await _user_with_grants(session, "bob", [(GLOBAL.name, None)])
    async with gated_client(user=user, endpoint=ids_route) as client:
        response = await client.get("/probe")
    assert response.status_code == 200
    assert response.json() == {"ids": None}


async def test_holder_nowhere_is_refused_and_the_refusal_is_audited(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    user = await _user_with_grants(session, "carol", [])
    async with gated_client(user=user, endpoint=ids_route) as client:
        response = await client.get("/probe")
    assert response.status_code == 403
    (event,) = await audit_events()
    assert event.action == "denied"
    assert event.target_id == "group.read"
    assert event.error_detail == "scope=group"


async def test_unauthenticated_request_is_refused_before_any_check(
    gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    async with gated_client(endpoint=ids_route) as client:
        response = await client.get("/probe")
    assert response.status_code == 401
    assert await audit_events() == []


def test_an_objectless_scope_is_a_wiring_error() -> None:
    with raises(ValueError):
        GROUP_READ.require_for_any_object(GLOBAL)


@pytest.mark.usefixtures("quizzes")
@pytest.mark.parametrize(
    ("grant", "expected"),
    [
        pytest.param(("nested_org", "5"), [1, 3], id="ancestor-gets-its-descendants"),
        pytest.param((GLOBAL.name, None), [1, 2, 3, 4, 5], id="global-gets-every-record"),
        pytest.param(("nested_org", "77"), [], id="ancestor-without-descendants-gets-an-empty-list"),
        pytest.param(("nested_quiz", "2"), [2], id="holder-at-one-quiz-gets-that-quiz"),
    ],
)
async def test_a_nested_scope_route_lists_the_records_the_role_assignment_covers(
    session: AsyncSession,
    gated_client: Callable[..., AsyncClient],
    grant: tuple[str, str | None],
    expected: list[int],
) -> None:
    user = await _user_with_grants(session, "alice", [grant])
    async with gated_client(user=user, endpoint=list_quiz_ids) as client:
        response = await client.get("/probe")
    assert response.status_code == 200
    assert response.json() == {"ids": expected}


@pytest.mark.usefixtures("quizzes")
async def test_holder_nowhere_on_a_nested_scope_is_refused_and_the_refusal_is_audited(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    user = await _user_with_grants(session, "carol", [])
    async with gated_client(user=user, endpoint=list_quiz_ids) as client:
        response = await client.get("/probe")
    assert response.status_code == 403
    (event,) = await audit_events()
    assert event.error_detail == "scope=nested_quiz"


def test_the_object_ids_of_role_assignment_scopes_are_their_ids() -> None:
    role_assignments = {RoleAssignmentScope("group", "7"), RoleAssignmentScope("group", "13")}
    assert get_scope_object_ids(role_assignments) == {"7", "13"}


def test_the_object_ids_of_a_permission_held_everywhere_are_none() -> None:
    assert get_scope_object_ids(None) is None
