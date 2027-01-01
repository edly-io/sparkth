"""Types shared by the storyboard plugin's services."""

from collections.abc import Mapping
from dataclasses import dataclass

from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseOutline, StoryboardFlag
from sparkth.plugins.storyboard.lib.types import Storyboard


@dataclass(frozen=True)
class ReadStoryboard:
    """An attached storyboard as it was read, with the reader that read it.

    Attributes:
        storyboard: The storyboard, at the revision it was read.
        reader: The reader of the storyboard's source, which can also fetch the files the storyboard refers to.
    """

    storyboard: Storyboard
    reader: StoryboardReader


@dataclass(frozen=True)
class WrittenChunk:
    """A chunk as a writer wrote it, with what it adds to the change set.

    Attributes:
        index: The position of the chunk in the change set.
        outline: The composed outline that holds this chunk.
        changes: The changes the chunk applied.
        applied: How each change stands once the writer has applied it.
        flags: The flags the chunk raised that the change set does not hold yet.
        element_texts: The text of each storyboard element the chunk cites, by element id.
    """

    index: int
    outline: CourseOutline
    changes: tuple[CourseChange, ...]
    applied: tuple[AppliedChange, ...]
    flags: tuple[StoryboardFlag, ...]
    element_texts: Mapping[str, str]
