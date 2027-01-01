"""Database tables of the storyboard plugin."""

from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Column, Enum, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field

from sparkth.lib.models import TimestampedModel
from sparkth.plugins.storyboard.enums import ChangeSetKind, ChangeSetStatus


def _create_json_column() -> Column[Any]:
    """Create a required column that is JSONB on PostgreSQL and plain JSON on the SQLite test database.

    Returns:
        The column.
    """
    return Column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)


def _get_enum_values(enum_cls: type[StrEnum]) -> list[str]:
    """Get the member values of an enum, which are the labels of its native database type.

    Args:
        enum_cls: The enum.

    Returns:
        The values, in definition order.
    """
    return [member.value for member in enum_cls]


def _create_enum_column(enum_cls: type[StrEnum], name: str) -> Column[Any]:
    """Create a required column of a native enum whose labels are the members' values.

    Args:
        enum_cls: The enum the column holds.
        name: The name of the native database type.

    Returns:
        The column.
    """
    return Column(Enum(enum_cls, name=name, values_callable=_get_enum_values), nullable=False)


class StoryboardDocument(TimestampedModel, table=True):
    """The link between an attached document and the storyboard it was read from.

    Attributes:
        id: The row's primary key.
        user_id: The author who attached the storyboard, kept beside the document so the lookup needs no join.
        document_id: The document that stands for the storyboard in the author's chats.
        reader: The name of the reader that reads the storyboard.
        external_id: The storyboard's id in its source, such as a Google Docs document id.
    """

    __tablename__ = "storyboard_documents"
    __table_args__ = (UniqueConstraint("user_id", "reader", "external_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    document_id: int = Field(foreign_key="documents.id", unique=True)
    reader: str = Field(max_length=100)
    external_id: str = Field(max_length=255)


class StoryboardCourse(TimestampedModel, table=True):
    """A course Sparkth built from storyboards, and where each of its parts lives in the LMS.

    Attributes:
        id: The row's primary key.
        user_id: The author the course belongs to.
        publishing_plugin: The name of the plugin that publishes the course, such as `openedx`.
        course_key: The course's key in the LMS.
        url: The address of the course outline in the LMS's authoring app, or None when it was not kept.
        document_ids: The ids of the storyboard documents the course was built from, in outline order.
        applied_outline: The outline of the parts that were created, as JSON.
        revisions: The storyboard revisions the course was built from, as JSON.
        node_map: For each created node key, the block's `locator`, `fingerprint` and applied `status`, as JSON.
    """

    __tablename__ = "storyboard_courses"
    __table_args__ = (UniqueConstraint("user_id", "publishing_plugin", "course_key"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    publishing_plugin: str = Field(max_length=100)
    course_key: str = Field(max_length=255)
    url: str | None = Field(default=None, max_length=2048)
    document_ids: list[int] = Field(sa_column=_create_json_column())
    applied_outline: dict[str, Any] = Field(sa_column=_create_json_column())
    revisions: list[dict[str, Any]] = Field(sa_column=_create_json_column())
    node_map: dict[str, dict[str, str | None]] = Field(sa_column=_create_json_column())


class StoryboardChangeSet(TimestampedModel, table=True):
    """The changes the agent proposed to a course, kept until the author applies or drops them.

    Attributes:
        id: The row's primary key.
        user_id: The author the change set belongs to.
        kind: Whether the changes create a course or update one.
        status: Where the change set stands between its proposal and its application.
        outline: The proposed course outline, as JSON.
        changes: The proposed course changes, as JSON.
        decisions: The author's decision for each change, by node key.
        flags: What needs the author's attention, as JSON.
        element_texts: The text of each storyboard element the outline cites, by element id.
        revisions: The storyboard revisions the proposal was made from, as JSON.
        chunks: The chunks the course is written in, with where each stands, as JSON.
        shared_parts: The ids of the top-level elements each shared part starts at; a shared part belongs to no chunk.
        storyboard_course_id: The course built from this change set, or None before it is applied.
    """

    __tablename__ = "storyboard_change_sets"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    kind: ChangeSetKind = Field(sa_column=_create_enum_column(ChangeSetKind, "storyboardchangesetkind"))
    status: ChangeSetStatus = Field(
        default=ChangeSetStatus.PROPOSED,
        sa_column=_create_enum_column(ChangeSetStatus, "storyboardchangesetstatus"),
    )
    outline: dict[str, Any] = Field(sa_column=_create_json_column())
    changes: list[dict[str, Any]] = Field(sa_column=_create_json_column())
    decisions: dict[str, str] = Field(default_factory=dict, sa_column=_create_json_column())
    flags: list[dict[str, Any]] = Field(sa_column=_create_json_column())
    element_texts: dict[str, str] = Field(sa_column=_create_json_column())
    revisions: list[dict[str, Any]] = Field(sa_column=_create_json_column())
    chunks: list[dict[str, Any]] = Field(default_factory=list, sa_column=_create_json_column())
    shared_parts: list[str] = Field(default_factory=list, sa_column=_create_json_column())
    storyboard_course_id: int | None = Field(default=None, foreign_key="storyboard_courses.id")
