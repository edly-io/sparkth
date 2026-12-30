"""Stub storyboard readers shared by the storyboard plugin's tests."""

from collections.abc import Awaitable, Callable

from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.types import CourseFile, Storyboard, StoryboardElement


def get_stub_external_id(link: str) -> str | None:
    """Get the link itself as the document's id, so every link is recognised."""
    return link


async def get_stub_title(external_id: str) -> str:
    """Get the same title for every document."""
    return "A title"


async def get_stub_storyboard(external_id: str, document_id: int) -> Storyboard:
    """Get an empty storyboard of the attached document."""
    return Storyboard(document_id, "A title", "1", ())


async def get_stub_course_file(element: StoryboardElement) -> CourseFile:
    """Get an empty image file for the element."""
    return CourseFile(element.id, "a.png", "image/png", b"")


def create_stub_reader(
    name: str,
    label: str = "A stub reader",
    get_external_id_or_none: Callable[[str], str | None] = get_stub_external_id,
    get_title: Callable[[str], Awaitable[str]] = get_stub_title,
) -> StoryboardReader:
    """Create a storyboard reader whose functions are stubs.

    Args:
        name: The reader's name.
        label: The label the author knows the source by.
        get_external_id_or_none: Takes a link; returns the document's id, or None when it is not recognised.
        get_title: Takes a document id; returns its title, or raises as a reader does.

    Returns:
        The stub reader.
    """
    return StoryboardReader(name, label, get_external_id_or_none, get_title, get_stub_storyboard, get_stub_course_file)
