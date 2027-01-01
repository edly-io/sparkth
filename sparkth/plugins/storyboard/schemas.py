"""Pydantic models of the storyboard plugin's routes and tools."""

from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    AttachLinkError,
    ChangeDecision,
    ChangeSetKind,
    ChangeSetStatus,
    ChunkKind,
    ChunkStatus,
)
from sparkth.plugins.storyboard.lib.schemas import (
    CourseChange,
    CourseIdentity,
    CourseOutline,
    CourseSettings,
    ElementReference,
    FailedNode,
    GradingPolicy,
    Instruction,
    Section,
    StoryboardFlag,
    StoryboardRevision,
)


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


class ReviewItem(BaseModel):
    """One review-later flag, as the course card lists it.

    Attributes:
        unit: The title of the unit, subsection or section the flag names, or None when it names no known part.
        message: What the author needs to know.
    """

    unit: str | None
    message: str


class ReviewGroup(BaseModel):
    """The review-later flags of the course settings or of one module.

    Attributes:
        module: The module's number, counted from 1, or None for the course settings and front matter.
        title: The module's title, or None for the course settings or when the title is unknown.
        items: The flags, in the order they were raised.
    """

    module: int | None
    title: str | None
    items: list[ReviewItem]


class UnsettledPart(BaseModel):
    """One part of the course that was not created, was changed in the LMS or could not be verified.

    Attributes:
        title: The part's title, or None when it has none.
        unit_title: The title of the unit an untitled component is in, or None for any other part.
        kind: The kind of course part, e.g. `unit` or `video`.
        status: How the part stands: failed, differs or not verified.
    """

    title: str | None
    unit_title: str | None
    kind: str
    status: AppliedChangeStatus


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
        course_key: The key of the storyboard course in the LMS once its run exists, or None.
        studio_url: The address of the course outline in the LMS's authoring app, or None when it was not kept.
        block_statuses: How each change of this change set stands once it is applied, by node key; empty before.
        unsettled_parts: The parts that were not created, were changed in the LMS or could not be verified.
        course_title: The course's title, or None when it cannot be read.
        course_run: The course run the author named, or None when no run is given.
        module_count: The number of modules the course has.
        modules_written: The number of modules written so far.
        questions: The critical flags the author must answer before the build goes on.
        review_groups: The review-later flags, grouped for the author: the course first, then each module.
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
    studio_url: str | None
    block_statuses: dict[str, AppliedChangeStatus]
    unsettled_parts: list[UnsettledPart]
    course_title: str | None
    course_run: str | None
    module_count: int
    modules_written: int
    questions: list[StoryboardFlag]
    review_groups: list[ReviewGroup]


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


# The id of a storyboard element, which is never blank.
_ElementId = Annotated[str, StringConstraints(min_length=1)]


def _check_flags_name_no_node(flags: Sequence[StoryboardFlag], owner: str) -> None:
    """Check that no flag names a node key, because the outline the flags join has no such node yet.

    Args:
        flags: The flags to check.
        owner: What the flags belong to, as the error names it, such as `A plan`.

    Raises:
        ValueError: A flag has a node key or a kept node key.
    """
    if any(flag.node_key is not None or flag.kept_node_key is not None for flag in flags):
        raise ValueError(f"{owner} flag names no node: leave node_key and kept_node_key out.")


class CoursePlan(BaseModel):
    """What the author approves before the course is built: its title, its modules and its shared parts.

    Attributes:
        writer: The name of the publishing plugin, such as `openedx`.
        identity: The course's identity, when the author gave it.
        storyboard_revisions: The storyboard revisions the plan was written from, in attachment order.
        title: The element that holds the course title.
        modules: The first element of each module, in storyboard order; each module becomes one section.
        shared_parts: The first element of each shared part, which every module may cite and none places.
        flags: What needs the author's attention.
    """

    model_config = ConfigDict(extra="forbid")

    writer: str = Field(description="The name of the plugin that publishes the course, such as 'openedx'.")
    identity: CourseIdentity | None = Field(
        default=None, description="The course identity, only as the author gave it."
    )
    storyboard_revisions: list[StoryboardRevision] = Field(
        description="The revision of each storyboard read, in the order the storyboards were attached."
    )
    title: ElementReference = Field(description="The element holding the course title.")
    modules: list[_ElementId] = Field(
        min_length=1,
        description=(
            "The id of the first element of each module, in storyboard order. Each module becomes one section. "
            "A module runs from its first element up to the next module or shared part start, across documents."
        ),
    )
    shared_parts: list[_ElementId] = Field(
        default=[],
        description=(
            "The id of the first element of each shared part, such as an answer key or a grading table that "
            "several modules cite. It is listed with every module and never placed. A shared part runs from its "
            "first element up to the next module or shared part start, across documents: it also takes every "
            "element after it up to that start."
        ),
    )
    flags: list[StoryboardFlag] = Field(
        default=[],
        description="What needs the author's attention. A plan has no nodes yet, so no flag names a node key.",
    )

    @model_validator(mode="after")
    def _check_plan_flags(self) -> Self:
        """Check that no flag of the plan names a node key.

        Returns:
            The plan, unchanged.

        Raises:
            ValueError: A flag has a node key or a kept node key.
        """
        _check_flags_name_no_node(self.flags, "A plan")
        return self


class CourseSettingsOutline(BaseModel):
    """The course's own details, grading and instructions: the outline of the course settings chunk.

    Attributes:
        settings: The course's own details.
        grading: The grading policy, when the storyboards give one.
        instructions: The storyboard elements of the course settings that instruct Sparkth.
        flags: What needs the author's attention in the course settings.
    """

    model_config = ConfigDict(extra="forbid")

    settings: CourseSettings = Field(description="The course's own details.")
    grading: GradingPolicy | None = Field(
        default=None, description="The grading policy, when the storyboards give one."
    )
    instructions: list[Instruction] = Field(default=[], description="The elements that instruct Sparkth.")
    flags: list[StoryboardFlag] = Field(
        default=[], description="What needs the author's attention. A flag names no node key: no module is built yet."
    )

    @model_validator(mode="after")
    def _check_settings_flags(self) -> Self:
        """Check that no flag of the course settings names a node key.

        Returns:
            The course settings outline, unchanged.

        Raises:
            ValueError: A flag has a node key or a kept node key.
        """
        _check_flags_name_no_node(self.flags, "A course settings")
        return self


class ModuleOutline(BaseModel):
    """One module of the course: a section, with the instructions and flags of that module.

    Attributes:
        section: The section the module becomes.
        instructions: The storyboard elements of the module that instruct Sparkth.
        flags: What needs the author's attention in the module.
    """

    model_config = ConfigDict(extra="forbid")

    section: Section = Field(description="The section this module becomes.")
    instructions: list[Instruction] = Field(default=[], description="The elements that instruct Sparkth.")
    flags: list[StoryboardFlag] = Field(
        default=[], description="What needs the author's attention. A flag names only nodes of this module."
    )
