"""Types shared by the storyboard plugin's services."""

from collections.abc import Mapping
from dataclasses import dataclass

from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseOutline, StoryboardFlag
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement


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


@dataclass(frozen=True)
class ChunkComposition:
    """A chunk's outline composed with the outline of the course so far.

    Attributes:
        check_outline: The outline the chunk is checked as: its own part of the course and only its own flags.
        outline: The outline of the course with the chunk added.
        flags: The flags the chunk raised itself.
        errors: What is wrong with the chunk apart from what the fidelity check finds.
    """

    check_outline: CourseOutline
    outline: CourseOutline
    flags: tuple[StoryboardFlag, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True)
class ChunkScope:
    """The part of the storyboards that one chunk of a course is checked against.

    Attributes:
        elements: The chunk's own top-level elements, each of which the chunk must account for.
        shared_elements: The top-level elements of the shared parts, which a chunk may cite for answers, feedback,
            hints and explanations but never places as content.
    """

    elements: tuple[StoryboardElement, ...]
    shared_elements: tuple[StoryboardElement, ...] = ()


@dataclass(frozen=True)
class ChunkRanges:
    """The top-level storyboard elements that each chunk of a course holds, and the shared parts hold.

    Attributes:
        chunks: The top-level elements of each chunk, in chunk order; the first holds the course settings.
        shared: The top-level elements of each shared part, one tuple per part, in reading order.
    """

    chunks: tuple[tuple[StoryboardElement, ...], ...]
    shared: tuple[tuple[StoryboardElement, ...], ...]
