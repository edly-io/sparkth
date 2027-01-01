from dataclasses import asdict, dataclass, replace
from functools import partial
from typing import Any, Literal, assert_never, cast
from uuid import UUID

from fastapi.responses import StreamingResponse
from langchain_core.exceptions import LangChainException
from pydantic import TypeAdapter, ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.analytics import AnalyticsEventBuffer
from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.i18n import _
from sparkth.lib.llm import (
    BaseChatProvider,
    LLMConfigInactiveError,
    LLMConfigModelNotSetError,
    LLMConfigNotFoundError,
    get_provider,
    small_model_for,
)
from sparkth.lib.log import get_logger
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.permissions import can
from sparkth.lib.permissions.scopes import USER, PermissionScopeObject
from sparkth.lib.plugins import PluginAccess, get_allowed_plugin_names
from sparkth.lib.rag import DocumentSections, SectionSelection, bind_readable_document_ids
from sparkth.lib.time_zone import bind_user_time_zone
from sparkth.plugins.compose.analytics import (
    ComposeAttachmentUnusable,
    ComposeConversationStarted,
    ComposeDocumentAttached,
    ComposeDocumentsSkipped,
    ComposeMessageSent,
    ComposeRagSearchCompleted,
    SearchResult,
    TurnFailureCause,
    record_tool_call,
    record_turn_failed,
    record_turn_served,
)
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution, ServedTurn
from sparkth.plugins.compose.constants import LLM_PROVIDER_API_ERRORS
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.conversation_title import extract_title_from_messages, schedule_title_generation
from sparkth.plugins.compose.detached import detach
from sparkth.plugins.compose.enums import PlannerModel
from sparkth.plugins.compose.exceptions import (
    AIKeyDeactivated,
    AIKeyHasNoModel,
    AIKeyNotFound,
    ConversationBusy,
    ProviderFailedTurn,
    TurnFailedUnexpectedly,
    UnusableAIKey,
)
from sparkth.plugins.compose.lib.hooks import Agent, enabled_agents
from sparkth.plugins.compose.llm import complete_turn
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.permissions import CONVERSATION_WRITE
from sparkth.plugins.compose.planner import ExistingPlan, PlannerSetup
from sparkth.plugins.compose.planner.types import NonStreamedReply
from sparkth.plugins.compose.routes.dependencies import TurnDependencies
from sparkth.plugins.compose.routes.utils import (
    get_agent_in_progress_or_none,
    get_approval_answer_or_none,
    get_approved_call_or_none,
    get_saved_value_or_none,
)
from sparkth.plugins.compose.routes.utils.live_turns import (
    claim_conversation,
    release_conversation,
)
from sparkth.plugins.compose.routes.utils.message_assembly import assemble_provider_messages
from sparkth.plugins.compose.routes.utils.stream_processor import (
    ComposeStreamProcessor,
    streaming_error_message,
)
from sparkth.plugins.compose.schemas import (
    ChatMessage,
    ConversationTurnRequest,
    ConversationTurnResponse,
)
from sparkth.plugins.compose.uploaded_files import update_file_context

logger = get_logger(__name__)


def _unusable_document_status(document: Document) -> Literal["queued", "processing", "failed"]:
    """Why this turn could not read an attached document."""
    match document.status:
        case DocumentStatus.QUEUED:
            return "queued"
        case DocumentStatus.PROCESSING:
            return "processing"
        case DocumentStatus.FAILED:
            return "failed"
        case DocumentStatus.READY:
            logger.warning("READY document %s listed unusable; is_deleted=%s", document.id, document.is_deleted)
            return "failed"
        case _ as unhandled:
            assert_never(unhandled)


