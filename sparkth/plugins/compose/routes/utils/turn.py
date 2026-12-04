from datetime import datetime, timezone
from typing import Literal, assert_never, cast
from uuid import UUID

from fastapi.responses import StreamingResponse
from langchain_core.exceptions import LangChainException
from pydantic import ValidationError

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.i18n import _
from sparkth.lib.llm import (
    LLMConfigInactiveError,
    LLMConfigModelNotSetError,
    LLMConfigNotFoundError,
    get_provider,
    small_model_for,
)
from sparkth.lib.log import get_logger
from sparkth.lib.permissions import PLUGIN_USE, get_accessible_scope_object_ids
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.plugins.compose.analytics import (
    ComposeAttachmentAnalytics,
    ComposeTurnAnalytics,
    TurnFailureCause,
    executed_tools_from,
    record_turn_failed,
)
from sparkth.plugins.compose.constants import LLM_PROVIDER_API_ERRORS
from sparkth.plugins.compose.conversation_title import extract_title_from_messages, schedule_title_generation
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
from sparkth.plugins.compose.lib.hooks import enabled_agents
from sparkth.plugins.compose.llm import complete_turn
from sparkth.plugins.compose.planner import PlannerSetup
from sparkth.plugins.compose.routes.dependencies import TurnDependencies, get_attachable_document_ids
from sparkth.plugins.compose.routes.utils import get_existing_plan_or_none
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
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
)
from sparkth.plugins.compose.uploaded_files import add_uploaded_files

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


