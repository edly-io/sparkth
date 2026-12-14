"""Database models for the Open edX plugin: the sites that may open Studio sessions, and their authors.

This module was generated with LLM (Claude) assistance.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel

from sparkth.lib.models import TimestampedModel, utc_now


class OpenEdxSite(TimestampedModel, SQLModel, table=True):
    """An Open edX site trusted to open Studio sessions.

    ``id`` is the slug the site's Studio sends as its site id. ``jwks`` is the site's public
    signing key set, and ``jwt_issuer`` and ``jwt_audience`` are the values its author tokens carry.
    ``allowed_origins`` lists the browser origins Studio is served from. ``llm_config_id`` is the AI
    key that pays for the site's Studio use and ``service_user_id`` the account that owns that key.
    Both stay empty until the key exists.
    """

    __tablename__ = "openedx_sites"

    id: str = Field(primary_key=True, max_length=64)
    name: str = Field(max_length=255)
    lms_url: str = Field(max_length=255)
    studio_url: str = Field(max_length=255)
    jwt_issuer: str = Field(max_length=255)
    jwt_audience: str = Field(max_length=255)
    jwks: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    allowed_origins: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    llm_config_id: int | None = Field(default=None, foreign_key="llm_configs.id")
    service_user_id: int | None = Field(default=None, foreign_key="user.id")
    enabled: bool = Field(default=True)


class OpenEdxIdentity(TimestampedModel, SQLModel, table=True):
    """Links one account on an Open edX site to the Sparkth user it signs in as."""

    __tablename__ = "openedx_identities"
    __table_args__ = (UniqueConstraint("site_id", "lms_user_id", name="uq_openedx_identities_site_lms_user"),)

    id: int | None = Field(default=None, primary_key=True)
    site_id: str = Field(foreign_key="openedx_sites.id", max_length=64, nullable=False)
    lms_user_id: int = Field(nullable=False)
    user_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    lms_username: str = Field(max_length=255)
    last_seen_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),  # type: ignore
        nullable=False,
    )