@dataclass(frozen=True)
class _Turn:
    """What the steps of a turn share once its conversation exists.

    Attributes:
        request: The turn's messages, files, documents and model settings.
        dependencies: The caller, the stores and the settings the turn runs with.
        owner_id: The id of the user who owns the conversation.
        conversation: The conversation the turn goes into.
        provider_name: The AI provider that runs the turn.
        model: The model that answers the turn.
        api_key: The caller's decrypted key for the provider.
        attribution: What the turn's analytics events share.
    """

    request: ConversationTurnRequest
    dependencies: TurnDependencies
    owner_id: int
    conversation: Conversation
    provider_name: str
    model: str
    api_key: str
    attribution: AnalyticsAttribution

    @property
    def user_id(self) -> int:
        """Return the id of the user who sends the turn.

        Returns:
            The caller's id.
        """
        return cast(int, self.dependencies.current_user.id)

    @property
    def conversation_id(self) -> int:
        """Return the row id of the conversation the turn goes into.

        Returns:
            The conversation's row id.
        """
        return cast(int, self.conversation.id)


async def _get_attachable_document_ids(
    document_ids: list[int] | None,
    conversation_uuid: UUID | None,
    owner_id: int,
    current_user: User,
    session: AsyncSession,
) -> list[int]:
    """Return the document ids a turn may attach to its conversation.

    Never refuses the turn: a caller without write access at the owner's user scope attaches nothing.

    Args:
        document_ids: The document ids the turn names.
        conversation_uuid: The conversation the turn goes into, or None when it starts one.
        owner_id: The id of the user who owns the conversation.
        current_user: The user sending the turn.
        session: The database session the permission is read through.

    Returns:
        The named ids when the caller holds write access at the owner's user scope, otherwise an empty list.
    """
    if not document_ids:
        return []
    owner_scope_path = PermissionScopeObject(USER, str(owner_id)).path
    if await can(current_user, CONVERSATION_WRITE, USER, owner_scope_path, session):
        return document_ids
    logger.warning(
        "Dropped %d document(s) from a turn by user %s: no write access at the scope of conversation owner %s "
        "(conversation %s)",
        len(document_ids),
        current_user.id,
        owner_id,
        conversation_uuid,
    )
    return []


async def _get_usable_llm_config(
    request: ConversationTurnRequest, dependencies: TurnDependencies
) -> tuple[LLMConfig, str]:
    """Return the AI key's config and its decrypted key, or raise when the key cannot run the turn.

    Args:
        request: The turn's request, which names the AI key.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The config and the decrypted API key.

    Raises:
        AIKeyNotFound: The caller has no AI key with the id the request names.
        AIKeyHasNoModel: The AI key the request names has no model set.
        AIKeyDeactivated: The AI key the request names is deactivated.
    """
    # One exception and one thing the user can do about it, per reason.
    try:
        return await dependencies.llm_service.resolve(
            session=dependencies.session,
            user_id=cast(int, dependencies.current_user.id),
            config_id=request.llm_config_id,
        )
    except LLMConfigNotFoundError as exc:
        raise AIKeyNotFound(
            _("No AI Key found for the current user. Please configure an AI key in your chat plugin settings.")
        ) from exc
    except LLMConfigModelNotSetError as exc:
        raise AIKeyHasNoModel(
            _("The selected AI key has no model configured. Go to AI Keys to set a model before chatting.")
        ) from exc
    except LLMConfigInactiveError as exc:
        raise AIKeyDeactivated(
            _(
                "The selected AI key is deactivated. Go to AI Keys to reactivate it, "
                "or choose a different one in chat settings."
            )
        ) from exc