async def run_turn(
    request: ChatCompletionRequest,
    conversation_uuid: UUID | None,
    owner_id: int,
    dependencies: TurnDependencies,
) -> ChatCompletionResponse | StreamingResponse:
    """Run one turn of a conversation and return its reply.

    The caller's AI key and plugins run the turn. The conversation and what the turn stores belong to its owner.

    Args:
        request: The turn's messages, files, documents and model settings.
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
    user_id: int = cast(int, dependencies.current_user.id)
    attachable_document_ids = await get_attachable_document_ids(
        request.document_ids, owner_id, dependencies.current_user, dependencies.session
    )
    try:
        llm_config, api_key = await dependencies.llm_service.resolve(
            session=dependencies.session,
            user_id=user_id,
            config_id=request.llm_config_id,
        )
    except (LLMConfigNotFoundError, LLMConfigModelNotSetError, LLMConfigInactiveError) as exc:
        # One exception and one thing the user can do about it, per reason. The logging, the stored
        # error and the analytics below are shared.
        failure: UnusableAIKey
        if isinstance(exc, LLMConfigNotFoundError):
            failure = AIKeyNotFound(
                _("No AI Key found for the current user. Please configure an AI key in your chat plugin settings.")
            )
        elif isinstance(exc, LLMConfigModelNotSetError):
            failure = AIKeyHasNoModel(
                _("The selected AI key has no model configured. Go to AI Keys to set a model before chatting.")
            )
        else:
            failure = AIKeyDeactivated(
                _(
                    "The selected AI key is deactivated. Go to AI Keys to reactivate it, "
                    "or choose a different one in chat settings."
                )
            )
        logger.warning(
            "LLMConfig %s unusable for user %s: %s: %s", request.llm_config_id, user_id, type(exc).__name__, exc
        )
        await dependencies.service.record_error_message(dependencies.session, conversation_uuid, str(failure))
        record_turn_failed(
            conversation_id=str(conversation_uuid) if conversation_uuid else None,
            provider=None,
            model=None,
            cause=TurnFailureCause.LLM_CONFIG_UNUSABLE,
            streamed=request.stream,
            actor_id=str(user_id),
        )
        raise failure from exc

    provider_name = llm_config.provider
    model = request.model_override or llm_config.model
    allowed_plugins = await get_accessible_scope_object_ids(
        dependencies.current_user, PLUGIN_USE, PLUGIN, dependencies.session
    )
    agents = enabled_agents(dependencies.disabled_plugins, allowed_plugins)

    conversation, conversation_was_created = await dependencies.service.get_or_create_conversation(
        dependencies.session,
        conversation_uuid=conversation_uuid,
        user_id=owner_id,
        llm_config_id=request.llm_config_id,
        provider=provider_name,
        model=model,
        title=extract_title_from_messages(request.messages, max_length=dependencies.config.title_max_length),
    )
    conversation_id = cast(int, conversation.id)
    turn_analytics = ComposeTurnAnalytics(
        background_tasks=dependencies.background_tasks,
        conversation_id=str(conversation.uuid),
        provider=provider_name,
        model=model,
        actor_id=str(user_id),
    )
    attachment_analytics = ComposeAttachmentAnalytics(
        background_tasks=dependencies.background_tasks,
        conversation_id=str(conversation.uuid),
        actor_id=str(user_id),
    )
    if conversation_was_created:
        schedule_title_generation(
            dependencies.background_tasks,
            dependencies.service,
            conversation_id=conversation_id,
            user_id=owner_id,
            messages=request.messages,
            provider_name=provider_name,
            api_key=api_key,
            model=model,
            config=dependencies.config,
        )
        # Queued after the title task, not before. Starlette runs the background queue as a
        # plain sequential loop with no per-task isolation, and analytics emits propagate
        # their failures by design, so an emit queued first would let an analytics outage
        # silently cost the conversation its title. Keep analytics last in this queue.
        # Timed by the row, not by this call: this task runs only after the response has
        # completed, which for a streamed turn is after the whole stream.
        turn_analytics.schedule_conversation_started(occurred_at=conversation.created_at)

    if not claim_conversation(str(conversation.uuid)):
        raise ConversationBusy(_("A reply is still being generated in this conversation. Wait for it to finish."))
    # A streamed turn frees the conversation itself, when its stream task ends.
    stream_owns_claim = False
    try:
        if request.document_ids and not attachable_document_ids:
            # The caller may not add documents here, so all of them are dropped and the turn runs without them.
            attachment_analytics.schedule_documents_skipped(
                requested_count=len(set(request.document_ids)),
                skipped_count=len(set(request.document_ids)),
                occurred_at=datetime.now(timezone.utc),
            )
        if attachable_document_ids:
            attached = await dependencies.service.attach_owned_documents(
                dependencies.session, conversation_id, attachable_document_ids, owner_id
            )
            for attachment in attached.created:
                attachment_analytics.schedule_document_attached(
                    document_id=attachment.document_id,
                    source="completion_request",
                    occurred_at=attachment.attached_at,
                )
            if attached.skipped_count:
                # The instructor named documents that were dropped and the reply says nothing
                # about it, so this is the only record that their turn was not what they asked
                # for. Nothing records the moment, so it is stamped here.
                attachment_analytics.schedule_documents_skipped(
                    requested_count=attached.requested_count,
                    skipped_count=attached.skipped_count,
                    occurred_at=datetime.now(timezone.utc),
                )
        # Before the turn is stored, so the typed turn of a request refused for its files isn't saved.
        uploaded_files = await add_uploaded_files(conversation.uuid, request.files)
        incoming_messages = await dependencies.service.add_incoming_messages(
            dependencies.session, conversation_id, request.messages
        )
        for stored in incoming_messages:
            # Instructor turns only: an assistant turn in the request is history the client
            # replayed, and assistant output is counted by compose.completion_served instead.
            if stored.role != "user":
                continue
            turn_analytics.schedule_message_sent(
                message_length=len(stored.content),
                has_attachment=bool(request.files),
                occurred_at=stored.created_at,
            )

        conversation_messages = await dependencies.service.get_conversation_messages(
            session=dependencies.session, conversation_id=conversation_id
        )

        # Listed for the planner and its agents, which read the ones a message needs.
        conversation_documents = await dependencies.service.list_conversation_attachments(
            session=dependencies.session, conversation_id=conversation_id
        )
        attached_documents = [
            *conversation_documents.ready,
            *(document for document in conversation_documents.unusable if not document.is_deleted),
        ]
        # Document retrieval reads only the documents attached to this conversation.
        bind_readable_document_ids(cast(int, document.id) for document in attached_documents)
        for unusable in conversation_documents.unusable:
            # Attached as far as the instructor is concerned, but not ingestible, so this
            # turn runs as though it were not there. Stamped here: nothing records the
            # moment a document was passed over.
            attachment_analytics.schedule_attachment_unusable(
                document_id=cast(int, unusable.id),
                status=_unusable_document_status(unusable),
                occurred_at=datetime.now(timezone.utc),
            )

        provider = get_provider(
            provider_name=provider_name,
            api_key=api_key,
            model=model,
            temperature=request.temperature,
        )
        # The planner picks who answers. The small model is quicker and cheaper; the reply's model follows the
        # planner's rules more closely.
        planner_model = (
            small_model_for(provider_name) if dependencies.config.planner_model == PlannerModel.SMALL else model
        )
        planner_llm = get_provider(provider_name, api_key, planner_model, temperature=0).create_llm()

        messages = assemble_provider_messages(request, conversation_messages, uploaded_files, attached_documents)

        planner_setup = PlannerSetup(agents, planner_llm, get_existing_plan_or_none(conversation_messages))

        if request.stream:
            # A turn is stoppable only if the caller named it; scripts and the MCP surface do not.
            # The stream task registers and releases it, so a request that never gets that far
            # leaves the registry untouched.
            turn_key = str(request.turn_id) if request.turn_id else None
            processor = ComposeStreamProcessor(
                provider,
                messages,
                conversation,
                dependencies.service,
                user_id=user_id,
                analytics=turn_analytics.attribution,
                turn_id=turn_key,
                max_tool_executions=dependencies.config.max_tool_executions,
                planner_setup=planner_setup,
            )
            stream_owns_claim = True
            return StreamingResponse(
                # The stream task outlives this response — it writes its analytics after the
                # SSE sentinel — so the holder keeps it referenced until it finishes.
                processor.stream(),
                media_type="text/event-stream",
            )
        else:
            response = await complete_turn(
                messages,
                provider,
                dependencies.config.max_tool_executions,
                planner_setup=planner_setup,
            )

            tokens_used = response.get("metadata", {}).get("usage_metadata", {}).get("total_tokens")
            tool_calls = response.get("tool_calls")

            assistant_message = await dependencies.service.add_message(
                session=dependencies.session,
                conversation_id=conversation_id,
                role="assistant",
                content=response["content"],
                tokens_used=tokens_used,
                metadata=response.get("metadata"),
            )

            # Executions live under metadata: response["tool_calls"] is always None, so reading
            # it would count zero forever.
            response_metadata = response.get("metadata") or {}
            executions = response_metadata.get("tool_executions") or []
            turn_analytics.schedule_completion(
                rag_used=bool(response.get("section_selections")),
                streamed=False,
                executed_tools=executed_tools_from(executions),
                occurred_at=assistant_message.created_at,
                routing=response["routing"],
                agents=response_metadata.get("agents") or [],
            )
            # Nothing records when a step's search returned; the reply's is the nearest moment.
            for section_selection in response.get("section_selections") or []:
                turn_analytics.schedule_rag_search_completed(
                    chunks_found=sum(len(document.sections) for document in section_selection.documents),
                    document_count=len(section_selection.documents),
                    occurred_at=assistant_message.created_at,
                )

            return ChatCompletionResponse(
                message=ChatMessage(
                    role="assistant",
                    content=response["content"],
                ),
                conversation_id=conversation.uuid,
                model=model,
                provider=provider_name,
                tokens_used=tokens_used,
                tool_calls=tool_calls,
                metadata=response.get("metadata", {}),
            )

    except LLM_PROVIDER_API_ERRORS as exc:
        # The provider failing the turn: the user is told, and the conversation keeps the message
        # so a reload still shows what happened.
        detail = streaming_error_message(exc)
        logger.error("Conversation %s failed on %s: %s", conversation_id, type(exc).__name__, exc)
        await dependencies.service.add_message(
            session=dependencies.session,
            conversation_id=conversation_id,
            role="assistant",
            content=detail,
            is_error=True,
        )
        record_turn_failed(
            conversation_id=str(conversation.uuid),
            provider=provider_name,
            model=model,
            cause=TurnFailureCause.PROVIDER_API_ERROR,
            streamed=request.stream,
            actor_id=str(user_id),
        )
        raise ProviderFailedTurn(detail) from exc
    except (ValueError, RuntimeError, ValidationError, LangChainException) as e:
        logger.error("Chat completion failed: %s", e)
        record_turn_failed(
            conversation_id=str(conversation.uuid),
            provider=provider_name,
            model=model,
            cause=TurnFailureCause.UNEXPECTED,
            streamed=request.stream,
            actor_id=str(user_id),
        )
        raise TurnFailedUnexpectedly(_("Chat completion failed")) from e
    finally:
        if not stream_owns_claim:
            release_conversation(str(conversation.uuid))
