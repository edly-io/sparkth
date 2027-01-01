"""Pydantic models of the storyboard plugin's routes and tools."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    AttachLinkError,
    ChangeDecision,
    ChangeSetKind,
    ChangeSetStatus,
    ChunkKind,
    ChunkStatus,
)
from sparkth.plugins.storyboard.lib.schemas import CourseChange, CourseOutline, FailedNode, StoryboardFlag


class AttachStoryboardsRequest(BaseModel):
    """The links an author pasted to attach as storyboards.

    Attributes:
        links: The pasted links, at least one; each is stripped of whitespace and must not be blank.
    """

    links: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]] = Field(
        min_length=1, max_length=20
    )


class AttachedStoryboard(BaseModel):
    """A storyboard attached as a document.

    Attributes:
        id: The document's id.
        name: The storyboard's title in its source.
        source: The source of the document, always the storyboard plugin's name.
    """

    id: int
    name: str
    source: str


class StoryboardLinkError(BaseModel):
    """Why one pasted link was not attached.

    Attributes:
        link: The link as pasted, without surrounding whitespace.
        error: The reason the link was refused.
        source: The label of the source that recognised the link, for a link it could not read.
        readers: The labels of the sources Sparkth can read, only for a link that no source recognises.
    """

    link: str
    error: AttachLinkError
    source: str | None = None
    readers: list[str] = []


class AttachStoryboardsResponse(BaseModel):
    """What came of pasting links, link by link.

    Attributes:
        documents: The storyboards attached, in the order their links first appeared.
        errors: The links that were not attached, in the order they first appeared.
    """

    documents: list[AttachedStoryboard]
    errors: list[StoryboardLinkError]


class ChangeSetPreview(BaseModel):
    """A proposed change set as the author reviews it, with how its blocks stand once it is applied.

    Attributes:
        id: The change set's id.
        kind: Whether the changes create a course or update one.
        status: Where the change set stands between its proposal and its application.
        outline: The proposed course outline.
        changes: The proposed course changes.
        flags: What needs the author's attention.
        element_texts: The text of each storyboard element the outline cites, by element id.
        decisions: The author's decision for each change, by node key.
        destination_lms: The name of the LMS the course is built in, translated.
        course_key: The key of the storyboard course in the LMS once applied, or None.
        block_statuses: How each change of this change set stands once it is applied, by node key; empty before.
    """

    id: int
    kind: ChangeSetKind
    status: ChangeSetStatus
    outline: CourseOutline
    changes: list[CourseChange]
    flags: list[StoryboardFlag]
    element_texts: dict[str, str]
    decisions: dict[str, ChangeDecision]
    destination_lms: str
    course_key: str | None
    block_statuses: dict[str, AppliedChangeStatus]


class CourseChunk(BaseModel):
    """The course settings, or one module, that is planned and written at once.

    Attributes:
        kind: Whether the chunk holds the course settings or a module.
        first_element_id: The top-level storyboard element the chunk starts at, or None for the course settings.
        status: Where the chunk stands while the course is written.
        flags_end: The number of flags the change set held once the chunk was written, or None before.
        failed_nodes: The changes of the chunk that failed, with the writer's reasons.
        critical_flags: The critical flags the chunk waits on.
    """

    kind: ChunkKind
    first_element_id: str | None
    status: ChunkStatus = ChunkStatus.PENDING
    flags_end: int | None = None
    failed_nodes: list[FailedNode] = []
    critical_flags: list[StoryboardFlag] = []