async def _open_turn(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    owner_id: int,
    llm_config: LLMConfig,
    api_key: str,
    dependencies: TurnDependencies,
) -> _Turn:
    """Find or start the conversation the turn goes into and return the turn's data.

    A conversation started here also has its title queued and its started event recorded.

    Args:
        request: The turn's request.
        conversation_uuid: The conversation the turn goes into, or None to start one.
        owner_id: The id of the user who owns the conversation, or will own the one started.
        llm_config: The AI key's config.
        api_key: The decrypted API key.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The data the rest of the turn's steps share.

    Raises:
        ConversationNotFound: No conversation has the given uuid.
    """
    user_id = cast(int, dependencies.current_user.id)
    provider_name = llm_config.provider
    model = request.model_override or llm_config.model
    conversation, conversation_was_created = await dependencies.service.get_or_create_conversation(
        dependencies.session,
        conversation_uuid=conversation_uuid,
        user_id=owner_id,
        llm_config_id=request.llm_config_id,
        provider=provider_name,
        model=model,
        title=extract_title_from_messages(request.messages, max_length=dependencies.config.title_max_length),
    )
    turn = _Turn(
        request=request,
        dependencies=dependencies,
        owner_id=owner_id,
        conversation=conversation,
        provider_name=provider_name,
        model=model,
        api_key=api_key,
        attribution=AnalyticsAttribution(
            conversation_id=str(conversation.uuid),
            provider=provider_name,
            model=model,
            actor_id=str(user_id),
        ),
    )
    if conversation_was_created:
        _schedule_new_conversation_tasks(turn)
    return turn


def _schedule_new_conversation_tasks(turn: _Turn) -> None:
    """Schedule the generation of a new conversation's title and record its started event.

    Args:
        turn: The data of the turn that started the conversation.
    """
    schedule_title_generation(
        turn.dependencies.background_tasks,
        turn.dependencies.service,
        conversation_id=turn.conversation_id,
        user_id=turn.owner_id,
        messages=turn.request.messages,
        provider_name=turn.provider_name,
        api_key=turn.api_key,
        model=turn.model,
        config=turn.dependencies.config,
    )
    turn.dependencies.event_buffer.add(
        ComposeConversationStarted(
            actor_id=turn.attribution.actor_id,
            conversation_id=turn.attribution.conversation_id,
            provider=turn.attribution.provider,
            model=turn.attribution.model,
        )
    )


async def _attach_requested_documents(turn: _Turn, attachable_document_ids: list[int]) -> None:
    """Attach the documents the request names to the conversation and record what happened to them.

    Args:
        turn: The turn's data.
        attachable_document_ids: The ids of the requested documents the caller may attach.
    """
    request = turn.request
    if request.document_ids and not attachable_document_ids:
        # The caller may not add documents here, so all of them are dropped and the turn runs without them.
        turn.dependencies.event_buffer.add(
            ComposeDocumentsSkipped(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                requested_count=len(set(request.document_ids)),
                skipped_count=len(set(request.document_ids)),
            )
        )
    if not attachable_document_ids:
        return
    attached = await turn.dependencies.service.attach_owned_documents(
        turn.dependencies.session, turn.conversation_id, attachable_document_ids, turn.owner_id
    )
    for attachment in attached.created:
        turn.dependencies.event_buffer.add(
            ComposeDocumentAttached(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                document_id=attachment.document_id,
                source="turn_request",
            )
        )
    if attached.skipped_count:
        # The instructor named documents that were dropped and the reply says nothing
        # about it, so this is the only record that their turn was not what they asked
        # for.
        turn.dependencies.event_buffer.add(
            ComposeDocumentsSkipped(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                requested_count=attached.requested_count,
                skipped_count=attached.skipped_count,
            )
        )


async def _store_incoming_turn(turn: _Turn) -> FileContext:
    """Keep the request's files and store its messages in the conversation.

    Args:
        turn: The turn's data.

    Returns:
        The conversation's uploaded files, cut to their token cap.

    Raises:
        UploadedFilesTooLarge: The turn's files take the conversation over the size it may keep.
    """
    # Before the turn is stored, so the typed turn of a request refused for its files isn't saved.
    file_context = await update_file_context(turn.conversation.uuid, turn.request.files)
    incoming_messages = await turn.dependencies.service.add_incoming_messages(
        turn.dependencies.session, turn.conversation_id, turn.request.messages
    )
    # Not the request's buffer, which is dropped when the turn fails. A failed turn still counts its message.
    event_buffer = AnalyticsEventBuffer()
    for stored in incoming_messages:
        # Instructor turns only: an assistant turn in the request is history the client
        # replayed, and assistant output is counted by compose.turn_served instead.
        if stored.role != "user":
            continue
        event_buffer.add(
            ComposeMessageSent(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                provider=turn.attribution.provider,
                model=turn.attribution.model,
                message_length=len(stored.content),
                has_attachment=bool(turn.request.files),
            )
        )
    detach(event_buffer.flush())
    return file_context


