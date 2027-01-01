"""The record of which LMS user each Sparkth user is."""

from typing import Any

from sqlalchemy import Enum, Index, text
from sqlmodel import Column, Field

from sparkth.core.models.base import SoftDeleteModel, TimestampedModel
from sparkth.core.models.types import EncryptedJSON
from sparkth.core.users.enums import LmsIdentityKind


class LmsUserMapping(TimestampedModel, SoftDeleteModel, table=True):
    """One identity of one person on one LMS.

    Each row has one of two identity kinds, ``lti`` or ``api``, and a person known by both has two rows. Among active
    rows ``lms_user_id`` is unique per LMS and identity kind, which refuses a second Sparkth user for the same LMS
    account.
    - An ``lti`` row answers which Sparkth user an LMS user is.
    - An ``api`` row answers which LMS account a Sparkth user acts as, and holds its tokens.

    Attributes:
        plugin_name: The name of the plugin of the LMS the person is on.
        identity_kind: Which kind of id the row holds.
        lms_user_id: The id the LMS gives the person for the row's identity kind.
        user_id: The Sparkth user.
        lms_username: The username on the LMS, for display, never used to match a person.
        lms_email: The email address on the LMS, for display, never used to match a person.
        credentials: The tokens of the LMS account, on an ``api`` row only and empty on an ``lti`` row.
    """

    __tablename__ = "lms_user_mapping"
    __table_args__ = (
        # One LMS user is one Sparkth user.
        Index(
            "uq_lms_user_mapping_lms_user_active",
            "plugin_name",
            "identity_kind",
            "lms_user_id",
            unique=True,
            sqlite_where=text("is_deleted = 0"),
            postgresql_where=text("is_deleted = false"),
        ),
        # One Sparkth user is one user on that LMS.
        Index(
            "uq_lms_user_mapping_user_active",
            "plugin_name",
            "identity_kind",
            "user_id",
            unique=True,
            sqlite_where=text("is_deleted = 0"),
            postgresql_where=text("is_deleted = false"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    plugin_name: str = Field(max_length=255)
    identity_kind: LmsIdentityKind = Field(
        sa_column=Column(
            Enum(
                LmsIdentityKind,
                native_enum=False,
                length=20,
                validate_strings=True,
                values_callable=lambda kinds: [kind.value for kind in kinds],
            ),
            nullable=False,
        )
    )
    lms_user_id: str = Field(max_length=255)
    user_id: int = Field(foreign_key="user.id", index=True)
    lms_username: str | None = Field(default=None, max_length=255)
    lms_email: str | None = Field(default=None, max_length=255)
    credentials: dict[str, Any] | None = Field(default=None, repr=False, sa_column=Column(EncryptedJSON, nullable=True))
