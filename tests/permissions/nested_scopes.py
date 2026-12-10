"""Test scopes nested under one another, and their table models, for tests of objects that sit under other objects."""

import pytest
from sqlmodel import Field

from sparkth.core.permissions.scopes import PERMISSION_SCOPES, PermissionScope
from sparkth.lib.permissions.scopes import GLOBAL, ScopeObjectMixin

ORG = PermissionScope("nested_org", parent=GLOBAL)
COURSE = PermissionScope("nested_course", parent=ORG)
QUIZ = PermissionScope("nested_quiz", parent=COURSE)


class NestedCourse(ScopeObjectMixin, table=True):
    __tablename__ = "test_nested_course"
    scope = COURSE

    id: int | None = Field(default=None, primary_key=True)


class NestedQuiz(ScopeObjectMixin, table=True):
    __tablename__ = "test_nested_quiz"
    scope = QUIZ

    id: int | None = Field(default=None, primary_key=True)


def register_nested_scopes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Register the nested scopes for one test, so a route can find them by name.

    Args:
        monkeypatch: The test's monkeypatch. It removes the scopes when the test ends.
    """
    for scope in (ORG, COURSE, QUIZ):
        monkeypatch.setitem(PERMISSION_SCOPES._items, scope.name, scope)