async def _list_attached_documents(turn: _Turn) -> list[Document]:
    """Return the documents attached to the conversation, ready or not but not deleted.

    Document retrieval is bound to these documents, and the ones that cannot be read have their analytics recorded.

    Args:
        turn: The turn's data.

    Returns:
        The attached documents, for the planner and its agents.
    """
    # Listed for the planner and its agents, which read the ones a message needs.
    conversation_documents = await turn.dependencies.service.list_conversation_attachments(
        session=turn.dependencies.session, conversation_id=turn.conversation_id
    )
    attached_documents = [
        *conversation_documents.ready,
        *(document for document in conversation_documents.unusable if not document.is_deleted),
    ]
    # Document retrieval reads only the documents attached to this conversation.
    bind_readable_document_ids(cast(int, document.id) for document in attached_documents)
    for unusable in conversation_documents.unusable:
        # Attached as far as the instructor is concerned, but not ingestible, so this
        # turn runs as though it were not there.
        turn.dependencies.event_buffer.add(
            ComposeAttachmentUnusable(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                document_id=cast(int, unusable.id),
                status=_unusable_document_status(unusable),
            )
        )
    return attached_documents


async def _create_planner_setup(
    turn: _Turn, agents: list[Agent], conversation_messages: list[Message], file_context: FileContext
) -> PlannerSetup:
    """Create the planner's inputs for the turn.

    The document sections saved with the latest reply are fetched again, so only the sections of a document
    the turn may still read are in the context.

    Args:
        turn: The turn's data.
        agents: The agents the planner can hand the message to.
        conversation_messages: The conversation's saved messages, which may carry a plan to continue and
            the document sections in the context.
        file_context: The conversation's uploaded files, pruned to their token cap.

    Returns:
        The planner's inputs.

        - ``agents``: The agents.
        - ``planner_llm``: The model the planner runs on.
        - ``existing_plan``: The plan to continue, if any.
        - ``context``: The turn's context.
        - ``agent_in_progress``: The agent working on a step in progress, if any.
        - ``approved_call``: The call of that agent the author approved, if any.
        - ``approval_answer``: How the author's message answered the question about a proposed call, if any.
    """
    # The planner picks who answers. The small model is quicker and cheaper; the reply's model follows the
    # planner's rules more closely.
    planner_model = (
        small_model_for(turn.provider_name)
        if turn.dependencies.config.planner_model == PlannerModel.SMALL
        else turn.model
    )
    planner_llm = get_provider(turn.provider_name, turn.api_key, planner_model, temperature=0).create_llm()
    context = Context(files=file_context)
    saved_documents = get_saved_value_or_none(
        conversation_messages, "context_documents", TypeAdapter(list[DocumentSections])
    )
    if saved_documents is not None:
        await context.documents.add_selected_sections(SectionSelection(documents=saved_documents))
    existing_plan = get_saved_value_or_none(conversation_messages, "plan", TypeAdapter(ExistingPlan))
    agent_in_progress = get_agent_in_progress_or_none(conversation_messages, agents)
    author_message = turn.request.messages[-1].content
    # Only the agent that proposed the call can run it, so the call cannot be approved once that agent is gone.
    is_approval_possible = agent_in_progress is not None and isinstance(author_message, str)
    approved_call = (
        get_approved_call_or_none(conversation_messages, cast(str, author_message)) if is_approval_possible else None
    )
    # A message that is not plain text is neither the Confirm nor the Cancel choice.
    answer_text = author_message if isinstance(author_message, str) else ""
    return PlannerSetup(
        agents,
        planner_llm,
        existing_plan,
        context,
        agent_in_progress,
        approved_call,
        get_approval_answer_or_none(conversation_messages, answer_text, approved_call),
    )


