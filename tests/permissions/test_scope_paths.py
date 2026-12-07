"""A permission check runs at the stored path of an object, so the grants at its ancestors count."""

from unittest.mock import patch

import pytest
from sqlmodel import Field
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.scopes import PermissionScope
from sparkth.lib.permissions import get_scope_paths
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, ScopeObjectMixin
from tests.permissions.nested_scopes import COURSE, NestedCourse

PREFIXED = PermissionScope("prefixed_course", parent=GLOBAL)


class PrefixedCourse(ScopeObjectMixin, table=True):
    """A model whose scope id is spelled differently from the stored id."""

    __tablename__ = "test_prefixed_course"
    scope = PREFIXED

    id: int | None = Field(default=None, primary_key=True)

    @property
    def scope_id(self) -> str:
        return f"c{self.id}"


async def test_a_stored_record_gives_its_own_path(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()

    assert await get_scope_paths(COURSE, ["42"], session) == {"42": "nested_org:5/nested_course:42"}


async def test_an_id_without_a_record_gets_the_one_segment_path(session: AsyncSession) -> None:
    assert await get_scope_paths(COURSE, ["99", "abc"], session) == {
        "99": "nested_course:99",
        "abc": "nested_course:abc",
    }


async def test_a_scope_without_a_model_gets_one_segment_paths_and_runs_no_query(session: AsyncSession) -> None:
    with patch.object(session, "exec", wraps=session.exec) as spy:
        assert await get_scope_paths(GROUP, ["7"], session) == {"7": "group:7"}
    assert spy.call_count == 0


async def test_many_ids_of_one_scope_are_loaded_in_one_query(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    session.add(NestedCourse(id=43, parent_scope_path="nested_org:6"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        paths = await get_scope_paths(COURSE, ["42", "43", "99"], session)
    assert paths == {
        "42": "nested_org:5/nested_course:42",
        "43": "nested_org:6/nested_course:43",
        "99": "nested_course:99",
    }
    assert spy.call_count == 1


async def test_no_ids_gives_no_paths_and_runs_no_query(session: AsyncSession) -> None:
    with patch.object(session, "exec", wraps=session.exec) as spy:
        assert await get_scope_paths(COURSE, [], session) == {}
    assert spy.call_count == 0


async def test_an_id_holding_a_slash_is_rejected(session: AsyncSession) -> None:
    with pytest.raises(InvalidScopeObjectId):
        await get_scope_paths(COURSE, ["5/nested_course:9"], session)


async def test_the_result_holds_only_the_requested_ids(session: AsyncSession) -> None:
    course = PrefixedCourse(id=7)
    session.add(course)
    await session.flush()

    assert await get_scope_paths(PREFIXED, ["7"], session) == {"7": course.scope_path}
