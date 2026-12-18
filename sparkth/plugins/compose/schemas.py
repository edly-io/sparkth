import base64
import binascii
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sparkth.plugins.compose.constants import MAX_UPLOADED_FILE_TEXT_CHARS
from sparkth.plugins.compose.context.files import FileUsage
from sparkth.plugins.compose.enums import (
    DocumentSectionProcessingStatus,
    ResponseGenerationStatus,
    ToolExecutionStatus,
)
from sparkth.plugins.compose.lib.studio import BlockChange, StudioTurnContext
from sparkth.plugins.compose.models import MessageRole, MessageType
from sparkth.plugins.compose.planner.types import PlanSnapshot

MAX_FILE_SIZE = 30 * 1024 * 1024  # 30MB


class ChatMessage(BaseModel):
    role: str = Field(..., examples=["user"])
    content: str | list[dict[str, Any]] = Field(...)

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        allowed_roles = {"system", "user", "assistant", "tool"}
        if v not in allowed_roles:
            raise ValueError(f"Invalid role: {v}. Allowed: {', '.join(allowed_roles)}")
        return v

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str | list[dict[str, Any]]) -> str | list[dict[str, Any]]:
        if isinstance(v, str) and not v.strip():
            raise ValueError("Content must not be empty")
        if isinstance(v, list) and len(v) == 0:
            raise ValueError("Content must not be empty")
        if isinstance(v, list):
            for block in v:
                if not isinstance(block, dict):
                    continue
                source = block.get("source")
                if isinstance(source, dict) and source.get("type") == "base64":
                    data = source.get("data", "")
                    try:
                        size = len(base64.b64decode(data))
                    except binascii.Error:
                        raise ValueError("Invalid base64 data in content block")
                    if size > MAX_FILE_SIZE:
                        raise ValueError("File size exceeds 30MB limit")
                if block.get("type") == "drive_file":
                    document_id = block.get("file_id")
                    if not isinstance(document_id, int) or document_id <= 0:
                        raise ValueError("legacy document content block must have a positive integer 'file_id'")
        return v