def _build_stream_processor(
    turn: _Turn,
    provider: BaseChatProvider,
    messages: list[dict[str, Any]],
    planner_setup: PlannerSetup,
) -> ComposeStreamProcessor:
    """Return the processor that streams the turn's reply.

    Args:
        turn: The turn's data.
        provider: The chat provider that answers.
        messages: The messages the provider is sent.
        planner_setup: The planner's inputs.

    Returns:
        The processor, which stores the reply and records its analytics once the stream ends.
    """
    # A turn is stoppable only if the caller named it; scripts and the MCP surface do not.
    # The stream task registers and releases it, so a request that never gets that far
    # leaves the registry untouched.
    turn_key = str(turn.request.turn_id) if turn.request.turn_id else None
    return ComposeStreamProcessor(
        provider,
        messages,
        turn.conversation,
        turn.dependencies.service,
        user_id=turn.user_id,
        analytics=turn.attribution,
        turn_id=turn_key,
        max_tool_executions=turn.dependencies.config.max_tool_executions,
        planner_setup=planner_setup,
    )


async def _complete_reply(
    turn: _Turn,
    provider: BaseChatProvider,
    messages: list[dict[str, Any]],
    planner_setup: PlannerSetup,
) -> ConversationTurnResponse:
    """Run the turn to its end, store the reply and return it.

    Args:
        turn: The turn's data.
        provider: The chat provider that answers.
        messages: The messages the provider is sent.
        planner_setup: The planner's inputs.

    Returns:
        The whole reply.
    """
    # Not the buffer of the request, which is dropped when the turn fails.
    # A failed turn still counts the tools that ran.
    tool_event_buffer = AnalyticsEventBuffer()
    try:
        reply = await complete_turn(
            messages,
            provider,
            turn.dependencies.config.max_tool_executions,
            planner_setup=replace(
                planner_setup, on_tool_finished=partial(record_tool_call, tool_event_buffer, turn.attribution)
            ),
        )
    finally:
        detach(tool_event_buffer.flush())

    pruned_file_usages = planner_setup.context.files.pruned_file_usages
    if pruned_file_usages:
        reply.metadata["pruned_file_usages"] = [asdict(usage) for usage in pruned_file_usages]
    context_documents = planner_setup.context.documents.get_context_documents()
    if context_documents:
        reply.metadata["context_documents"] = [document.model_dump() for document in context_documents]
    tokens_used = reply.metadata.get("usage_metadata", {}).get("total_tokens")

    await turn.dependencies.service.add_message(
        session=turn.dependencies.session,
        conversation_id=turn.conversation_id,
        role="assistant",
        content=reply.content,
        tokens_used=tokens_used,
        metadata=reply.metadata,
    )
    _record_turn_served_analytics(turn, reply, planner_setup)

    return ConversationTurnResponse(
        message=ChatMessage(
            role="assistant",
            content=reply.content,
        ),
        conversation_id=turn.conversation.uuid,
        model=turn.model,
        provider=turn.provider_name,
        tokens_used=tokens_used,
        tool_calls=None,
        metadata=reply.metadata,
    )


