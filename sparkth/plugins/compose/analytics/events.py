"""The compose plugin's analytics event schemas.

Payloads carry identifiers, lengths, flags and names only: no message content, title,
prompt, tool argument or tool output.
"""

from enum import StrEnum
from typing import Literal

from pydantic import NonNegativeInt

from sparkth.lib.analytics import AnalyticsEventSchema
from sparkth.lib.audit import ToolFailureKind
from sparkth.plugins.compose.enums import ApprovalAnswer


class ComposeConversationStarted(AnalyticsEventSchema):
    """A new authoring conversation was created."""

    event_type = "compose.conversation_started"
    version = 1

    conversation_id: str
    provider: str
    model: str


class ComposeMessageSent(AnalyticsEventSchema):
    """An instructor turn was persisted.

    ``message_length`` counts the stored row, so a text-less turn records the length of
    the ``"[Document attachment]"`` placeholder rather than zero.
    ``has_attachment`` is true when the request carried ``files``, the files uploaded from the
    computer with this turn. Documents attached by ``document_ids`` don't count.
    """

    event_type = "compose.message_sent"
    version = 1

    conversation_id: str
    provider: str
    model: str
    message_length: NonNegativeInt
    has_attachment: bool


class ComposeTurnServed(AnalyticsEventSchema):
    """A turn's reply was served, including one the author stopped before or during the reply.

    Not every delivered reply emits this: the RAG-no-results and streaming-error branches
    reply without calling the model.
    ``rag_used`` means a step searched the attached documents, not that it found anything.
    ``tool_call_count`` counts attempts.
    ``stopped_at`` is where the author's stop landed, or ``None`` for a turn that ran to the
    end; a ``before_model`` stop persists an empty reply.
    ``agent`` is the registered name of the agent that answered last, and ``None`` when no agent did.
    ``refused`` is true for a refusal. ``agents`` are the registered names of the agents that ran, in order.
    """

    event_type = "compose.turn_served"
    version = 1

    conversation_id: str
    provider: str
    model: str
    streamed: bool
    rag_used: bool
    tool_call_count: NonNegativeInt
    stopped_at: StopPoint | None
    agent: str | None
    refused: bool
    agents: list[str]


class ComposeTurnServedV2(ComposeTurnServed):
    """``compose.turn_served`` with how the author's message reached the turn's agents.

    Attributes:
        routed_to_agent_in_progress: Whether the message went straight to the agent working on a step in progress.
        returned_to_planner: Whether an agent returned the message to the planner.
    """

    version = 2

    routed_to_agent_in_progress: bool = False
    returned_to_planner: bool = False


class ComposeTurnServedV3(ComposeTurnServedV2):
    """``compose.turn_served`` with the turn's part in the approval of a proposed call.

    Attributes:
        call_proposed: Whether the turn ended on a question about a proposed call.
        approval_answer: How the author's message answered the question of the turn before. None when no call
            was waiting.
    """

    version = 3

    call_proposed: bool = False
    approval_answer: ApprovalAnswer | None = None


