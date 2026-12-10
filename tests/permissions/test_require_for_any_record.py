"""Tests for a list route that gets a query condition matching the records the caller may see.

Authored with LLM (Claude) assistance.
"""

from collections.abc import Callable
from typing import cast

import pytest
from fastapi import Depends
from httpx import AsyncClient
from pytest import raises
from sqlalchemy import ColumnElement
from sqlmodel import Field, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.user import User
from sparkth.lib.db import get_async_session
from sparkth.lib.permissions import GROUP_READ
from sparkth.lib.permissions.scopes import GLOBAL, ObjectlessPermissionScope, PermissionScope, ScopeObjectMixin
from sparkth.lib.testing import AuditEventsFetcher, add_role_assignment, make_role, make_user
from tests.permissions.nested_scopes import NestedQuiz

QUIZ_PATHS = {
    1: "nested_org:5/nested_course:9",
    2: "nested_org:50/nested_course:10",
    3: "nested_org:5/nested_course:11",
    4: "nested_course:9",
    5: None,
}


UNBACKED = PermissionScope("nested_unbacked", parent=GLOBAL)


class _Singleton(ScopeObjectMixin, table=True):
    __tablename__ = "test_nested_singleton"
    scope = ObjectlessPermissionScope("nested_singleton", parent=GLOBAL)

    id: int | None = Field(default=None, primary_key=True)


class _Unbacked(ScopeObjectMixin):
    scope = UNBACKED


class _Rerouted(ScopeObjectMixin, table=True):
    __tablename__ = "test_nested_rerouted"
    scope = PermissionScope("nested_rerouted", parent=GLOBAL)

    id: int | None = Field(default=None, primary_key=True)

    @property
    def scope_path(self) -> str:
        """A path that does not come from the stored parent path."""
        return f"elsewhere:1/{self.scope.name}:{self.scope_id}"


async def list_quiz_ids(
    accessible: ColumnElement[bool] | None = Depends(GROUP_READ.require_for_any_record(NestedQuiz)),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, list[int]]:
    """List the ids of the quizzes the caller may see."""
    statement = select(NestedQuiz.id)
    if accessible is not None:
        statement = statement.where(accessible)
    return {"ids": sorted(cast(int, quiz_id) for quiz_id in (await session.exec(statement)).all())}


@pytest.fixture
async def quizzes(session: AsyncSession) -> None:
    for quiz_id, path in QUIZ_PATHS.items():
        session.add(NestedQuiz(id=quiz_id, parent_scope_path=path))
    await session.commit()


async def _create_user_with_role_assignment(
    session: AsyncSession, username: str, role_assignment: tuple[str, str | None] | None
) -> User:
    """Create a user who holds ``group.read`` at one scope object, or nowhere.

    Args:
        session: The database session to write through.
        username: The name of the new user.
        role_assignment: The scope name and object id to assign ``group.read`` at, or ``None`` to assign
            it nowhere.

    Returns:
        The user, committed to the database.
    """
    user = await make_user(session, username)
    if role_assignment is not None:
        scope, scope_object_id = role_assignment
        role = await make_role(session, f"{username}-role", ["group.read"])
        await add_role_assignment(session, user, role, scope, scope_object_id)
    await session.commit()
    await session.refresh(user)
    return user


@pytest.mark.usefixtures("quizzes")
@pytest.mark.parametrize(
    ("role_assignment", "expected"),
    [
        pytest.param(("nested_org", "5"), [1, 3], id="ancestor-gets-its-descendants"),
        pytest.param((GLOBAL.name, None), [1, 2, 3, 4, 5], id="global-gets-every-record"),
        pytest.param(("nested_org", "77"), [], id="ancestor-without-descendants-gets-an-empty-list"),
        pytest.param(("nested_quiz", "2"), [2], id="holder-at-one-quiz-gets-that-quiz"),
    ],
)
async def test_the_route_lists_the_records_the_role_assignment_covers(
    session: AsyncSession,
    gated_client: Callable[..., AsyncClient],
    role_assignment: tuple[str, str | None],
    expected: list[int],
) -> None:
    user = await _create_user_with_role_assignment(session, "alice", role_assignment)
    async with gated_client(user=user, endpoint=list_quiz_ids) as client:
        response = await client.get("/probe")
    assert response.status_code == 200
    assert response.json() == {"ids": expected}


@pytest.mark.usefixtures("quizzes")
async def test_holder_nowhere_is_refused_and_the_refusal_is_audited(
    session: AsyncSession, gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    user = await _create_user_with_role_assignment(session, "carol", None)
    async with gated_client(user=user, endpoint=list_quiz_ids) as client:
        response = await client.get("/probe")
    assert response.status_code == 403
    (event,) = await audit_events()
    assert event.action == "denied"
    assert event.target_id == "group.read"
    assert event.error_detail == "scope=nested_quiz"


async def test_unauthenticated_request_is_refused_before_any_check(
    gated_client: Callable[..., AsyncClient], audit_events: AuditEventsFetcher
) -> None:
    async with gated_client(endpoint=list_quiz_ids) as client:
        response = await client.get("/probe")
    assert response.status_code == 401
    assert await audit_events() == []


def test_a_model_of_an_objectless_scope_is_a_wiring_error() -> None:
    with raises(ValueError):
        GROUP_READ.require_for_any_record(_Singleton)


def test_a_model_without_a_table_is_a_wiring_error() -> None:
    with raises(ValueError):
        GROUP_READ.require_for_any_record(_Unbacked)


def test_a_model_that_overrides_its_scope_path_is_a_wiring_error() -> None:
    with raises(ValueError):
        GROUP_READ.require_for_any_record(_Rerouted)