def _record_turn_served_analytics(turn: _Turn, reply: NonStreamedReply, planner_setup: PlannerSetup) -> None:
    """Record the analytics of a reply that was not streamed.

    Args:
        turn: The turn's data.
        reply: What the turn returned.
        planner_setup: What the turn's planner and agents were built from.
    """
    record_turn_served(
        turn.dependencies.event_buffer,
        turn.attribution,
        ServedTurn(
            tool_call_count=len(reply.tool_executions),
            rag_used=bool(reply.section_selections),
            routing=reply.routing,
            agents=reply.agents,
            routed_to_agent_in_progress=planner_setup.agent_in_progress is not None,
            returned_to_planner=reply.returned_to_planner,
            call_proposed="agent_proposed_call" in reply.metadata,
            approval_answer=planner_setup.approval_answer,
        ),
    )
    for section_selection in reply.section_selections:
        # A selection that names no document searched nothing.
        if not section_selection.documents:
            continue
        chunks_found = sum(len(document.sections) for document in section_selection.documents)
        turn.dependencies.event_buffer.add(
            ComposeRagSearchCompleted(
                actor_id=turn.attribution.actor_id,
                conversation_id=turn.attribution.conversation_id,
                provider=turn.attribution.provider,
                result=SearchResult.EMPTY if chunks_found == 0 else SearchResult.FOUND,
                chunks_found=chunks_found,
                document_count=len(section_selection.documents),
                streamed=False,
            )
        )


async def _record_unusable_key_failure(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    dependencies: TurnDependencies,
    failure: UnusableAIKey,
) -> None:
    """Log an unusable AI key, keep its message in the conversation and count it as a failed turn.

    Args:
        request: The turn's request, which names the AI key.
        conversation_uuid: The conversation the error message is stored in, or None when there is none yet.
        dependencies: The caller, the stores and the settings the turn runs with.
        failure: Why the AI key cannot run the turn.
    """
    user_id = cast(int, dependencies.current_user.id)
    logger.warning(
        "LLMConfig %s unusable for user %s: %s: %s",
        request.llm_config_id,
        user_id,
        type(failure).__name__,
        failure.__cause__,
    )
    await dependencies.service.record_error_message(dependencies.session, conversation_uuid, str(failure))
    detach(
        record_turn_failed(
            conversation_id=str(conversation_uuid) if conversation_uuid else None,
            provider=None,
            model=None,
            cause=TurnFailureCause.LLM_CONFIG_UNUSABLE,
            streamed=request.stream,
            actor_id=str(user_id),
        )
    )


async def _record_provider_failure(turn: _Turn, exc: Exception) -> str:
    """Log a provider failure, keep its message in the conversation and count it as a failed turn.

    Args:
        turn: The turn's data.
        exc: The error the provider raised.

    Returns:
        The sentence the user is shown.
    """
    # The provider failing the turn: the user is told, and the conversation keeps the message
    # so a reload still shows what happened.
    detail = streaming_error_message(exc)
    logger.error("Conversation %s failed on %s: %s", turn.conversation_id, type(exc).__name__, exc)
    await turn.dependencies.service.add_message(
        session=turn.dependencies.session,
        conversation_id=turn.conversation_id,
        role="assistant",
        content=detail,
        is_error=True,
    )
    detach(
        record_turn_failed(
            conversation_id=str(turn.conversation.uuid),
            provider=turn.provider_name,
            model=turn.model,
            cause=TurnFailureCause.PROVIDER_API_ERROR,
            streamed=turn.request.stream,
            actor_id=str(turn.user_id),
        )
    )
    return detail


def _record_unexpected_failure(turn: _Turn, exc: Exception) -> None:
    """Log a failure that is neither the AI key nor the provider and count it as a failed turn.

    Args:
        turn: The turn's data.
        exc: The error that failed the turn.
    """
    logger.error("Conversation %s failed unexpectedly on %s: %s", turn.conversation_id, type(exc).__name__, exc)
    detach(
        record_turn_failed(
            conversation_id=str(turn.conversation.uuid),
            provider=turn.provider_name,
            model=turn.model,
            cause=TurnFailureCause.UNEXPECTED,
            streamed=turn.request.stream,
            actor_id=str(turn.user_id),
        )
    )


