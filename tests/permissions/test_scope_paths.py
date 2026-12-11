"""Tests for getting the scope path of an object from its scope and its id."""

from unittest.mock import patch

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.models import Group
from sparkth.lib.permissions import ScopeObjectPath, get_scope_paths
from sparkth.lib.permissions.scopes import GROUP, PermissionScope
from tests.permissions.nested_scopes import COURSE, NestedCourse


async def test_a_stored_record_gives_its_own_path(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()

    assert await get_scope_paths(COURSE, ["42"], session) == [ScopeObjectPath("42", "nested_org:5/nested_course:42")]


async def test_an_id_without_a_record_gets_the_one_segment_path(session: AsyncSession) -> None:
    assert await get_scope_paths(COURSE, ["99", "abc"], session) == [
        ScopeObjectPath("99", "nested_course:99"),
        ScopeObjectPath("abc", "nested_course:abc"),
    ]


async def test_a_scope_without_a_model_gets_one_segment_paths_and_runs_no_query(session: AsyncSession) -> None:
    lesson = PermissionScope("nested_lesson", parent=COURSE)
    with patch.object(session, "exec", wraps=session.exec) as spy:
        assert await get_scope_paths(lesson, ["3"], session) == [ScopeObjectPath("3", "nested_lesson:3")]
    assert spy.call_count == 0


async def test_a_scope_with_no_ancestor_object_gets_one_segment_paths_and_runs_no_query(
    session: AsyncSession,
) -> None:
    session.add(Group(id=7, name="staff"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        paths = await get_scope_paths(GROUP, ["7", "07"], session)
    assert paths == [ScopeObjectPath("7", "group:7"), ScopeObjectPath("07", "group:07")]
    assert spy.call_count == 0


async def test_many_ids_of_one_scope_are_loaded_in_one_query(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    session.add(NestedCourse(id=43, parent_scope_path="nested_org:6"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        paths = await get_scope_paths(COURSE, ["42", "43", "99"], session)
    assert paths == [
        ScopeObjectPath("42", "nested_org:5/nested_course:42"),
        ScopeObjectPath("43", "nested_org:6/nested_course:43"),
        ScopeObjectPath("99", "nested_course:99"),
    ]
    assert spy.call_count == 1


async def test_no_ids_gives_no_paths_and_runs_no_query(session: AsyncSession) -> None:
    with patch.object(session, "exec", wraps=session.exec) as spy:
        assert await get_scope_paths(COURSE, [], session) == []
    assert spy.call_count == 0


async def test_an_id_holding_a_slash_is_rejected(session: AsyncSession) -> None:
    with pytest.raises(InvalidScopeObjectId):
        await get_scope_paths(COURSE, ["5/nested_course:9"], session)


async def test_the_result_holds_only_the_requested_ids(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()

    assert await get_scope_paths(COURSE, ["042"], session) == [ScopeObjectPath("042", "nested_org:5/nested_course:42")]


async def test_two_spellings_of_one_id_get_the_record_path_from_one_query(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        paths = await get_scope_paths(COURSE, ["42", "042"], session)
    assert paths == [
        ScopeObjectPath("42", "nested_org:5/nested_course:42"),
        ScopeObjectPath("042", "nested_org:5/nested_course:42"),
    ]
    assert spy.call_count == 1


async def test_an_id_given_twice_gets_one_path(session: AsyncSession) -> None:
    assert await get_scope_paths(COURSE, ["99", "99"], session) == [ScopeObjectPath("99", "nested_course:99")]
