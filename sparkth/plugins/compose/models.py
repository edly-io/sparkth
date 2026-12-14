from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import field_validator
from sqlalchemy import Connection, DateTime, ForeignKey, Index, Integer, UniqueConstraint, event
from sqlalchemy.orm import Mapper
from sqlmodel import Column, Field, Relationship, SQLModel, Text
from uuid6 import uuid7

from sparkth.lib.models import TimestampedModel
from sparkth.lib.permissions.scopes import USER, PermissionScopeObject, ScopeObjectMixin
from sparkth.plugins.compose.permissions import CONVERSATION

MessageType = Literal["text", "attachment"]
MessageRole = Literal["system", "user", "assistant", "tool"]


class Conversation(ScopeObjectMixin, TimestampedModel, SQLModel, table=True):
    """A chat conversation, an object of the conversation scope under its owner's user scope."""

    scope = CONVERSATION
    __tablename__ = "compose_conversations"
    __table_args__ = (
        Index("idx_user_created", "user_id", "created_at"),
        Index("idx_provider_model", "provider", "model"),
    )

    id: int | None = Field(default=None, primary_key=True)
    uuid: UUID = Field(default_factory=uuid7, unique=True, index=True)
    user_id: int = Field(foreign_key="user.id", index=True, nullable=False)
    llm_config_id: int | None = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("llm_configs.id", ondelete="SET NULL"),
            index=True,
            nullable=True,
        ),
    )
    provider: str = Field(max_length=50, nullable=False)
    model: str = Field(max_length=100, nullable=False)
    title: str | None = Field(default=None, max_length=255)
    total_tokens_used: int = Field(default=0)
    total_cost: float = Field(default=0.0)

    messages: list["Message"] = Relationship(
        back_populates="conversation",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    attachments: list["ConversationAttachment"] = Relationship(
        sa_relationship_kwargs={"cascade": "all, delete-orphan", "lazy": "select"}
    )

    @property
    def scope_id(self) -> str:
        """The conversation's UUID as a string."""
        return str(self.uuid)

    @property
    def path(self) -> str:
        """The scope path of the conversation: its parent path, then its own segment.

        - With a stored parent path, that parent comes first: ``user:7`` gives ``user:7/conversation:<uuid>``.
        - With none stored, the owner's user scope comes first: owner 9 gives ``user:9/conversation:<uuid>``.
        """
        parent = self.parent_scope_path or PermissionScopeObject(USER, str(self.user_id)).path
        return PermissionScopeObject(self.scope, self.scope_id, parent_path=parent).path


@event.listens_for(Conversation, "before_insert")
def set_conversation_parent_scope_path(
    _mapper: Mapper[Conversation], _connection: Connection, conversation: Conversation
) -> None:
    """Fill the owner's scope path on a conversation stored without one."""
    if conversation.parent_scope_path is None:
        conversation.parent_scope_path = PermissionScopeObject(USER, str(conversation.user_id)).path


class Message(TimestampedModel, SQLModel, table=True):
    __tablename__ = "compose_messages"
    __table_args__ = (
        Index("idx_conversation_created", "conversation_id", "created_at"),
        Index("idx_conversation_role", "conversation_id", "role"),
    )

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("compose_conversations.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        ),
    )
    role: str = Field(max_length=20, nullable=False)
    content: str = Field(sa_column=Column(Text, nullable=False))
    tokens_used: int | None = Field(default=None)
    cost: float | None = Field(default=None)
    is_error: bool = Field(default=False)
    model_metadata: str | None = Field(default=None, sa_column=Column(Text))
    # Only older messages are "attachment" ones, holding an upload's name, size and text; new messages are text.
    message_type: str = Field(default="text", max_length=20)
    attachment_name: str | None = Field(default=None, max_length=255)
    attachment_size: int | None = Field(default=None)
    conversation: Conversation = Relationship(back_populates="messages")

    @field_validator("message_type")
    @classmethod
    def validate_message_type(cls, v: str) -> str:
        allowed: tuple[MessageType, ...] = ("text", "attachment")
        if v not in allowed:
            raise ValueError(f"message_type must be one of {allowed}, got '{v}'")
        return v


class ConversationAttachment(SQLModel, table=True):
    """Join table linking conversations to attached core documents."""

    __tablename__ = "compose_conversation_attachments"
    __table_args__ = (
        UniqueConstraint("conversation_id", "document_id", name="uq_conv_document_attachment"),
        Index("idx_conv_attach_conversation", "conversation_id"),
        Index("idx_conv_attach_document", "document_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("compose_conversations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    document_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    attached_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