async def run_turn(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    owner_id: int,
    dependencies: TurnDependencies,
) -> ConversationTurnResponse | StreamingResponse:
    """Run one turn of a conversation and return its reply.

    The caller's AI key and plugins run the turn. The conversation and what the turn stores belong to its owner.
    The time zone the request names is bound for the tools the turn runs.

    Args:
        request: The turn's messages, files, documents, time zone and model settings.
        conversation_uuid: The conversation the turn goes into, or None to start one.
        owner_id: The id of the user who owns the conversation, or will own the one started.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The whole reply, or an event stream of it when the request asks for one.

    Raises:
        AIKeyNotFound: The caller has no AI key with the id the request names.
        AIKeyHasNoModel: The AI key the request names has no model set.
        AIKeyDeactivated: The AI key the request names is deactivated.
        ProviderFailedTurn: The AI provider failed the turn.
        TurnFailedUnexpectedly: The turn failed for a reason that is neither the AI key nor the provider.
        ConversationBusy: A reply is still being generated in the conversation.
        ConversationNotFound: No conversation has the given uuid.
        UploadedFilesTooLarge: The turn's files take the conversation over the size it may keep.
    """
    bind_user_time_zone(request.time_zone)
    attachable_document_ids = await _get_attachable_document_ids(
        request.document_ids, conversation_uuid, owner_id, dependencies.current_user, dependencies.session
    )
    try:
        llm_config, api_key = await _get_usable_llm_config(request, dependencies)
    except UnusableAIKey as failure:
        await _record_unusable_key_failure(request, conversation_uuid, dependencies, failure)
        raise
    allowed_plugins = await get_allowed_plugin_names(dependencies.current_user, dependencies.session)
    access = PluginAccess(
        frozenset(dependencies.disabled_plugins), None if allowed_plugins is None else frozenset(allowed_plugins)
    )
    agents = enabled_agents(access)
    turn = await _open_turn(request, conversation_uuid, owner_id, llm_config, api_key, dependencies)
    # Queued after the title task, so the title does not wait on the analytics database.
    dependencies.background_tasks.add_task(dependencies.event_buffer.flush)

    if not claim_conversation(str(turn.conversation.uuid)):
        raise ConversationBusy(_("A reply is still being generated in this conversation. Wait for it to finish."))
    # A streamed turn frees the conversation itself, when its stream task ends.
    stream_owns_claim = False
    try:
        await _attach_requested_documents(turn, attachable_document_ids)
        file_context = await _store_incoming_turn(turn)
        conversation_messages = await dependencies.service.get_conversation_messages(
            session=dependencies.session, conversation_id=turn.conversation_id
        )
        attached_documents = await _list_attached_documents(turn)
        provider = get_provider(
            provider_name=turn.provider_name,
            api_key=turn.api_key,
            model=turn.model,
            temperature=request.temperature,
        )
        messages = assemble_provider_messages(request, conversation_messages, attached_documents)
        planner_setup = await _create_planner_setup(turn, agents, conversation_messages, file_context)

        if request.stream:
            processor = _build_stream_processor(turn, provider, messages, planner_setup)
            stream_owns_claim = True
            return StreamingResponse(
                # The stream task outlives this response — it writes its analytics after the
                # SSE sentinel — so the holder keeps it referenced until it finishes.
                processor.stream(),
                media_type="text/event-stream",
            )
        return await _complete_reply(turn, provider, messages, planner_setup)

    except LLM_PROVIDER_API_ERRORS as exc:
        detail = await _record_provider_failure(turn, exc)
        raise ProviderFailedTurn(detail) from exc
    except (ValueError, RuntimeError, ValidationError, LangChainException) as exc:
        _record_unexpected_failure(turn, exc)
        raise TurnFailedUnexpectedly(_("The reply could not be generated. Please try again.")) from exc
    finally:
        if not stream_owns_claim:
            release_conversation(str(turn.conversation.uuid))
