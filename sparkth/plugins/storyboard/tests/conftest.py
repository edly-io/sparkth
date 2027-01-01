"""Fixtures shared by the tests of the storyboard tools."""

import gc
from collections.abc import Iterator

import pytest

from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.storyboard.enums import ProblemKind
from sparkth.plugins.storyboard.lib.hooks import CourseWriter, StoryboardReader, register_course_writer
from sparkth.plugins.storyboard.tests.helpers import (
    TOOLS_READER_LABEL,
    TOOLS_READER_NAME,
    TOOLS_READER_PLUGIN_NAME,
    TOOLS_WRITER_LABEL,
    TOOLS_WRITER_NAME,
    StubCourseWriter,
    StubSource,
    create_stub_reader,
    get_stub_ungradable_reason_or_none,
    register_stub_reader,
)


@pytest.fixture
def source() -> StubSource:
    """Create the source the stub reader reads."""
    return StubSource()


@pytest.fixture
def stub_reader(source: StubSource) -> Iterator[StoryboardReader]:
    """Register the stub reader for the test, and let its plugin go afterwards."""
    with register_stub_reader(
        TOOLS_READER_PLUGIN_NAME,
        create_stub_reader(
            TOOLS_READER_NAME,
            TOOLS_READER_LABEL,
            get_storyboard=source.get_storyboard,
            get_course_file=source.get_course_file,
        ),
    ) as reader:
        yield reader


@pytest.fixture
def course_writer() -> Iterator[StubCourseWriter]:
    """Register a course writer that records its calls, with the display name of its LMS."""
    recorder = StubCourseWriter()
    plugin = SparkthPlugin(TOOLS_WRITER_NAME)
    DISPLAY_INFO.add_item(plugin, DisplayInfo(TOOLS_WRITER_LABEL, "An LMS for the tools tests"))
    kinds = frozenset({ProblemKind.SINGLE_SELECT})
    writer = CourseWriter(
        TOOLS_WRITER_NAME, kinds, get_stub_ungradable_reason_or_none, recorder.create_course, recorder.apply_changes
    )
    register_course_writer(plugin, writer)
    yield recorder
    del plugin
    gc.collect()
