"""Hooks through which a plugin gives the storyboard plugin a source to read and an LMS to build in.

A *storyboard reader* turns a document of one source, such as Google Docs, into a storyboard. A *course
writer* creates and changes courses in one LMS. Each is keyed by plugin, so a reader or writer of a plugin
that is switched off for a user, or that the user may not use, is left out for that user. A plugin
registers them from its ``__init__``::

    register_storyboard_reader(self, StoryboardReader(NAME, LABEL, ...))
    register_course_writer(self, CourseWriter(NAME, PROBLEM_KINDS, ...))

The functions of a reader or a writer read the caller themselves, so none can be steered into acting for
someone else.
"""

# This file was generated with LLM assistance.

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sparkth.lib.db import session_scope
from sparkth.lib.hooks import PluginHook, get_permitted_items
from sparkth.lib.log import get_logger
from sparkth.lib.plugins import SparkthPlugin, get_caller_plugin_access
from sparkth.plugins.storyboard.enums import ProblemKind
from sparkth.plugins.storyboard.lib.exceptions import (
    CourseWriterNameMismatch,
    DuplicateCourseWriter,
    DuplicateStoryboardReader,
)
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseIdentity, ResolvedProblem
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse, Storyboard, StoryboardElement

logger = get_logger(__name__)


@dataclass(frozen=True)
class StoryboardReader:
    """The way one source of storyboard documents is read.

    - Every function but get_external_id_or_none raises StoryboardSourceNotConnected or StoryboardNotReadable.
    - get_title also raises StoryboardFormatNotSupported when the link opens a file the reader cannot read.
    - A frozen dataclass, so copies from repeated plugin constructions compare equal when they hold the same functions.

    Attributes:
        name: The reader's name, such as `google-docs`; unique among readers.
        label: What the author knows the source by, such as "Google Docs", marked for translation.
        get_external_id_or_none: Takes a link; returns the document's id in the source, or None for another source's.
        get_title: Takes an external id; returns the document's title, which proves the caller can open it.
        get_storyboard: Takes an external id and the attached document's id; returns the storyboard.
        get_course_file: Takes an image element; returns the image's bytes.
    """

    name: str
    label: str
    get_external_id_or_none: Callable[[str], str | None]
    get_title: Callable[[str], Awaitable[str]]
    get_storyboard: Callable[[str, int], Awaitable[Storyboard]]
    get_course_file: Callable[[StoryboardElement], Awaitable[CourseFile]]


@dataclass(frozen=True)
class CourseWriter:
    """The way one LMS has courses created and changed.

    - create_course raises CourseNotCreated when the LMS refuses.
    - A frozen dataclass, so copies from repeated plugin constructions compare equal when they hold the same functions.

    Attributes:
        name: The name of the plugin that publishes to the LMS.
        problem_kinds: The kinds of problem the LMS can build.
        get_ungradable_reason_or_none: Takes a problem; returns why the LMS builds only its question, or None.
        create_course: Takes a course identity and a title; returns the created course.
        apply_changes: Takes a course key, the changes and the files they carry; returns how each change stands.
    """

    name: str
    problem_kinds: frozenset[ProblemKind]
    get_ungradable_reason_or_none: Callable[[ResolvedProblem], str | None]
    create_course: Callable[[CourseIdentity, str], Awaitable[CreatedCourse]]
    apply_changes: Callable[[str, list[CourseChange], list[CourseFile]], Awaitable[list[AppliedChange]]]


# The storyboard reader of each plugin, keyed by plugin.
STORYBOARD_READERS: PluginHook[StoryboardReader] = PluginHook()

# The course writer of each plugin, keyed by plugin.
COURSE_WRITERS: PluginHook[CourseWriter] = PluginHook()


def register_storyboard_reader(plugin: SparkthPlugin, reader: StoryboardReader) -> None:
    """Register a plugin's storyboard reader.

    - An equal reader arriving again from another construction of the same plugin is accepted.

    Args:
        plugin: The plugin that owns the reader.
        reader: The reader to register.

    Raises:
        DuplicateStoryboardReader: Another plugin, or a reader that is not equal, already holds the name.
    """
    if any(
        registered.name == reader.name and (registered != reader or owner.name != plugin.name)
        for owner, registered in STORYBOARD_READERS.iter_items()
    ):
        logger.error("Storyboard reader '%s' collides with a reader already registered", reader.name)
        raise DuplicateStoryboardReader(reader.name)
    STORYBOARD_READERS.add_item(plugin, reader)


def register_course_writer(plugin: SparkthPlugin, writer: CourseWriter) -> None:
    """Register a plugin's course writer.

    - An equal writer arriving again from another construction of the same plugin is accepted.

    Args:
        plugin: The plugin that owns the writer.
        writer: The writer to register.

    Raises:
        CourseWriterNameMismatch: The writer's name is not the plugin's name.
        DuplicateCourseWriter: A writer that is not equal is already registered under the name.
    """
    if writer.name != plugin.name:
        logger.error("Course writer '%s' is not named after its plugin '%s'", writer.name, plugin.name)
        raise CourseWriterNameMismatch(writer.name, plugin.name)
    if any(
        registered.name == writer.name and (registered != writer or owner.name != plugin.name)
        for owner, registered in COURSE_WRITERS.iter_items()
    ):
        logger.error("Course writer '%s' collides with a writer already registered", writer.name)
        raise DuplicateCourseWriter(writer.name)
    COURSE_WRITERS.add_item(plugin, writer)


async def get_usable_readers() -> list[StoryboardReader]:
    """Get the storyboard readers the current caller may use, in plugin-name order.

    - Readers of a plugin the caller has switched off, or may not use, are left out.
    - Equal copies from repeated constructions of one plugin fold into one.

    Returns:
        The readers of the plugins the caller may use, without repeats.
    """
    async with session_scope() as session:
        access = await get_caller_plugin_access(session)
    return get_permitted_items(STORYBOARD_READERS, access)


async def get_usable_writers() -> list[CourseWriter]:
    """Get the course writers the current caller may use, in plugin-name order.

    - Writers of a plugin the caller has switched off, or may not use, are left out.
    - Equal copies from repeated constructions of one plugin fold into one.

    Returns:
        The writers of the plugins the caller may use, without repeats.
    """
    async with session_scope() as session:
        access = await get_caller_plugin_access(session)
    return get_permitted_items(COURSE_WRITERS, access)