class UploadedFile(BaseModel):
    """A file uploaded from the computer, as the text read from it.

    Attributes:
        name: The file's name.
        text: The text read from the file.
        size: The file's size in bytes; 0 when the size is not given.
    """

    name: str = Field(max_length=255)
    text: str = Field(max_length=MAX_UPLOADED_FILE_TEXT_CHARS)
    size: int = Field(default=0, ge=0)


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ConversationTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm_config_id: int | None = Field(
        default=None,
        description=(
            "ID of the LLMConfig to use for this turn. Required, except in a session opened from Open edX "
            "Studio, where leaving it out uses the site's AI key."
        ),
    )
    model_override: str | None = Field(
        default=None,
        description="Overrides the model in the selected LLMConfig",
    )
    messages: list[ChatMessage] = Field(..., min_length=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    stream: bool = Field(default=False)
    document_ids: list[int] | None = Field(
        default=None,
        max_length=20,
        description="Document IDs to attach to the conversation before processing.",
    )
    turn_id: UUID | None = Field(
        default=None,
        description="Client-generated id for this turn, used to stop it while it streams.",
    )
    files: list[UploadedFile] = Field(
        default_factory=list,
        description="The files uploaded from the computer with this turn. Kept for later turns, never in the database.",
    )
    context: StudioTurnContext | None = Field(
        default=None,
        description=(
            "Where in an Open edX course the author is. Accepted only in a session opened from Open edX "
            "Studio, for the session's own site and a course the author may edit."
        ),
    )

    @field_validator("messages")
    @classmethod
    def validate_a_user_turn_is_present(cls, v: list[ChatMessage]) -> list[ChatMessage]:
        """A reply answers something a user sent, so one user turn is the minimum.

        Downstream the last user message is what gets answered, judged for scope and retrieved
        against. Without one there is nothing to answer, and every reader of it would need
        behaviour for a turn that does not exist. An attachment-only turn qualifies: what is
        absent there is the text, not the request.
        """
        if not any(message.role == "user" for message in v):
            raise ValueError("messages must include at least one user message")
        return v


class ConversationTurnResponse(BaseModel):
    message: ChatMessage
    conversation_id: UUID | None = None
    model: str
    provider: str
    tokens_used: int | None = None
    cost: float | None = None
    tool_calls: list[ToolCall] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    change_set: list[BlockChange] | None = Field(
        default=None,
        description="Every course block the turn changed. Present only on a turn sent with a Studio context.",
    )


class RagSection(BaseModel):
    type: str
    name: str
    source: str | None = None


class StreamStatusEvent(BaseModel):
    """A status event of a streamed reply: what Compose is doing before or between the reply's text."""

    done: Literal[False] = False


class ResponseGenerationEvent(StreamStatusEvent):
    """Compose starts writing the reply."""

    status: ResponseGenerationStatus


class DocumentSectionProcessingEvent(StreamStatusEvent):
    """Compose scans a document section, or confirms it for the reply."""

    status: DocumentSectionProcessingStatus
    section: RagSection


class StepEvent(StreamStatusEvent):
    """A step starts; ``step_status`` is what the author reads while it works."""

    status: Literal["step"] = "step"
    step_status: str


class PlanEvent(StreamStatusEvent):
    """The plan is shown, or its running step moves."""

    status: Literal["plan"] = "plan"
    plan: PlanSnapshot


class ToolExecutionEvent(StreamStatusEvent):
    """A tool call starts or ends."""

    status: Literal["tool_call"] = "tool_call"
    tool_name: str
    tool_status: ToolExecutionStatus


class ChangeSetEvent(StreamStatusEvent):
    """Every course block the turn changed, sent last before the stream's final event.

    Sent on each turn that carries a Studio context, with an empty list when the turn changed nothing.
    """

    status: Literal["change_set"] = "change_set"
    changes: list[BlockChange]


# Every status event a streamed reply can send.
AnyStreamStatusEvent = (
    ResponseGenerationEvent
    | DocumentSectionProcessingEvent
    | StepEvent
    | PlanEvent
    | ToolExecutionEvent
    | ChangeSetEvent
)


class PersistedToolCall(BaseModel):
    """A tool call a stored reply made: the tool's name, and whether the call was done or failed."""

    name: str
    status: ToolExecutionStatus = ToolExecutionStatus.DONE


class MessageResponse(BaseModel):
    id: int
    role: MessageRole
    content: str
    tokens_used: int | None
    cost: float | None
    created_at: datetime
    message_type: MessageType
    attachment_name: str | None
    attachment_size: int | None
    rag_sections: list[RagSection] | None = None
    tool_calls: list[PersistedToolCall] | None = None
    plan: PlanSnapshot | None = None
    pruned_file_usages: list[FileUsage] | None = None
    is_error: bool = False
    stopped: bool = False
    change_set: list[BlockChange] | None = None


class ConversationResponse(BaseModel):
    id: UUID
    provider: str
    model: str
    title: str | None
    total_tokens_used: int
    total_cost: float
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse]


class ConversationAttachmentCreate(BaseModel):
    """Request body for attaching a document to a conversation."""

    document_id: int


class ConversationAttachmentResponse(BaseModel):
    """Response for a conversation attachment."""

    id: int
    conversation_id: int
    document_id: int
    attached_at: datetime


class AttachedDocumentResponse(BaseModel):
    """Document info returned by the list-attachments endpoint."""

    id: int
    name: str
    size: int | None
    # The id of the source the document came from, or None when that isn't recorded.
    source: str | None


class UploadedFileResponse(BaseModel):
    """The name and size of a file uploaded to a conversation.

    Attributes:
        name: The file's name.
        size: The file's size in bytes, which is what counts toward the conversation's upload limit.
    """

    name: str
    size: int


class ConversationListResponse(BaseModel):
    conversations: list[ConversationResponse]
    total: int
