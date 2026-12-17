"""Tests for getting the objects of a scope, and the path of each, from the scope and their ids."""

from unittest.mock import patch

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.core.permissions.models import Group
from sparkth.lib.permissions import get_permission_scope_objects
from sparkth.lib.permissions.scopes import GLOBAL, GROUP, PermissionScope, PermissionScopeObject
from tests.permissions.nested_scopes import COURSE, NestedCourse


def get_id_paths(scope_objects: list[PermissionScopeObject]) -> list[tuple[str, str]]:
    """Get the id and the scope path of each object, in order."""
    return [(found.scope_object_id, found.path) for found in scope_objects]


def test_path_of_an_object_with_no_parent_path_is_one_segment() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    assert PermissionScopeObject(org, "5").path == "org:5"


def test_path_of_an_object_follows_its_parent_path() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    assert PermissionScopeObject(quiz, "777", parent_path="org:5/course:123").path == "org:5/course:123/quiz:777"


def test_an_id_containing_a_slash_is_rejected_when_the_object_is_created() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    with pytest.raises(InvalidScopeObjectId):
        PermissionScopeObject(org, "5/course:9")


async def test_a_stored_object_is_found_and_gives_its_own_path(session: AsyncSession) -> None:
    course = NestedCourse(id=42, parent_scope_path="nested_org:5")
    session.add(course)
    await session.flush()

    [found] = await get_permission_scope_objects(COURSE, ["42"], session)

    assert found.scope_object == course
    assert found.path == "nested_org:5/nested_course:42"


async def test_an_id_with_nothing_stored_has_no_stored_object_and_gets_the_one_segment_path(
    session: AsyncSession,
) -> None:
    scope_objects = await get_permission_scope_objects(COURSE, ["99", "abc"], session)

    assert [found.scope_object for found in scope_objects] == [None, None]
    assert get_id_paths(scope_objects) == [("99", "nested_course:99"), ("abc", "nested_course:abc")]


async def test_a_scope_without_a_model_gets_one_segment_paths_and_runs_no_query(session: AsyncSession) -> None:
    lesson = PermissionScope("nested_lesson", parent=COURSE)
    with patch.object(session, "exec", wraps=session.exec) as spy:
        scope_objects = await get_permission_scope_objects(lesson, ["3"], session)
    assert get_id_paths(scope_objects) == [("3", "nested_lesson:3")]
    assert spy.call_count == 0


async def test_a_scope_with_no_ancestor_object_gets_one_segment_paths_and_runs_no_query(
    session: AsyncSession,
) -> None:
    session.add(Group(id=7, name="staff"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        scope_objects = await get_permission_scope_objects(GROUP, ["7", "07"], session)
    assert [found.scope_object for found in scope_objects] == [None, None]
    assert get_id_paths(scope_objects) == [("7", "group:7"), ("07", "group:07")]
    assert spy.call_count == 0


async def test_many_ids_of_one_scope_are_loaded_in_one_query(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    session.add(NestedCourse(id=43, parent_scope_path="nested_org:6"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        scope_objects = await get_permission_scope_objects(COURSE, ["42", "43", "99"], session)
    assert get_id_paths(scope_objects) == [
        ("42", "nested_org:5/nested_course:42"),
        ("43", "nested_org:6/nested_course:43"),
        ("99", "nested_course:99"),
    ]
    assert spy.call_count == 1


async def test_no_ids_gives_no_objects_and_runs_no_query(session: AsyncSession) -> None:
    with patch.object(session, "exec", wraps=session.exec) as spy:
        assert await get_permission_scope_objects(COURSE, [], session) == []
    assert spy.call_count == 0


async def test_an_id_holding_a_slash_is_rejected_by_the_lookup(session: AsyncSession) -> None:
    with pytest.raises(InvalidScopeObjectId):
        await get_permission_scope_objects(COURSE, ["5/nested_course:9"], session)


async def test_the_result_holds_only_the_requested_ids(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()

    scope_objects = await get_permission_scope_objects(COURSE, ["042"], session)

    assert get_id_paths(scope_objects) == [("042", "nested_org:5/nested_course:42")]


async def test_two_spellings_of_one_id_get_the_stored_object_from_one_query(session: AsyncSession) -> None:
    session.add(NestedCourse(id=42, parent_scope_path="nested_org:5"))
    await session.flush()
    with patch.object(session, "exec", wraps=session.exec) as spy:
        scope_objects = await get_permission_scope_objects(COURSE, ["42", "042"], session)
    assert get_id_paths(scope_objects) == [
        ("42", "nested_org:5/nested_course:42"),
        ("042", "nested_org:5/nested_course:42"),
    ]
    assert spy.call_count == 1


async def test_an_id_given_twice_gets_one_object(session: AsyncSession) -> None:
    scope_objects = await get_permission_scope_objects(COURSE, ["99", "99"], session)

    assert get_id_paths(scope_objects) == [("99", "nested_course:99")]
