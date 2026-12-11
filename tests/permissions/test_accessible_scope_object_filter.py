"""Tests for the query condition that matches the records a set of role assignments covers.

Authored with LLM (Claude) assistance.
"""

import pytest
from pytest import raises
from sqlmodel import Field, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.permissions import RoleAssignmentScope
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope, ScopeObjectMixin
from tests.permissions.nested_scopes import NestedQuiz


class _Rerouted(ScopeObjectMixin, table=True):
    __tablename__ = "test_nested_rerouted"
    scope = PermissionScope("nested_rerouted", parent=GLOBAL)

    id: int | None = Field(default=None, primary_key=True)

    @property
    def scope_path(self) -> str:
        """A path that does not come from the stored parent path."""
        return f"elsewhere:1/{self.scope.name}:{self.scope_id}"


QUIZ_PATHS = {
    1: "nested_org:5/nested_course:9",
    2: "nested_org:50/nested_course:10",
    3: "nested_org:5/nested_course:11",
    4: "nested_course:9",
    5: None,
}
# Paths the scope tree rejects: a segment of a scope that is no ancestor of a quiz, and a name in another case.
MALFORMED_QUIZ_PATHS = {
    6: "nested_org:6/nested_course:12/nested_unit:1",
    7: "NESTED_ORG:5/nested_course:13",
}


@pytest.fixture
async def quizzes(session: AsyncSession) -> None:
    for quiz_id, path in QUIZ_PATHS.items():
        session.add(NestedQuiz(id=quiz_id, parent_scope_path=path))
    await session.flush()


@pytest.fixture
async def malformed_quizzes(session: AsyncSession) -> None:
    for quiz_id, path in MALFORMED_QUIZ_PATHS.items():
        session.add(NestedQuiz(id=quiz_id, parent_scope_path=path))
    await session.flush()


@pytest.mark.usefixtures("quizzes")
@pytest.mark.parametrize(
    ("role_assignments", "expected"),
    [
        pytest.param({RoleAssignmentScope("nested_org", "5")}, [1, 3], id="ancestor-at-the-root"),
        pytest.param({RoleAssignmentScope("nested_course", "9")}, [1, 4], id="ancestor-as-last-or-only-segment"),
        pytest.param({RoleAssignmentScope("nested_quiz", "2")}, [2], id="the-object-itself"),
        pytest.param(
            {RoleAssignmentScope("nested_org", "5"), RoleAssignmentScope("nested_quiz", "2")}, [1, 2, 3], id="combined"
        ),
        pytest.param({RoleAssignmentScope("nested_org", "5_")}, [], id="underscore-is-literal"),
        pytest.param({RoleAssignmentScope("nested_org", "%")}, [], id="percent-is-literal"),
        pytest.param({RoleAssignmentScope("nested_quiz", "abc")}, [], id="id-that-does-not-fit"),
        pytest.param(set(), [], id="no-role-assignments"),
        pytest.param({RoleAssignmentScope("nested_org", "5/nested_course:9")}, [], id="slash-in-an-id-matches-nothing"),
        pytest.param({RoleAssignmentScope("nested_course", "1")}, [], id="segment-prefix-does-not-match"),
        pytest.param({RoleAssignmentScope("nested_quiz", "02")}, [], id="non-canonical-own-id"),
        pytest.param(
            {RoleAssignmentScope("nested_quiz", "02"), RoleAssignmentScope("nested_quiz", "3")},
            [3],
            id="non-canonical-own-id-beside-a-canonical-one",
        ),
        pytest.param({RoleAssignmentScope("course", "9")}, [], id="name-that-ends-a-stored-name-in-the-last-segment"),
        pytest.param(
            {RoleAssignmentScope("nested_course", "1_")}, [], id="underscore-is-literal-past-the-first-segment"
        ),
    ],
)
async def test_the_filter_matches_the_records_the_role_assignments_cover(
    session: AsyncSession, role_assignments: set[RoleAssignmentScope], expected: list[int]
) -> None:
    rows = await session.exec(
        select(NestedQuiz.id).where(NestedQuiz.get_accessible_scope_object_filter(role_assignments))
    )

    assert sorted(i for i in rows.all() if i is not None) == expected


@pytest.mark.usefixtures("quizzes")
async def test_a_record_without_a_stored_path_matches_only_its_own_id(session: AsyncSession) -> None:
    rows = await session.exec(
        select(NestedQuiz.id).where(
            NestedQuiz.get_accessible_scope_object_filter(
                {RoleAssignmentScope("nested_org", "5"), RoleAssignmentScope("nested_quiz", "5")}
            )
        )
    )

    assert sorted(i for i in rows.all() if i is not None) == [1, 3, 5]


@pytest.mark.usefixtures("quizzes", "malformed_quizzes")
@pytest.mark.parametrize(
    ("role_assignments", "expected"),
    [
        pytest.param({RoleAssignmentScope("nested_course", "12")}, [6], id="segment-in-the-middle"),
        pytest.param({RoleAssignmentScope("course", "12")}, [], id="name-that-ends-a-stored-name-in-a-middle-segment"),
        pytest.param({RoleAssignmentScope("nested_org", "5")}, [1, 3], id="name-in-another-case-does-not-match"),
        pytest.param({RoleAssignmentScope("nested_course", "13")}, [7], id="segment-after-a-name-in-another-case"),
    ],
)
async def test_a_stored_path_the_scope_tree_rejects_is_matched_by_its_text(
    session: AsyncSession, role_assignments: set[RoleAssignmentScope], expected: list[int]
) -> None:
    rows = await session.exec(
        select(NestedQuiz.id).where(NestedQuiz.get_accessible_scope_object_filter(role_assignments))
    )

    assert sorted(i for i in rows.all() if i is not None) == expected


def test_a_model_that_overrides_its_scope_path_has_no_filter() -> None:
    with raises(ValueError):
        _Rerouted.get_accessible_scope_object_filter(set())