class ToolOutcome(StrEnum):
    """Whether a tool call did what it was asked."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ComposeToolInvoked(AnalyticsEventSchema):
    """One tool execution — the authoring-output event.

    Counts attempts; ``outcome`` says whether the call succeeded. ``failure_kind`` is
    ``None`` exactly when it did; a tool that raised is ``unknown``. ``tool_category`` is the
    category the tool was contributed under, or its agent's name when it has none.
    """

    event_type = "compose.tool_invoked"
    version = 1

    conversation_id: str
    tool_name: str
    tool_category: str
    outcome: ToolOutcome
    failure_kind: ToolFailureKind | None


class ComposeDocumentAttached(AnalyticsEventSchema):
    """An instructor put a document in play for a conversation.

    ``source`` separates a deliberate attach from one named on a turn's request.
    Re-attaching an already-attached document emits nothing.
    """

    event_type = "compose.document_attached"
    version = 1

    conversation_id: str
    document_id: int
    source: Literal["explicit", "turn_request"]


class ComposeDocumentDetached(AnalyticsEventSchema):
    """An instructor removed a document from a conversation.

    ``seconds_attached`` is measured from the removed row's ``attached_at`` — the one fact
    about it that outlives the row.
    """

    event_type = "compose.document_detached"
    version = 1

    conversation_id: str
    document_id: int
    seconds_attached: NonNegativeInt


class ComposeDocumentsSkipped(AnalyticsEventSchema):
    """A turn's request named documents that were silently dropped from the turn.

    Counts only, never ids: a skipped id may belong to another user.
    """

    event_type = "compose.documents_skipped"
    version = 1

    conversation_id: str
    requested_count: NonNegativeInt
    skipped_count: NonNegativeInt


class ComposeAttachmentUnusable(AnalyticsEventSchema):
    """A turn ran while an attached document was not ingestible, so it was ignored.

    Chat reads only READY attachments, so the instructor gets a reply that ignores their
    file. Emitted once per unusable document per turn; re-emitting across turns is
    intended.
    """

    event_type = "compose.attachment_unusable"
    version = 1

    conversation_id: str
    document_id: int
    status: Literal["queued", "processing", "failed", "deleted"]


class ScopeVerdict(StrEnum):
    """What the scope classifier decided about one turn, in recorded ``compose.scope_classified`` rows.

    ``IN_SCOPE`` means the message belonged to at least one of the assistant's capabilities.
    """

    IN_SCOPE = "in_scope"
    OUT_OF_SCOPE = "out_of_scope"


class ComposeScopeClassified(AnalyticsEventSchema):
    """The scope classifier judged one turn. No longer emitted; registered so recorded rows still read.

    ``out_of_scope`` was a refusal. ``conversation_id`` is null on a first message, judged before the
    conversation existed. ``classifier_model`` is the classifier's own model, not the conversation's.
    """

    event_type = "compose.scope_classified"
    version = 1

    conversation_id: str | None
    provider: str
    classifier_model: str
    verdict: ScopeVerdict
    history_turns: NonNegativeInt
    attachment_count: NonNegativeInt
    query_length: NonNegativeInt


class ComposeRagSearchClassified(AnalyticsEventSchema):
    """The search classifier decided whether a turn needed the attached documents. No longer emitted;
    registered so recorded rows still read.

    ``requires_search=False`` meant attached documents were deliberately not read.
    ``documents_with_unreadable_structure`` counts failed heading lookups, not documents
    that genuinely have no sections.
    """

    event_type = "compose.rag_search_classified"
    version = 1

    conversation_id: str
    provider: str
    classifier_model: str
    requires_search: bool
    document_count: NonNegativeInt
    documents_with_unreadable_structure: NonNegativeInt


class SearchResult(StrEnum):
    """Whether a document search returned anything. A closed set, never the query."""

    FOUND = "found"
    EMPTY = "empty"


class ComposeRagSearchCompleted(AnalyticsEventSchema):
    """A turn searched its attached documents and the search returned.

    ``result`` is ``empty`` exactly when ``chunks_found`` is 0. On a streamed turn that is the turn
    that replies asking the author to rephrase; a non-streamed turn goes on to the model. A search
    that errors is ``compose.turn_failed`` instead.
    ``document_count`` counts the documents searched. A search that named no document isn't recorded.
    """

    event_type = "compose.rag_search_completed"
    version = 1

    conversation_id: str
    provider: str
    result: SearchResult
    chunks_found: NonNegativeInt
    document_count: NonNegativeInt
    streamed: bool


class StopPoint(StrEnum):
    """Where in a turn the author's stop landed.

    A closed set on purpose: it names a phase the system chose, never anything the author typed.
    """

    BEFORE_MODEL = "before_model"
    STREAMING = "streaming"


class TurnFailureCause(StrEnum):
    """Why a turn ended in an error message instead of a reply.

    A closed set on purpose: the exception's own text can quote a prompt or a document, so
    the cause is named from here rather than carried from the error. ``RAG_SEARCH_ERROR`` and
    ``RAG_RETRIEVAL_ERROR`` are no longer recorded; they stay so recorded rows still read.
    """

    LLM_CONFIG_UNUSABLE = "llm_config_unusable"
    PROVIDER_API_ERROR = "provider_api_error"
    RAG_SEARCH_ERROR = "rag_search_error"
    RAG_RETRIEVAL_ERROR = "rag_retrieval_error"
    UNEXPECTED = "unexpected"


class ComposeTurnFailed(AnalyticsEventSchema):
    """A turn ended in an error message instead of a reply.

    ``provider`` and ``model`` are null only for ``llm_config_unusable``, where neither has
    resolved yet. ``conversation_id`` is null when the turn failed before a conversation
    existed.
    """

    event_type = "compose.turn_failed"
    version = 1

    conversation_id: str | None
    provider: str | None
    model: str | None
    cause: TurnFailureCause
    streamed: bool
