import gc
from collections.abc import Iterator
from typing import cast

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import UserPluginPreference
from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.testing import create_plugin, make_user, restrict_plugin_use
from sparkth.plugins.storyboard.enums import ProblemKind
from sparkth.plugins.storyboard.lib.exceptions import (
    CourseWriterNameMismatch,
    DuplicateCourseWriter,
    DuplicateStoryboardReader,
)
from sparkth.plugins.storyboard.lib.hooks import (
    CourseWriter,
    get_usable_readers,
    get_usable_writers,
    register_course_writer,
    register_storyboard_reader,
)
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseIdentity
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse
from sparkth.plugins.storyboard.tests.helpers import create_stub_reader

pytestmark = pytest.mark.usefixtures("default_user_roles")

READER_NAME = "stub-reader"
WRITER_NAME = "stub-writer"


async def create_stub_course(identity: CourseIdentity, title: str) -> CreatedCourse:
    return CreatedCourse("course-v1:X+Y+Z", "https://studio.example.com", True)


async def apply_stub_changes(
    course_key: str, changes: list[CourseChange], files: list[CourseFile]
) -> list[AppliedChange]:
    return []


def _create_writer(name: str = WRITER_NAME) -> CourseWriter:
    return CourseWriter(name, frozenset({ProblemKind.SINGLE_SELECT}), create_stub_course, apply_stub_changes)


@pytest.fixture(autouse=True)
def collect_plugins() -> Iterator[None]:
    """Let the weakly-keyed hooks drop the plugins a test built."""
    yield
    gc.collect()


async def test_a_registered_reader_is_offered() -> None:
    plugin = SparkthPlugin("stub-reader-owner")
    reader = create_stub_reader(READER_NAME)
    register_storyboard_reader(plugin, reader)

    assert reader in await get_usable_readers()


async def test_registering_an_equal_reader_again_keeps_one() -> None:
    first = SparkthPlugin("stub-reader-owner")
    second = SparkthPlugin("stub-reader-owner")
    register_storyboard_reader(first, create_stub_reader(READER_NAME))
    register_storyboard_reader(second, create_stub_reader(READER_NAME))

    assert (await get_usable_readers()).count(create_stub_reader(READER_NAME)) == 1


def test_a_second_plugin_cannot_take_a_readers_name() -> None:
    owner = SparkthPlugin("stub-reader-owner")
    other = SparkthPlugin("stub-other-owner")
    register_storyboard_reader(owner, create_stub_reader(READER_NAME))

    with pytest.raises(DuplicateStoryboardReader, match=READER_NAME):
        register_storyboard_reader(other, create_stub_reader(READER_NAME))


def test_a_different_reader_cannot_take_a_readers_name() -> None:
    owner = SparkthPlugin("stub-reader-owner")
    register_storyboard_reader(owner, create_stub_reader(READER_NAME))
    different = create_stub_reader(READER_NAME, "Another label")

    with pytest.raises(DuplicateStoryboardReader, match=READER_NAME):
        register_storyboard_reader(SparkthPlugin("stub-reader-owner"), different)


async def test_a_registered_writer_is_offered() -> None:
    plugin = SparkthPlugin(WRITER_NAME)
    writer = _create_writer()
    register_course_writer(plugin, writer)

    assert writer in await get_usable_writers()


def test_a_writer_must_be_named_after_its_plugin() -> None:
    plugin = SparkthPlugin("stub-writer-owner")

    with pytest.raises(CourseWriterNameMismatch, match="stub-writer-owner"):
        register_course_writer(plugin, _create_writer())


def test_a_different_writer_cannot_take_a_writers_name() -> None:
    first = SparkthPlugin(WRITER_NAME)
    register_course_writer(first, _create_writer())
    different = CourseWriter(WRITER_NAME, frozenset(), create_stub_course, apply_stub_changes)

    with pytest.raises(DuplicateCourseWriter, match=WRITER_NAME):
        register_course_writer(SparkthPlugin(WRITER_NAME), different)


async def test_registering_an_equal_writer_again_keeps_one() -> None:
    first = SparkthPlugin(WRITER_NAME)
    second = SparkthPlugin(WRITER_NAME)
    register_course_writer(first, _create_writer())
    register_course_writer(second, _create_writer())

    assert (await get_usable_writers()).count(_create_writer()) == 1


async def test_a_writer_of_a_plugin_the_caller_switched_off_is_not_usable(session: AsyncSession) -> None:
    plugin = SparkthPlugin(WRITER_NAME)
    writer = _create_writer()
    register_course_writer(plugin, writer)
    row = await create_plugin(session, WRITER_NAME)
    user = await make_user(session, "author")
    assert user.id == 1  # the roles fixture grants user 1
    bind_current_user_id(user.id)

    assert writer in await get_usable_writers()  # positive control: usable until the preference is added

    session.add(UserPluginPreference(user_id=user.id, plugin_id=cast(int, row.id), enabled=False))
    await session.commit()

    assert writer not in await get_usable_writers()


@pytest.mark.parametrize(("permitted_plugin", "usable"), [("stub-reader-owner", True), ("another-plugin", False)])
async def test_a_reader_is_usable_only_when_the_caller_may_use_its_plugin(
    session: AsyncSession, permitted_plugin: str, usable: bool
) -> None:
    plugin = SparkthPlugin("stub-reader-owner")
    reader = create_stub_reader(READER_NAME)
    register_storyboard_reader(plugin, reader)
    user = await make_user(session, "author")
    assert user.id == 1  # restrict_plugin_use acts on user 1
    await restrict_plugin_use(session, permitted_plugin)
    bind_current_user_id(user.id)

    assert (reader in await get_usable_readers()) is usable


@pytest.mark.parametrize(("permitted_plugin", "usable"), [(WRITER_NAME, True), ("another-plugin", False)])
async def test_a_writer_is_usable_only_when_the_caller_may_use_its_plugin(
    session: AsyncSession, permitted_plugin: str, usable: bool
) -> None:
    plugin = SparkthPlugin(WRITER_NAME)
    writer = _create_writer()
    register_course_writer(plugin, writer)
    user = await make_user(session, "author")
    assert user.id == 1  # restrict_plugin_use acts on user 1
    await restrict_plugin_use(session, permitted_plugin)
    bind_current_user_id(user.id)

    assert (writer in await get_usable_writers()) is usable
