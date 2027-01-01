"""Enums shared across the storyboard plugin."""

from enum import StrEnum


class ElementKind(StrEnum):
    """What a storyboard element is in its document."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    TABLE_CELL = "table_cell"
    IMAGE = "image"
    VIDEO_LINK = "video_link"
    HORIZONTAL_RULE = "horizontal_rule"


class ProblemKind(StrEnum):
    """The kind of problem a course asks a learner to answer."""

    SINGLE_SELECT = "single_select"
    MULTIPLE_SELECT = "multiple_select"
    DROPDOWN = "dropdown"
    TEXT_INPUT = "text_input"
    NUMERICAL_INPUT = "numerical_input"
    DRAG_AND_DROP = "drag_and_drop"
    OPEN_RESPONSE = "open_response"


class ResponseRequirement(StrEnum):
    """Whether a learner must give a kind of response to an open response."""

    REQUIRED = "required"
    OPTIONAL = "optional"


class AssessmentStepKind(StrEnum):
    """Who assesses a learner's response to an open response."""

    PEER = "peer"
    SELF = "self"
    STAFF = "staff"


class ShowAnswerRule(StrEnum):
    """When a problem shows its answer to a learner."""

    ALWAYS = "always"
    AFTER_ATTEMPT = "after_attempt"
    AFTER_DUE = "after_due"
    AFTER_ALL_ATTEMPTS = "after_all_attempts"
    NEVER = "never"


class CoursePacing(StrEnum):
    """Whether learners move through a course at their own pace or at the instructor's."""

    SELF_PACED = "self_paced"
    INSTRUCTOR_PACED = "instructor_paced"


class FlagKind(StrEnum):
    """Why a part of a storyboard needs the author's attention."""

    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"
    CONFLICT = "conflict"
    DESTRUCTIVE = "destructive"


class FlagSeverity(StrEnum):
    """How urgently the author must act on a flag."""

    CRITICAL = "critical"
    REVIEW_LATER = "review_later"


class CourseNodeKind(StrEnum):
    """The kind of course part a change touches."""

    SECTION = "section"
    SUBSECTION = "subsection"
    UNIT = "unit"
    TEXT = "text"
    VIDEO = "video"
    PROBLEM = "problem"
    COURSE_DETAILS = "course_details"
    GRADING_POLICY = "grading_policy"


class ChangeAction(StrEnum):
    """What a change does to a course part."""

    ADD = "add"
    UPDATE = "update"
    MOVE = "move"
    DELETE = "delete"


class AppliedChangeStatus(StrEnum):
    """How a change stands once a writer has applied it.

    A not-verified change was written, but its block cannot be read back to be checked.
    """

    APPLIED = "applied"
    DIFFERS = "differs"
    NOT_VERIFIED = "not_verified"
    FAILED = "failed"


class ChangeSetKind(StrEnum):
    """Whether a set of changes creates a course or updates one."""

    CREATE = "create"
    UPDATE = "update"


class ChangeSetStatus(StrEnum):
    """Where a set of changes stands between its proposal and its application.

    A building change set has its course run, and its chunks are being written.
    """

    PROPOSED = "proposed"
    BUILDING = "building"
    APPLIED = "applied"
    PARTLY_APPLIED = "partly_applied"
    STALE = "stale"
    CANCELLED = "cancelled"


class ChunkKind(StrEnum):
    """What a chunk of a course holds."""

    COURSE_SETTINGS = "course_settings"
    MODULE = "module"


class ChunkStatus(StrEnum):
    """Where a chunk stands while the course is written."""

    PENDING = "pending"
    WRITING = "writing"
    WRITTEN = "written"


class ChangeDecision(StrEnum):
    """What the author decided about one change of a set."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"


class AttachLinkError(StrEnum):
    """Why a pasted link could not be attached as a storyboard."""

    NOT_RECOGNISED = "not_recognised"
    SOURCE_NOT_CONNECTED = "source_not_connected"
    NOT_READABLE = "not_readable"
    FORMAT_NOT_SUPPORTED = "format_not_supported"
