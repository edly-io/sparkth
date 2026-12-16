from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, assert_never, cast
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from langchain_core.exceptions import LangChainException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel.ext.asyncio.session import AsyncSession
from uuid6 import uuid7

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.i18n import _
from sparkth.lib.llm import (
    BaseChatProvider,
    LLMConfigInactiveError,
    LLMConfigModelNotSetError,
    LLMConfigNotFoundError,
    LLMServiceConfigUnavailableError,
    get_provider,
    small_model_for,
)
from sparkth.lib.log import get_logger
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.permissions import PLUGIN_USE, can, get_accessible_scope_object_ids
from sparkth.lib.permissions.scopes import PLUGIN, USER, PermissionScopeObject
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.plugins.compose.analytics import (
    ComposeAttachmentAnalytics,
    ComposeTurnAnalytics,
    TurnFailureCause,
    executed_tools_from,
    record_turn_failed,
)
from sparkth.plugins.compose.constants import LLM_PROVIDER_API_ERRORS
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.conversation_title import extract_title_from_messages, schedule_title_generation
from sparkth.plugins.compose.enums import PlannerModel, TurnMode
from sparkth.plugins.compose.exceptions import (
    AIKeyDeactivated,
    AIKeyHasNoModel,
    AIKeyNotFound,
    ApprovedPlanGone,
    ConversationBusy,
    ProviderFailedTurn,
    SiteAIKeyUnavailable,
    SiteModelOverrideRefused,
    TurnFailedUnexpectedly,
    UnusableAIKey,
)
from sparkth.plugins.compose.lib.hooks import Agent, enabled_agents
from sparkth.plugins.compose.lib.studio import StudioTurn, StudioTurnGrant, bind_studio_turn
from sparkth.plugins.compose.llm import complete_turn
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.permissions import CONVERSATION_WRITE
from sparkth.plugins.compose.planner import PlannerSetup
from sparkth.plugins.compose.planner.types import PlanSnapshot
from sparkth.plugins.compose.routes.dependencies import TurnDependencies
from sparkth.plugins.compose.routes.utils import (
    get_agent_in_progress_or_none,
    get_existing_plan_or_none,
    get_plan_id_awaiting_approval_or_none,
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
from sparkth.plugins.compose.studio import (
    authorize_studio_turn,
    get_change_set_or_none,
    get_change_snapshots_or_none,
)
from sparkth.plugins.compose.types import StudioPlacement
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
        api_key: The decrypted key for the provider: the caller's own, or the site's for a turn sent from Studio.
        turn_analytics: Queues the turn's analytics events.
        attachment_analytics: Queues the turn's attachment events.
        studio_turn: Where in a course the author is and what the turn changed there, for a turn sent
            from an Open edX Studio page; ``None`` for any other turn.
        plan_id: The id a plan the turn shows can be approved with, for a turn that only shows its plan;
            ``None`` for a turn that runs.
        change_set_message_ids: The ids of the messages a turn that is not streamed stored its change set
            with. Empty until one is stored, and never holds more than one.
    """

    request: ConversationTurnRequest
    dependencies: TurnDependencies
    owner_id: int
    conversation: Conversation
    provider_name: str
    model: str
    api_key: str
    turn_analytics: ComposeTurnAnalytics
    attachment_analytics: ComposeAttachmentAnalytics
    studio_turn: StudioTurn | None = None
    plan_id: UUID | None = None
    change_set_message_ids: list[int] = field(default_factory=list)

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


async def _get_site_llm_config(
    request: ConversationTurnRequest, studio_grant: StudioTurnGrant, dependencies: TurnDependencies
) -> tuple[LLMConfig, str]:
    """Return the config and the decrypted key of the AI key a Studio session's site pays with.

    Args:
        request: The turn's request, which must leave the model to the site's key.
        studio_grant: What the Studio session grants the turn, which names the site's AI key.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The config and the decrypted API key.

    Raises:
        SiteModelOverrideRefused: The request names the model to run on.
        SiteAIKeyUnavailable: The site has no AI key set up, or its key cannot be used.
    """
    if request.model_override is not None:
        logger.warning("Refused a model override on the site key of Open edX site %s", studio_grant.site_id)
        raise SiteModelOverrideRefused(_("The model cannot be chosen for a turn that runs on the site's AI key."))
    unavailable = _("Compose has no AI key set up for this Open edX site. Ask your site administrator to set one up.")
    if studio_grant.ai_key is None:
        raise SiteAIKeyUnavailable(unavailable)
    try:
        return await dependencies.llm_service.resolve_service_config(
            dependencies.session, studio_grant.ai_key.owner_id, studio_grant.ai_key.config_id
        )
    except LLMServiceConfigUnavailableError as exc:
        raise SiteAIKeyUnavailable(unavailable) from exc


async def _get_usable_llm_config(
    request: ConversationTurnRequest, studio_grant: StudioTurnGrant | None, dependencies: TurnDependencies
) -> tuple[LLMConfig, str]:
    """Return the AI key's config and its decrypted key, or raise when the key cannot run the turn.

    A request that names a key runs on that key of the caller's. A request that names none runs
    on the site's key when it is sent from a Studio session, and is refused otherwise.

    Args:
        request: The turn's request, which may name the AI key.
        studio_grant: What the Studio session grants the turn, or ``None`` outside a Studio session.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The config and the decrypted API key.

    Raises:
        RequestValidationError: The request names no AI key and is not sent from a Studio session.
        SiteModelOverrideRefused: The request names no AI key and names the model to run on.
        SiteAIKeyUnavailable: The request names no AI key and its site has none that works.
        AIKeyNotFound: The caller has no AI key with the id the request names.
        AIKeyHasNoModel: The AI key the request names has no model set.
        AIKeyDeactivated: The AI key the request names is deactivated.
    """
    if request.llm_config_id is None:
        if studio_grant is None:
            # The same answer the field gave while it was required.
            missing = {"type": "missing", "loc": ("body", "llm_config_id"), "msg": "Field required"}
            raise RequestValidationError([{**missing, "input": request.model_dump(mode="json", exclude_unset=True)}])
        return await _get_site_llm_config(request, studio_grant, dependencies)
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


async def _get_llm_config_or_record_failure(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    studio_grant: StudioTurnGrant | None,
    dependencies: TurnDependencies,
) -> tuple[LLMConfig, str]:
    """Return the AI key's config and its decrypted key, recording the failure when the key cannot run the turn.

    Args:
        request: The turn's request, which may name the AI key.
        conversation_uuid: The conversation a failure's message is stored in, or None when there is none yet.
        studio_grant: What the Studio session grants the turn, or ``None`` outside a Studio session.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The config and the decrypted API key.

    Raises:
        RequestValidationError: The request names no AI key and is not sent from a Studio session.
        UnusableAIKey: The key the turn would run on cannot run it. Each cause is a subclass.
    """
    try:
        return await _get_usable_llm_config(request, studio_grant, dependencies)
    except UnusableAIKey as failure:
        await _record_unusable_key_failure(request, conversation_uuid, dependencies, failure)
        raise


async def _open_turn(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    owner_id: int,
    llm_config: LLMConfig,
    api_key: str,
    studio_grant: StudioTurnGrant | None,
    dependencies: TurnDependencies,
) -> _Turn:
    """Find or start the conversation the turn goes into and return the turn's data.

    A conversation started here also has its title and its started event queued. A turn sent from
    a Studio session records on the conversation where in Studio it was sent from.

    Args:
        request: The turn's request.
        conversation_uuid: The conversation the turn goes into, or None to start one.
        owner_id: The id of the user who owns the conversation, or will own the one started.
        llm_config: The AI key's config.
        api_key: The decrypted API key.
        studio_grant: What the Studio session grants the turn, or ``None`` outside a Studio session.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The data the rest of the turn's steps share.

    Raises:
        ConversationNotFound: No conversation has the given uuid.
        StudioContextRefused: The conversation is held at another site, or is about another course.
    """
    user_id = cast(int, dependencies.current_user.id)
    provider_name = llm_config.provider
    model = request.model_override or llm_config.model
    conversation, conversation_was_created = await dependencies.service.get_or_create_conversation(
        dependencies.session,
        conversation_uuid=conversation_uuid,
        user_id=owner_id,
        # The key the request names, or the site's key the turn resolved to when it names none.
        llm_config_id=request.llm_config_id if request.llm_config_id is not None else llm_config.id,
        provider=provider_name,
        model=model,
        title=extract_title_from_messages(request.messages, max_length=dependencies.config.title_max_length),
        studio=StudioPlacement(studio_grant.site_id, request.context) if studio_grant is not None else None,
    )
    turn = _Turn(
        request=request,
        dependencies=dependencies,
        owner_id=owner_id,
        conversation=conversation,
        provider_name=provider_name,
        model=model,
        api_key=api_key,
        turn_analytics=ComposeTurnAnalytics(
            background_tasks=dependencies.background_tasks,
            conversation_id=str(conversation.uuid),
            provider=provider_name,
            model=model,
            actor_id=str(user_id),
        ),
        attachment_analytics=ComposeAttachmentAnalytics(
            background_tasks=dependencies.background_tasks,
            conversation_id=str(conversation.uuid),
            actor_id=str(user_id),
        ),
        studio_turn=StudioTurn(request.context) if request.context is not None else None,
        plan_id=uuid7() if request.mode is TurnMode.PLAN_ONLY else None,
    )
    if conversation_was_created:
        _schedule_new_conversation_tasks(turn)
    return turn


def _schedule_new_conversation_tasks(turn: _Turn) -> None:
    """Queue the generation of a new conversation's title and its started event.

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
    # Queued after the title task, not before. Starlette runs the background queue as a
    # plain sequential loop with no per-task isolation, and analytics emits propagate
    # their failures by design, so an emit queued first would let an analytics outage
    # silently cost the conversation its title. Keep analytics last in this queue.
    # Timed by the row, not by this call: this task runs only after the response has
    # completed, which for a streamed turn is after the whole stream.
    turn.turn_analytics.schedule_conversation_started(occurred_at=turn.conversation.created_at)


async def _attach_requested_documents(turn: _Turn, attachable_document_ids: list[int]) -> None:
    """Attach the documents the request names to the conversation and queue what happened to them.

    Args:
        turn: The turn's data.
        attachable_document_ids: The ids of the requested documents the caller may attach.
    """
    request = turn.request
    if request.document_ids and not attachable_document_ids:
        # The caller may not add documents here, so all of them are dropped and the turn runs without them.
        turn.attachment_analytics.schedule_documents_skipped(
            requested_count=len(set(request.document_ids)),
            skipped_count=len(set(request.document_ids)),
            occurred_at=datetime.now(timezone.utc),
        )
    if not attachable_document_ids:
        return
    attached = await turn.dependencies.service.attach_owned_documents(
        turn.dependencies.session, turn.conversation_id, attachable_document_ids, turn.owner_id
    )
    for attachment in attached.created:
        turn.attachment_analytics.schedule_document_attached(
            document_id=attachment.document_id,
            source="turn_request",
            occurred_at=attachment.attached_at,
        )
    if attached.skipped_count:
        # The instructor named documents that were dropped and the reply says nothing
        # about it, so this is the only record that their turn was not what they asked
        # for. Nothing records the moment, so it is stamped here.
        turn.attachment_analytics.schedule_documents_skipped(
            requested_count=attached.requested_count,
            skipped_count=attached.skipped_count,
            occurred_at=datetime.now(timezone.utc),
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
    for stored in incoming_messages:
        # Instructor turns only: an assistant turn in the request is history the client
        # replayed, and assistant output is counted by compose.turn_served instead.
        if stored.role != "user":
            continue
        turn.turn_analytics.schedule_message_sent(
            message_length=len(stored.content),
            has_attachment=bool(turn.request.files),
            occurred_at=stored.created_at,
        )
    return file_context


async def _list_attached_documents(turn: _Turn) -> list[Document]:
    """Return the documents attached to the conversation, ready or not but not deleted.

    Document retrieval is bound to these documents, and the ones that cannot be read have their analytics queued.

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
        # turn runs as though it were not there. Stamped here: nothing records the
        # moment a document was passed over.
        turn.attachment_analytics.schedule_attachment_unusable(
            document_id=cast(int, unusable.id),
            status=_unusable_document_status(unusable),
            occurred_at=datetime.now(timezone.utc),
        )
    return attached_documents


def _build_planner_setup(
    turn: _Turn, agents: list[Agent], conversation_messages: list[Message], file_context: FileContext
) -> PlannerSetup:
    """Return the planner's inputs for the turn.

    Args:
        turn: The turn's data.
        agents: The agents the planner can hand the message to.
        conversation_messages: The conversation's stored messages, which may carry a plan to continue.
        file_context: The conversation's uploaded files, cut to their token cap.

    Returns:
        The agents, the model the planner runs on, the plan to carry on, if any, the turn's context, and the
        agent working on a step in progress, if any.
    """
    # The planner picks who answers. The small model is quicker and cheaper; the reply's model follows the
    # planner's rules more closely.
    planner_model = (
        small_model_for(turn.provider_name)
        if turn.dependencies.config.planner_model == PlannerModel.SMALL
        else turn.model
    )
    planner_llm = get_provider(turn.provider_name, turn.api_key, planner_model, temperature=0).create_llm()
    return PlannerSetup(
        agents,
        planner_llm,
        get_existing_plan_or_none(conversation_messages),
        Context(files=file_context),
        get_agent_in_progress_or_none(conversation_messages, agents),
        turn.request.context,
        turn.request.mode,
        turn.request.approved_plan_id is not None,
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
        The processor, which stores the reply and queues its analytics once the stream ends.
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
        analytics=turn.turn_analytics.attribution,
        turn_id=turn_key,
        max_tool_executions=turn.dependencies.config.max_tool_executions,
        planner_setup=planner_setup,
        studio_turn=turn.studio_turn,
        plan_id=turn.plan_id,
    )


async def _complete_reply(
    turn: _Turn,
    provider: BaseChatProvider,
    messages: list[dict[str, Any]],
    planner_setup: PlannerSetup,
) -> ConversationTurnResponse:
    """Run the turn to its end, store the reply and return it.

    A turn sent from a Studio page is bound for its tools first, and its reply is stored and
    returned with every block the turn changed. A turn that only shows its plan stores and returns
    the plan with the id it can be approved with.

    Args:
        turn: The turn's data.
        provider: The chat provider that answers.
        messages: The messages the provider is sent.
        planner_setup: The planner's inputs.

    Returns:
        The whole reply.
    """
    if turn.studio_turn is not None:
        bind_studio_turn(turn.studio_turn)
    response = await complete_turn(
        messages,
        provider,
        turn.dependencies.config.max_tool_executions,
        planner_setup=planner_setup,
    )

    pruned_file_usages = planner_setup.context.files.pruned_file_usages
    if pruned_file_usages:
        response["metadata"]["pruned_file_usages"] = [asdict(usage) for usage in pruned_file_usages]
    tokens_used = response["metadata"].get("usage_metadata", {}).get("total_tokens")
    tool_calls = response.get("tool_calls")
    change_set = get_change_set_or_none(turn.studio_turn)
    plan_snapshot = response["metadata"].get("plan_snapshot")
    # Only a plan the turn showed can be approved: a turn that showed none stores no id.
    plan_id = turn.plan_id if plan_snapshot is not None else None
    if plan_id is not None:
        response["metadata"]["plan_id"] = str(plan_id)

    assistant_message = await turn.dependencies.service.add_message(
        session=turn.dependencies.session,
        conversation_id=turn.conversation_id,
        role="assistant",
        content=response["content"],
        tokens_used=tokens_used,
        metadata=response.get("metadata"),
        change_set=change_set,
        change_snapshots=get_change_snapshots_or_none(turn.studio_turn),
    )
    if change_set is not None:
        turn.change_set_message_ids.append(cast(int, assistant_message.id))
    routed_to_agent_in_progress = planner_setup.agent_in_progress is not None
    _schedule_turn_served_analytics(
        turn.turn_analytics, response, routed_to_agent_in_progress, assistant_message.created_at
    )

    return ConversationTurnResponse(
        message=ChatMessage(
            role="assistant",
            content=response["content"],
        ),
        conversation_id=turn.conversation.uuid,
        model=turn.model,
        provider=turn.provider_name,
        tokens_used=tokens_used,
        tool_calls=tool_calls,
        metadata=response.get("metadata", {}),
        change_set=turn.studio_turn.changes if turn.studio_turn is not None else None,
        plan=PlanSnapshot(**plan_snapshot) if plan_snapshot is not None else None,
        plan_id=plan_id,
    )


def _schedule_turn_served_analytics(
    turn_analytics: ComposeTurnAnalytics,
    response: dict[str, Any],
    routed_to_agent_in_progress: bool,
    occurred_at: datetime,
) -> None:
    """Queue the analytics of a reply that was not streamed.

    Args:
        turn_analytics: Queues the turn's analytics events.
        response: What the turn returned.
        routed_to_agent_in_progress: Whether the message went straight to the agent working on a step in progress.
        occurred_at: When the reply was stored.
    """
    # Executions live under metadata: response["tool_calls"] is always None, so reading
    # it would count zero forever.
    response_metadata = response.get("metadata") or {}
    executions = response_metadata.get("tool_executions") or []
    turn_analytics.schedule_turn_served(
        rag_used=bool(response.get("section_selections")),
        streamed=False,
        executed_tools=executed_tools_from(executions),
        occurred_at=occurred_at,
        routing=response["routing"],
        agents=response_metadata.get("agents") or [],
        routed_to_agent_in_progress=routed_to_agent_in_progress,
        returned_to_planner=response.get("was_returned_to_planner", False),
    )
    # Nothing records when a step's search returned; the reply's is the nearest moment.
    for section_selection in response.get("section_selections") or []:
        # A selection that names no document searched nothing.
        if not section_selection.documents:
            continue
        turn_analytics.schedule_rag_search_completed(
            chunks_found=sum(len(document.sections) for document in section_selection.documents),
            document_count=len(section_selection.documents),
            occurred_at=occurred_at,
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
    record_turn_failed(
        conversation_id=str(conversation_uuid) if conversation_uuid else None,
        provider=None,
        model=None,
        cause=TurnFailureCause.LLM_CONFIG_UNUSABLE,
        streamed=request.stream,
        actor_id=str(user_id),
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
    change_set = None if turn.change_set_message_ids else get_change_set_or_none(turn.studio_turn)
    error_message = await turn.dependencies.service.add_message(
        session=turn.dependencies.session,
        conversation_id=turn.conversation_id,
        role="assistant",
        content=detail,
        is_error=True,
        change_set=change_set,
        change_snapshots=get_change_snapshots_or_none(turn.studio_turn) if change_set is not None else None,
    )
    if change_set is not None:
        turn.change_set_message_ids.append(cast(int, error_message.id))
    record_turn_failed(
        conversation_id=str(turn.conversation.uuid),
        provider=turn.provider_name,
        model=turn.model,
        cause=TurnFailureCause.PROVIDER_API_ERROR,
        streamed=turn.request.stream,
        actor_id=str(turn.user_id),
    )
    return detail


def _record_unexpected_failure(turn: _Turn, exc: Exception) -> None:
    """Log a failure that is neither the AI key nor the provider and count it as a failed turn.

    Args:
        turn: The turn's data.
        exc: The error that failed the turn.
    """
    logger.error("Conversation %s failed unexpectedly on %s: %s", turn.conversation_id, type(exc).__name__, exc)
    record_turn_failed(
        conversation_id=str(turn.conversation.uuid),
        provider=turn.provider_name,
        model=turn.model,
        cause=TurnFailureCause.UNEXPECTED,
        streamed=turn.request.stream,
        actor_id=str(turn.user_id),
    )


def _get_plan_gone_error() -> ApprovedPlanGone:
    """Return the error of a turn that approves a plan which is not waiting in its conversation."""
    return ApprovedPlanGone(_("This plan is no longer waiting to be run. Ask for a new plan."))


async def _ensure_plan_awaits_approval(turn: _Turn, agents: list[Agent]) -> None:
    """Refuse a turn that approves a plan unless that plan is the one waiting in its conversation.

    A plan waits for approval when the conversation's latest reply showed it without running any of
    it. Every step of the plan must also belong to an agent the turn can use. Does nothing for a
    turn that approves no plan. Call it once the conversation is claimed, so no other turn can
    change which plan waits between this check and the run.

    Args:
        turn: The turn's data, whose request may name the plan the author approved.
        agents: The agents the turn can hand steps to.

    Raises:
        ApprovedPlanGone: The plan the request approves is not waiting in the conversation, or one of
            its steps belongs to an agent the turn cannot use.
    """
    approved_plan_id = turn.request.approved_plan_id
    if approved_plan_id is None:
        return
    messages = await turn.dependencies.service.get_conversation_messages(
        turn.dependencies.session, turn.conversation_id
    )
    plan = get_existing_plan_or_none(messages)
    usable = {agent.name for agent in agents}
    if (
        plan is None
        or get_plan_id_awaiting_approval_or_none(messages) != str(approved_plan_id)
        or any(step.agent not in usable for step in plan.steps)
    ):
        logger.warning(
            "Refused a turn of user %s that approves a plan which is not waiting (conversation %s)",
            turn.user_id,
            turn.conversation.uuid,
        )
        raise _get_plan_gone_error()


async def _keep_unlisted_changes(turn: _Turn) -> None:
    """Store what a Studio turn that is not streamed wrote to its course, when no message carries it yet.

    Called however the turn ended. A turn whose reply or error message already stored the change
    set, and one that changed no block, store nothing here. Whatever failed the turn, an author
    then never has writes in their course that no message lists. A database error is logged and
    swallowed: the turn's own failure is already on its way to the caller.

    Args:
        turn: The turn's data.
    """
    if turn.studio_turn is None or not turn.studio_turn.changes or turn.change_set_message_ids:
        return
    try:
        error_message = await turn.dependencies.service.add_message(
            session=turn.dependencies.session,
            conversation_id=turn.conversation_id,
            role="assistant",
            content=str(_("The reply could not be generated. Please try again.")),
            is_error=True,
            change_set=get_change_set_or_none(turn.studio_turn),
            change_snapshots=get_change_snapshots_or_none(turn.studio_turn),
        )
    except SQLAlchemyError:
        logger.exception("Failed to store the change set of the failed turn in conversation %s", turn.conversation_id)
        return
    turn.change_set_message_ids.append(cast(int, error_message.id))


async def run_turn(
    request: ConversationTurnRequest,
    conversation_uuid: UUID | None,
    owner_id: int,
    dependencies: TurnDependencies,
) -> ConversationTurnResponse | StreamingResponse:
    """Run one turn of a conversation and return its reply.

    The caller's AI key and plugins run the turn. The conversation and what the turn stores belong to its owner.
    A turn sent from an Open edX Studio session is checked against that session first. It may run
    on the site's AI key, and it stores every course block it changed, also when it fails.
    A turn can ask for the plan only, which is shown and waits, and a later turn can approve that plan.

    Args:
        request: The turn's messages, files, documents and model settings.
        conversation_uuid: The conversation the turn goes into, or None to start one.
        owner_id: The id of the user who owns the conversation, or will own the one started.
        dependencies: The caller, the stores and the settings the turn runs with.

    Returns:
        The whole reply, or an event stream of it when the request asks for one.

    Raises:
        StudioContextRefused: The turn's Studio context may not be used on this request or conversation.
        StudioDocumentsNotAllowed: The turn attaches documents in a course that switched them off, or
            without naming a course.
        RequestValidationError: The request names no AI key and is not sent from a Studio session.
        SiteModelOverrideRefused: The request names no AI key and names the model to run on.
        SiteAIKeyUnavailable: The request names no AI key and its site has none that works.
        AIKeyNotFound: The caller has no AI key with the id the request names.
        AIKeyHasNoModel: The AI key the request names has no model set.
        AIKeyDeactivated: The AI key the request names is deactivated.
        ApprovedPlanGone: The plan the request approves is not the one waiting in the conversation.
        ProviderFailedTurn: The AI provider failed the turn.
        TurnFailedUnexpectedly: The turn failed for a reason that is neither the AI key nor the provider.
        ConversationBusy: A reply is still being generated in the conversation.
        ConversationNotFound: No conversation has the given uuid.
        UploadedFilesTooLarge: The turn's files take the conversation over the size it may keep.
    """
    studio_grant = await authorize_studio_turn(request, cast(int, dependencies.current_user.id), dependencies.session)
    attachable_document_ids = await _get_attachable_document_ids(
        request.document_ids, conversation_uuid, owner_id, dependencies.current_user, dependencies.session
    )
    llm_config, api_key = await _get_llm_config_or_record_failure(
        request, conversation_uuid, studio_grant, dependencies
    )
    allowed_plugins = await get_accessible_scope_object_ids(
        dependencies.current_user, PLUGIN_USE, PLUGIN, dependencies.session
    )
    agents = enabled_agents(dependencies.disabled_plugins, allowed_plugins)
    if request.approved_plan_id is not None and conversation_uuid is None:
        # No plan can wait in a conversation that does not exist yet, so none is started for it.
        raise _get_plan_gone_error()
    turn = await _open_turn(request, conversation_uuid, owner_id, llm_config, api_key, studio_grant, dependencies)

    if not claim_conversation(str(turn.conversation.uuid)):
        raise ConversationBusy(_("A reply is still being generated in this conversation. Wait for it to finish."))
    # A streamed turn frees the conversation itself, when its stream task ends.
    stream_owns_claim = False
    try:
        await _ensure_plan_awaits_approval(turn, agents)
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
        planner_setup = _build_planner_setup(turn, agents, conversation_messages, file_context)

        if request.stream:
            processor = _build_stream_processor(turn, provider, messages, planner_setup)
            stream_owns_claim = True
            return StreamingResponse(
                # The stream task outlives this response — it writes its analytics after the
                # SSE sentinel — so the holder keeps it referenced until it finishes.
                processor.stream(),
                media_type="text/event-stream",
                # A buffering reverse proxy would hold the events back until the reply ends.
                headers={"X-Accel-Buffering": "no"},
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
            # Whatever ended the turn, also a failure of a kind not handled above.
            await _keep_unlisted_changes(turn)
            release_conversation(str(turn.conversation.uuid))
