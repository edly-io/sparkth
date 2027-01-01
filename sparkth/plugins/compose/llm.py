"""Run one Compose turn: a planner hands the message to an agent, answers it itself, or refuses it."""

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import asdict, replace
from functools import partial
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ToolCallRequest,
    after_model,
    before_model,
    wrap_model_call,
    wrap_tool_call,
)
from langchain.agents.middleware.tool_call_limit import ToolCallLimitState
from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.messages.ai import UsageMetadata, add_usage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from sparkth.lib.audit import ToolFailureKind, get_validation_error_summary, tool_failure
from sparkth.lib.audit.context import AuditSource, ai_audit_context
from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.audit.exceptions import AuditCaptureError
from sparkth.lib.i18n import gettext
from sparkth.lib.llm import BaseChatProvider, create_structured_reply_format, to_langchain_messages
from sparkth.lib.log import get_logger
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import get_status_placeholders
from sparkth.lib.plugins import PluginConfigInvalidError, PluginNotConfiguredError
from sparkth.plugins.compose.constants import (
    AGENT_PROPOSED_CALL_METADATA_KEY,
    APPROVAL_REQUIRED_METADATA_KEY,
    APPROVED_CALL_METADATA_KEY,
    CALL_APPROVAL_REQUIRED_NOTE,
    MAX_REJECTION_ERRORS,
    MAX_STRUCTURED_REPLY_ATTEMPTS,
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME,
    STATUS_AFTER_FAILURE_METADATA_KEY,
    STATUS_AFTER_METADATA_KEY,
    STATUS_METADATA_KEY,
    STOPPED_EARLY_NOTICE,
    TOOL_FAILED_UNEXPECTEDLY,
    TOOL_FAILURE_METADATA_KEY,
)
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.enums import TurnEventType
from sparkth.plugins.compose.lib.constants import REFUSAL_TOOL_NAME, SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.planner import (
    AgentGraph,
    PlannerSetup,
    TurnRouting,
    build_planner,
)
from sparkth.plugins.compose.planner.callbacks import STEP_CALLBACKS, get_structured_reply_tool_name
from sparkth.plugins.compose.planner.middleware import (
    AgentToolCallLimiter,
    append_context,
    end_after_invalid_structured_replies,
    keep_an_unreadable_structured_reply,
)
from sparkth.plugins.compose.planner.middleware.messages import with_calls
from sparkth.plugins.compose.planner.turn_activity import TurnActivity
from sparkth.plugins.compose.planner.types import AgentProposedCall, NonStreamedReply, OnToolFinished
from sparkth.plugins.compose.prompt import render_system_prompt
from sparkth.plugins.compose.rejected_calls import record_rejected_call
from sparkth.plugins.compose.tools import convert_mcp_to_langchain_tool

logger = get_logger(__name__)

_ToolCallHandler = Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]]


def _reported_failure(result: Any) -> ToolFailureKind | None:
    """Classify a tool's result, decoding the JSON text the chat tool wrappers return."""
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError, RecursionError:
            logger.debug("Tool result is not JSON; reading it as a success")
            return None
    return tool_failure(result)


def _text_blocks(content: str | list[str | dict[str, Any]]) -> list[str]:
    """The non-empty text of a model reply, one entry per text block."""
    blocks = [content] if isinstance(content, str) else content
    texts = (
        block if isinstance(block, str) else block.get("text", "")
        for block in blocks
        if isinstance(block, str) or block.get("type") == "text"
    )
    return [text for text in texts if text]


def _audit_model_info(turn_model: AuditModelInfo, messages: Sequence[BaseMessage]) -> AuditModelInfo:
    """Model identity recorded as audit provenance on a tool execution.

    ``turn_model`` carries the provider and the model as configured. ``version`` is the exact
    model the provider reported on the reply that requested the call (OpenAI exposes
    ``model_name``, Anthropic ``model``).
    """
    reply = next((message for message in reversed(messages) if isinstance(message, AIMessage)), None)
    metadata = reply.response_metadata if reply is not None else {}
    return replace(turn_model, version=metadata.get("model_name") or metadata.get("model"))


def _failed_call(request: ToolCallRequest, detail: str = "") -> ToolMessage:
    """The model-visible result of a call whose tool raised: ``detail`` when the failure is one the
    model may read, and otherwise only that the tool failed."""
    name = request.tool_call["name"]
    text = f"Error executing tool '{name}': {detail}" if detail else TOOL_FAILED_UNEXPECTEDLY.format(name=name)
    return ToolMessage(text, tool_call_id=request.tool_call["id"], name=name, status="error")


def _get_argument_errors_or_none(request: ToolCallRequest) -> ValidationError | None:
    """Get how the model's arguments for a call do not fit the tool's schema.

    A tool without a pydantic schema validates nothing before it runs.

    Args:
        request: The call, to a tool that is bound.

    Returns:
        The errors, or None when the arguments fit.
    """
    schema = request.tool.args_schema if request.tool is not None else None
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return None
    try:
        schema.model_validate(request.tool_call["args"])
    except ValidationError as error:
        return error
    return None


async def _classified_tool_call(
    request: ToolCallRequest, handler: _ToolCallHandler, model: AuditModelInfo
) -> tuple[ToolMessage | Command[Any], ToolFailureKind | None]:
    """Run one tool call and say how it failed.

    Invalid arguments and a tool name that is not bound come back from the handler as an error result, so they are
    a validation failure. A tool that raised is an unknown one. The model reads what a tool reported on purpose and
    what missing settings say. Of any other exception it reads only that the tool failed, and the cause is logged.

    Args:
        request: The tool call to run.
        handler: Runs the tool.
        model: The model that made the call.

    Returns:
        The call's result, and how it failed or None when it did not.

    Raises:
        AuditCaptureError: A fail-closed audit write for the call could not be made.
    """
    name = request.tool_call["name"]
    try:
        result = await handler(request)
    # A fail-closed capture refusal is the audit infrastructure failing, not the tool: it must
    # surface as a hard failure, never degrade into a model-visible error string.
    except AuditCaptureError:
        logger.exception("Audit capture failed for tool '%s'", name)
        raise
    # A user with no usable plugin settings is an expected outcome, not a tool fault.
    except (PluginNotConfiguredError, PluginConfigInvalidError) as e:
        logger.warning("Tool '%s' cannot run for this user: %s", name, e)
        return _failed_call(request, str(e)), ToolFailureKind.UNKNOWN
    # What the tool reports for the agent to act on, such as what to fix in the work it submitted.
    except ToolFailure as e:
        logger.warning("Tool '%s' reported a failure to its agent", name)
        logger.debug("Tool '%s' reported: %s", name, e)
        return _failed_call(request, str(e)), ToolFailureKind.UNKNOWN
    # NOTE: Kept broad here intentionally — tool handlers are user-supplied plugins that can
    # raise anything. Narrowing would silently swallow legitimate errors from arbitrary
    # third-party tool implementations.
    except Exception as e:
        logger.error("Error executing tool '%s': %s", name, e, exc_info=True)
        return _failed_call(request), ToolFailureKind.UNKNOWN
    if not isinstance(result, ToolMessage):
        return result, None
    if result.status == "error":
        return await _rejected_call(request, result, model)
    return result, _reported_failure(result.content)


async def _rejected_call(
    request: ToolCallRequest, rejection: ToolMessage, model: AuditModelInfo
) -> tuple[ToolMessage, ToolFailureKind]:
    """Classify a call the agent turned into an error result without the tool's own error.

    LangGraph does this for an unknown tool name, for arguments that do not fit the tool's schema, and for a
    ``ValidationError`` the handler itself raised. Only the first two are the model's to fix.
    - The rejection text repeats the call's arguments, which can be user data, so it is only logged at debug level.
    - A call rejected for its arguments is logged and recorded with where and why they did not fit, not their values.

    Args:
        request: The tool call.
        rejection: The error result the agent made of the call.
        model: The model that made the call.

    Returns:
        The rejection, or the failed call's result when the handler raised the error, and how the call failed.
    """
    name = request.tool_call["name"]
    logger.debug("Tool '%s' rejection: %s", name, rejection.text)
    if request.tool is None:
        logger.warning("Tool '%s' call was rejected", name)
        return rejection, ToolFailureKind.VALIDATION
    error = _get_argument_errors_or_none(request)
    if error is None:
        logger.error("Tool '%s' raised a validation error inside its handler", name)
        return _failed_call(request), ToolFailureKind.UNKNOWN
    logger.warning("Tool '%s' call was rejected: %s", name, get_validation_error_summary(error, MAX_REJECTION_ERRORS))
    await record_rejected_call(name, error, model)
    return rejection, ToolFailureKind.VALIDATION


def _get_status_values_or_none(names: list[str], args: dict[str, Any]) -> dict[str, int] | None:
    """Get the values of a call's arguments that a tool's status names.

    Args:
        names: The arguments the status names.
        args: The arguments of the call.

    Returns:
        The value of each name, or None when an argument is missing or is not a whole number.
    """
    values = {name: args.get(name) for name in names}
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in values.values()):
        return None
    return cast(dict[str, int], values)


def _get_status_values_of_call_or_none(request: ToolCallRequest) -> dict[str, int] | None:
    """Get the values of the call's arguments that any status of its tool names.

    Args:
        request: The call.

    Returns:
        The values, empty when no status names an argument, or None when the call gave a named one as no whole number.
    """
    metadata = (request.tool.metadata or {}) if request.tool is not None else {}
    keys = (STATUS_METADATA_KEY, STATUS_AFTER_METADATA_KEY, STATUS_AFTER_FAILURE_METADATA_KEY)
    names = list(dict.fromkeys(name for key in keys for name in get_status_placeholders(metadata.get(key))))
    return _get_status_values_or_none(names, request.tool_call["args"])


def _get_attempt(request: ToolCallRequest, values: dict[str, int]) -> int:
    """Get the attempt a call is: one more than the calls the agent has had a result for with the same values.

    A call whose arguments were rejected and a call the limit blocked have a result too. Two calls of one reply
    have the same attempt, because neither has a result yet.

    Args:
        request: The call.
        values: The values of the call's arguments that the tool's statuses name.

    Returns:
        The attempt, starting at 1.
    """
    name = request.tool_call["name"]
    messages = request.state["messages"]
    answered = {message.tool_call_id for message in messages if isinstance(message, ToolMessage)}
    earlier = sum(
        1
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["name"] == name
        and call["id"] in answered
        and _get_status_values_or_none(list(values), call["args"]) == values
    )
    return earlier + 1


def _create_tool_start_event(request: ToolCallRequest, go: asyncio.Event) -> dict[str, Any]:
    """Create the event that reports a call starting.

    Args:
        request: The call.
        go: Set by the reader of the stream when the call may run.

    Returns:
        The event. A tool with a status gives it with the attempt, and with the call's values when the status names
        any. A call whose arguments are not whole numbers where the status names them gives no status.
    """
    name = request.tool_call["name"]
    event: dict[str, Any] = {"type": TurnEventType.TOOL_START, "name": name, "go": go}
    status = (request.tool.metadata or {}).get(STATUS_METADATA_KEY) if request.tool is not None else None
    values = _get_status_values_of_call_or_none(request) if status else None
    if status and values is not None:
        event |= {"status": status, "attempt": _get_attempt(request, values)}
        if values:
            event["status_values"] = values
    return event


def _create_tool_end_event(request: ToolCallRequest, failure: ToolFailureKind | None, output: str) -> dict[str, Any]:
    """Create the event that reports a call ending.

    Args:
        request: The call.
        failure: How the call failed, or None.
        output: What the call returned.

    Returns:
        The event. A tool with a status for the phase after the call gives it, with the call's values when the status
        names any. The status of a failed call also gives the attempt the next call will have.
    """
    event: dict[str, Any] = {
        "type": TurnEventType.TOOL_END,
        "name": request.tool_call["name"],
        "failure": failure,
        "tool_input": request.tool_call["args"],
        "output": output,
    }
    key = STATUS_AFTER_METADATA_KEY if failure is None else STATUS_AFTER_FAILURE_METADATA_KEY
    status = (request.tool.metadata or {}).get(key) if request.tool is not None else None
    values = _get_status_values_of_call_or_none(request) if status else None
    if status and values is not None:
        event["status"] = status
        if values:
            event["status_values"] = values
        if failure is not None:
            event["attempt"] = _get_attempt(request, values) + 1
    return event


async def _chat_tool_call(
    on_tool_finished: OnToolFinished | None,
    request: ToolCallRequest,
    handler: _ToolCallHandler,
) -> ToolMessage | Command[Any]:
    """Run one tool call of a chat turn, reporting its start and end on the agent's stream.

    The call is audited as made from the chat, by the model reply that asked for it.

    - A call by which the agent says how its step stands runs unreported, because the author does not see
      it as a tool call.
    - A call to a tool that requires approval is not run and not reported, unless the author approved it.

    Args:
        on_tool_finished: Called after each tool call with the tool's name and its failure, if any. None calls nothing.
        request: The tool call to run.
        handler: Runs the tool.

    Returns:
        The call's result. A failed call's result keeps how it failed. The result of a call that requires
        approval says so and is marked as a proposed call. The result of a call the author approved is
        marked as approved.
    """
    name = request.tool_call["name"]
    # A callback is not a tool the author sees working, so it runs without a start or an end on the stream.
    if name in (REPORT_STEP_OUTCOME_CALLBACK_NAME, RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME):
        return await handler(request)
    # An unknown tool name has no tool, and a tool may have no metadata.
    approval_required = request.tool is not None and bool(
        (request.tool.metadata or {}).get(APPROVAL_REQUIRED_METADATA_KEY)
    )
    # The message that asks for a call the author approved is marked as approved.
    is_approved = APPROVED_CALL_METADATA_KEY in request.state["messages"][-1].response_metadata
    if approval_required and not is_approved:
        return ToolMessage(
            CALL_APPROVAL_REQUIRED_NOTE.format(name=name),
            tool_call_id=request.tool_call["id"],
            name=name,
            response_metadata={AGENT_PROPOSED_CALL_METADATA_KEY: True},
        )
    go = asyncio.Event()
    request.runtime.stream_writer(_create_tool_start_event(request, go))
    await go.wait()
    model = _audit_model_info(cast(AuditModelInfo, request.runtime.context), request.state["messages"])
    with ai_audit_context(AuditSource.COMPOSE, model):
        result, failure = await _classified_tool_call(request, handler, model)
    if on_tool_finished is not None:
        on_tool_finished(name, failure)
    if failure is not None and isinstance(result, ToolMessage):
        result.response_metadata[TOOL_FAILURE_METADATA_KEY] = failure
    if is_approved and isinstance(result, ToolMessage):
        result.response_metadata[APPROVED_CALL_METADATA_KEY] = True
    output = result.text if isinstance(result, ToolMessage) else ""
    request.runtime.stream_writer(_create_tool_end_event(request, failure, output))
    return result


def truncate_calls_at_first_approval_required(
    tools_requiring_approval: frozenset[str], state: AgentState[Any], runtime: Runtime[Any]
) -> dict[str, Any] | None:
    """Truncate the tool calls of an agent's reply at its first call to a tool that requires approval.

    Args:
        tools_requiring_approval: The names of the agent's tools that require approval.
        state: The agent's conversation so far.
        runtime: The agent's run.

    Returns:
        The reply with the calls after that one left out, or None when it has none to leave out.
    """
    # The reply that gives a structured reply is followed by the result of that call.
    reply = next((message for message in reversed(state["messages"]) if isinstance(message, AIMessage)), None)
    if reply is None:
        return None
    for position, call in enumerate(reply.tool_calls, start=1):
        if call["name"] in tools_requiring_approval and position < len(reply.tool_calls):
            logger.info("The agent called '%s', which requires approval; its later calls are left out", call["name"])
            return {"messages": [with_calls(reply, reply.tool_calls[:position])]}
    return None


@before_model(can_jump_to=["end"], name="end_agent_run_after_proposed_call")
def end_agent_run_after_proposed_call(state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
    """End an agent's run once it has proposed a call, so the author is asked before anything else happens.

    Args:
        state: The agent's conversation so far.
        runtime: The agent's run.

    Returns:
        A jump to the end of the run when the last message is the result of a proposed call, or None.
    """
    last = state["messages"][-1]
    if isinstance(last, ToolMessage) and AGENT_PROPOSED_CALL_METADATA_KEY in last.response_metadata:
        return {"jump_to": "end"}
    return None


def run_approved_call(
    approved_call_to_run: list[AgentProposedCall], state: AgentState[Any], runtime: Runtime[Any]
) -> dict[str, Any] | None:
    """Run the call the author approved, before the agent's model is first asked.

    Args:
        approved_call_to_run: A list holding the approved call. It is emptied once the call has run.
        state: The agent's conversation so far.
        runtime: The agent's run.

    Returns:
        A message that asks for the approved call, and an instruction to run the tools next. None when no
        approved call is left to run.
    """
    if not approved_call_to_run:
        return None
    approved_call = approved_call_to_run.pop()
    tool_call = {"name": approved_call.name, "args": approved_call.args, "id": str(uuid.uuid4())}
    approval_message = AIMessage("", tool_calls=[tool_call], response_metadata={APPROVED_CALL_METADATA_KEY: True})
    return {"messages": [approval_message], "jump_to": "tools"}


_END_HOOK = "end_after_a_block"


def _end_after_a_block(limit: int, state: ToolCallLimitState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
    """End the turn when the model asks for tools again after the tool call limit blocked its calls.

    The limiter counts blocked calls too, so a count over ``limit`` means an earlier reply was
    blocked. That reply told the model to answer, so a reply that asks for tools anyway ends the
    turn, however many calls each reply batches. The turn's answer is a short notice that the
    limit was reached, in the active language, because the reply that asked for tools has no
    answer in it. This hook runs before the limiter for the same reply, so it sees the counts
    from before that reply.
    """
    # A structured reply by a tool call ends on that call's result, so a reply that gives it is not read here.
    reply = state["messages"][-1]
    counted = sum(state.get("run_tool_call_count", {}).values())
    if counted <= limit or not (isinstance(reply, AIMessage) and reply.tool_calls):
        return None
    logger.warning("Model asked for tools after the limit (%s); the turn ends with a notice", limit)
    return {"jump_to": "end", "messages": [AIMessage(content=gettext(STOPPED_EARLY_NOTICE))]}


def _update_events(node: str, update: dict[str, Any] | None, max_tool_executions: int) -> list[dict[str, Any]]:
    """The events one graph node's update stands for: blocked calls, the tokens of each model
    reply, and the closing reply.

    The tool call limiter adds messages only when it blocks calls, and each time it does it is
    logged.
    """
    messages = (update or {}).get("messages", [])
    if node == f"{AgentToolCallLimiter.__name__}.after_model" and messages:
        logger.warning("Tool call limit (%s) reached; blocked %d call(s)", max_tool_executions, len(messages))
        return [{"type": TurnEventType.LIMIT_REACHED}]
    if node not in ("model", f"{_END_HOOK}.after_model"):
        return []
    replies = [message for message in messages if isinstance(message, AIMessage)]
    return [
        *({"type": TurnEventType.USAGE, "usage": reply.usage_metadata} for reply in replies if reply.usage_metadata),
        *({"type": TurnEventType.FINAL, "message": reply} for reply in replies if not reply.tool_calls),
    ]


class _TurnText:
    """The text a turn shows the author, sorted from the planner's and the agents' messages.

    An agent's text shows as it is written, with a blank line between messages. Once a tool call of
    a step has failed, the text of each of that step's agent messages is held until the message
    ends, and shows only when the message calls no tool: what an agent writes before trying again
    never shows. A callback is not a tool, so an agent's closing message shows. The planner's text
    is held until the turn ends and shows only when no agent wrote last: when no step ran or the
    last agent wrote nothing. So an agent's reply, a question or choices included, is the last thing
    the author reads, and the planner never repeats it. Held text of a planner message that calls a
    tool never shows.
    """

    def __init__(self) -> None:
        self._held: dict[str | None, list[str]] = {}
        self._calling: set[str | None] = set()
        self._last_shown_message: str | None = None
        self._shown = False
        self._agent_wrote_last = False
        self._tool_failed = False
        self._held_agent_text: list[str] = []

    def note_step_started(self) -> None:
        """Note that a new step starts, which has written nothing yet and had no tool fail."""
        self._agent_wrote_last = False
        self._tool_failed = False
        self._held_agent_text = []

    def agent_text(self, message: BaseMessage) -> list[str]:
        """The text of an agent's ``message`` to show now, which is none once a tool of its step has failed."""
        texts = [] if isinstance(message, ToolMessage) else _text_blocks(message.content)
        if self._tool_failed:
            self._held_agent_text.extend(texts)
            return []
        return self._show_agent_text(message.id, texts)

    def agent_message_ended(self, message: AIMessage) -> list[str]:
        """The held text of an agent's ``message`` to show now that it has ended: all of it, or none when
        the message calls a tool. A callback is not a tool, so the text of a message that only says how
        its step stands shows."""
        held, self._held_agent_text = self._held_agent_text, []
        callbacks = (REPORT_STEP_OUTCOME_CALLBACK_NAME, RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME)
        calls_a_tool = any(call["name"] not in callbacks for call in message.tool_calls)
        return [] if calls_a_tool else self._show_agent_text(message.id, held)

    def _show_agent_text(self, message_id: str | None, texts: list[str]) -> list[str]:
        """``texts`` of an agent's message to show, noting whether the agent wrote."""
        shown = self._show(message_id, texts)
        self._agent_wrote_last = self._agent_wrote_last or bool(shown)
        return shown

    def notice_text(self, message: BaseMessage) -> list[str]:
        """The text of a notice that ends the turn, to show now whoever wrote last."""
        return self._show(message.id, _text_blocks(message.content))

    def _show(self, message_id: str | None, texts: list[str]) -> list[str]:
        """``texts`` of the message ``message_id``, after a blank line when they start a new message."""
        if not texts:
            return []
        gap = ["\n\n"] if self._shown and message_id != self._last_shown_message else []
        self._last_shown_message, self._shown = message_id, True
        return [*gap, *texts]

    def get_planner_text_to_show(self, message: BaseMessage) -> list[str]:
        """The text of the planner's ``message`` to show now, which is none: the text is held with a note
        of whether the message calls a tool."""
        if getattr(message, "tool_call_chunks", None) or getattr(message, "tool_calls", None):
            self._calling.add(message.id)
        self._held.setdefault(message.id, []).extend(_text_blocks(message.content))
        return []

    def unsent(self) -> list[str]:
        """The planner's held text from its messages that called no tool, or nothing when an agent wrote last."""
        if self._agent_wrote_last:
            return []
        texts = [text for message_id, held in self._held.items() if message_id not in self._calling for text in held]
        return ["\n\n", *texts] if texts and self._shown else texts


def _create_response_format(
    structured_reply_schema: type[BaseModel] | None, is_native: bool
) -> ProviderStrategy[BaseModel] | ToolStrategy[BaseModel] | None:
    """Create how an agent's model is asked for its structured reply, if it has one.

    Never a raw schema: LangChain would pick the provider's native output schema on some models and a tool call on
    others. Anthropic refuses a native schema with many optional properties ("Schema is too complex."), and most
    Claude 5 models refuse the forced tool call, so the provider says which way the reply is asked for.

    Args:
        structured_reply_schema: The shape of the agent's structured reply, if it has one.
        is_native: Whether the provider gives the structured reply natively as text, instead of by a tool call.

    Returns:
        The native output with every property required, a tool call, or None for an agent without a structured reply.
    """
    if structured_reply_schema is None:
        return None
    return create_structured_reply_format(structured_reply_schema, is_native)


def _create_structured_reply_middleware(
    structured_reply_schema: type[BaseModel] | None, is_native: bool
) -> list[AgentMiddleware[Any, Any, Any]]:
    """Create the middleware that handles the model's replies that are not valid structured replies.

    Args:
        structured_reply_schema: The shape of the agent's structured reply, if it has one.
        is_native: Whether the provider gives the structured reply natively as text, instead of by a tool call.

    Returns:
        - A native reply: a hook that asks the model again for a reply that cannot be read, and ends the run without
          a structured reply once the attempts are used up.
        - A tool call reply: a hook that ends the run after too many invalid replies.
        - An agent without a structured reply: no middleware.
    """
    if structured_reply_schema is None:
        return []
    if is_native:
        asker = wrap_model_call(name="keep_an_unreadable_structured_reply")(
            partial(keep_an_unreadable_structured_reply, MAX_STRUCTURED_REPLY_ATTEMPTS)
        )
        return [asker]
    tool_name = get_structured_reply_tool_name(structured_reply_schema)
    ender = after_model(can_jump_to=["end"], name="end_after_invalid_structured_replies")(
        partial(end_after_invalid_structured_replies, tool_name, MAX_STRUCTURED_REPLY_ATTEMPTS)
    )
    return [ender]


def build_turn_agent(
    llm: BaseChatModel,
    tools: Sequence[BaseTool],
    system_prompt: str,
    max_tool_executions: int,
    *,
    name: str,
    context: Context,
    structured_reply_schema: type[BaseModel] | None = None,
    structured_reply_is_native: bool = False,
    approved_call: AgentProposedCall | None = None,
    on_tool_finished: OnToolFinished | None = None,
) -> CompiledStateGraph[Any, AuditModelInfo, Any, Any]:
    """Build the agent ``name`` that runs a turn's tool calls, led by ``system_prompt``.

    Calls run one at a time, in the order the model listed them, and each reports its start and
    end on the agent's stream (see :func:`_chat_tool_call`). Calls past ``max_tool_executions``
    are blocked and the model is told to answer instead; a model that asks for tools again after
    that ends the turn with a notice instead of an answer (see :func:`_end_after_a_block`). The
    run's context is the :class:`AuditModelInfo` of the model the turn runs on. Each of its model
    calls reads ``context`` on its last user message. Next to ``tools``, an agent without a structured
    reply can report its step's outcome and return the author's message to the planner. The run ends at
    the agent's first call to a tool that requires approval, and the calls after it in the same reply
    are left out. ``approved_call`` is the call the author approved. It runs once, before the model is
    first asked.

    With ``structured_reply_schema``, the agent ends with a structured reply of that shape. The reply is
    the model's own text when ``structured_reply_is_native``, and a tool call that is not counted against
    ``max_tool_executions`` otherwise. A model that keeps giving a reply that is not valid ends the run
    without one.

    Args:
        on_tool_finished: Called after each tool call with the tool's name and its failure, if any. None calls nothing.
    """
    limiter = AgentToolCallLimiter(max_tool_executions, structured_reply_schema)
    # The hook is listed after the limiter so that it runs first for each reply.
    ender = after_model(can_jump_to=["end"], name=_END_HOOK, state_schema=ToolCallLimitState)(
        partial(_end_after_a_block, max_tool_executions)
    )
    # The run context carries the audit identity; the library middlewares never read it.
    tools_requiring_approval = frozenset(
        tool.name for tool in tools if (tool.metadata or {}).get(APPROVAL_REQUIRED_METADATA_KEY)
    )
    # Listed last of the after-model hooks so that it runs first, and the limiter counts only the calls kept.
    trimmer = after_model(name="truncate_calls_at_first_approval_required")(
        partial(truncate_calls_at_first_approval_required, tools_requiring_approval)
    )
    # The approved call is shared by every run of this agent, so a second step of the turn does not run it again.
    approved_call_runner = before_model(can_jump_to=["tools"], name="run_approved_call")(
        partial(run_approved_call, [approved_call] if approved_call is not None else [])
    )
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        wrap_tool_call(name="chat_tool_call")(partial(_chat_tool_call, on_tool_finished)),
        approved_call_runner,
        end_agent_run_after_proposed_call,
        limiter,
        ender,
        trimmer,
        append_context(context),
        *_create_structured_reply_middleware(structured_reply_schema, structured_reply_is_native),
    ]
    return create_agent(
        llm,
        # An agent with a structured reply ends its step by giving that reply, so it gets no other way to end.
        [*tools] if structured_reply_schema is not None else [*tools, *STEP_CALLBACKS],
        system_prompt=system_prompt,
        middleware=middleware,
        response_format=_create_response_format(structured_reply_schema, structured_reply_is_native),
        context_schema=AuditModelInfo,
        name=name,
    )


def _planner_for_turn(
    planner_setup: PlannerSetup,
    provider: BaseChatProvider,
    max_tool_executions: int,
) -> CompiledStateGraph[Any, AuditModelInfo, Any, Any]:
    """Build the planner for one turn.

    Each agent runs on the provider's model, with the agent's own prompt and tools.

    Args:
        planner_setup: What the planner and its agents are built from.
            - ``planner_llm``: The planner's model.
            - ``agents``: The agents.
            - ``existing_plan``: The existing plan, if any.
            - ``context``: What the model calls read besides the conversation.
            - ``agent_in_progress``: The agent in progress, if any.
            - ``approved_call``: The call the author approved, if any. Only the agent in progress runs it.
            - ``on_tool_finished``: Called after each tool call with the tool's name and its failure, if any.
              None calls nothing.
        provider: The provider of the agents' model.
        max_tool_executions: The most tool calls an agent may make in one step.

    Returns:
        The planner.
    """
    # Made to stream, so a reply reaches the author as it is written: a model made with streaming off
    # writes the whole reply first.
    agent_llm = provider.create_llm(streaming=True)
    return build_planner(
        planner_setup.planner_llm,
        [
            AgentGraph(
                agent,
                build_turn_agent(
                    agent_llm,
                    [convert_mcp_to_langchain_tool(tool) for tool in agent.tools],
                    render_system_prompt(agent),
                    max_tool_executions,
                    name=agent.name,
                    context=planner_setup.context,
                    structured_reply_schema=agent.structured_reply.schema if agent.structured_reply else None,
                    structured_reply_is_native=provider.supports_native_structured_reply,
                    approved_call=(
                        planner_setup.approved_call if agent.name == planner_setup.agent_in_progress else None
                    ),
                    on_tool_finished=planner_setup.on_tool_finished,
                ),
            )
            for agent in planner_setup.agents
        ],
        existing_plan=planner_setup.existing_plan,
        context=planner_setup.context,
        agent_in_progress=planner_setup.agent_in_progress,
    )


def _stream_planner(
    planner: CompiledStateGraph[Any, AuditModelInfo, Any, Any],
    messages: list[dict[str, Any]],
    provider: BaseChatProvider,
) -> AsyncGenerator[tuple[tuple[str, ...], str, Any], None]:
    """Stream ``planner`` over ``messages``, its agents included, with the provider's model as
    the run's audit identity.

    Each item is a (namespace, mode, chunk) triple; the namespace is empty for the planner and
    names the hand-off for an agent's run.
    """
    return cast(
        AsyncGenerator[tuple[tuple[str, ...], str, Any], None],
        planner.astream(
            {"messages": to_langchain_messages(messages)},
            {"max_concurrency": 1},
            context=AuditModelInfo(provider.provider_name, provider.model),
            stream_mode=["custom", "messages", "updates"],
            subgraphs=True,
        ),
    )


async def _turn_events(
    messages: list[dict[str, Any]],
    provider: BaseChatProvider,
    max_tool_executions: int,
    planner_setup: PlannerSetup,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run one turn on the planner, yielding what happens as it happens.

    The planner hands the message to one of ``planner_setup``'s agents, each running on the provider's model with
    its own prompt and its own tools, one step after another when the author asked for several,
    answers the message itself, or refuses it. Yields ``routed`` with a :class:`TurnRouting` when a
    step starts or the refusal returns (a call its tool rejected never does either), ``token`` for
    the text the author sees (the agents' replies, the planner's text when no agent wrote last, and a
    notice that ends the turn; the text of an agent with a ``structured_reply`` never shows, only its
    tool calls, and neither does what an agent writes before trying again after a failed tool call),
    ``tool_start`` and ``tool_end`` for each tool call, ``limit_reached`` when an agent's calls were
    blocked, ``usage`` with the tokens of each model reply, the planner's and the agents',
    ``final`` with each closing model reply, ``structured_reply`` with the reply of an
    agent with a ``structured_reply``, and ``step_status_updated`` with how each step stands once its agent has
    replied. A step or a call reported as
    started runs only once this generator is asked for its next event. A refusal arrives as the
    refusal sentence. Yields ``plan`` with the steps of a plan the turn makes, and ``plan_step``
    with the number of each step of that plan or of ``planner_setup``'s existing plan, when the step
    starts, once it has run, or when the plan waits at it. Yields ``plan_dropped`` when the planner
    drops that existing plan.
    """
    planner = _planner_for_turn(planner_setup, provider, max_tool_executions)
    # A structured reply is data for later steps, so the author never sees it.
    agents_with_hidden_output = {agent.name for agent in planner_setup.agents if agent.structured_reply}
    stream = _stream_planner(planner, messages, provider)
    turn_text = _TurnText()
    async with aclosing(stream):
        async for namespace, mode, chunk in stream:
            if mode == "custom":
                go = chunk.pop("go", None)
                if chunk["type"] == TurnEventType.ROUTED:
                    turn_text.note_step_started()
                elif chunk["type"] == TurnEventType.TOOL_END and chunk["failure"] is not None:
                    turn_text._tool_failed = True
                yield chunk
                # The tool reported as started runs only now, once the next event is asked for.
                if go is not None:
                    go.set()
            elif mode == "updates":
                for node, update in chunk.items():
                    if namespace and node == "model":
                        # A structured reply's update also holds the tool message that returns it.
                        for reply in (update or {}).get("messages", []):
                            if not isinstance(reply, AIMessage):
                                continue
                            for token in turn_text.agent_message_ended(reply):
                                yield {"type": TurnEventType.TOKEN, "content": token}
                    for event in _update_events(node, update, max_tool_executions):
                        yield event
            else:
                message, metadata = chunk
                if namespace:
                    # A structured reply never shows, only its agent's tool calls.
                    if metadata.get("lc_agent_name") in agents_with_hidden_output:
                        continue
                    for token in turn_text.agent_text(message):
                        yield {"type": TurnEventType.TOKEN, "content": token}
                elif isinstance(message, ToolMessage):
                    # An agent's reply has already streamed; a plan is shown apart from the text, and only
                    # a refusal is new text.
                    if message.name == SHOW_PLAN_TOOL_NAME and message.status != "error":
                        yield {"type": TurnEventType.PLAN, "steps": message.artifact}
                    elif message.name == REFUSAL_TOOL_NAME and message.status != "error":
                        yield {"type": TurnEventType.ROUTED, "routing": TurnRouting(refused=True)}
                        for token in turn_text.notice_text(message):
                            yield {"type": TurnEventType.TOKEN, "content": token}
                elif metadata.get("langgraph_node") == "model":
                    for token in turn_text.get_planner_text_to_show(message):
                        yield {"type": TurnEventType.TOKEN, "content": token}
                else:
                    # What a planner hook wrote to end the turn, not the planner's model.
                    for token in turn_text.notice_text(message):
                        yield {"type": TurnEventType.TOKEN, "content": token}
    for token in turn_text.unsent():
        yield {"type": TurnEventType.TOKEN, "content": token}


async def complete_turn(
    messages: list[dict[str, Any]],
    provider: BaseChatProvider,
    max_tool_executions: int,
    *,
    planner_setup: PlannerSetup,
) -> NonStreamedReply:
    """Run one non-streamed turn on the planner and return its answer.

    Args:
        messages: The conversation so far, ending with the author's message.
        provider: The chat provider the agents use.
        max_tool_executions: The most tool calls the turn may make.
        planner_setup: The planner's agents, its model and the plan to continue.

    Returns:
        The reply. Its ``metadata``, saved with the reply, has these keys:

        - ``plan``: the plan in progress, if any.
        - ``agent_in_progress``: the agent working on a step in progress, if any.
        - ``agent_proposed_call``: the call that waits for the author's approval, if any.
        - ``agents``: the agents that worked on this turn, in order.
        - ``tool_executions``: the tool calls made in this turn.
        - ``num_executions``: how many tool calls were made.
        - ``limit_reached``: whether the turn hit its tool call limit.
        - ``response_metadata``: the provider's details about the final answer.
        - ``usage_metadata``: the tokens used by the planner and the agents.
    """
    tokens: list[str] = []
    tool_executions: list[dict[str, Any]] = []
    limit_reached = False
    usage: UsageMetadata | None = None
    final: AIMessage | None = None
    turn_activity = TurnActivity(planner_setup.existing_plan, planner_setup.agent_in_progress)
    events = _turn_events(messages, provider, max_tool_executions, planner_setup)
    async with aclosing(events):
        async for event in events:
            turn_activity.record(event)
            if event["type"] == TurnEventType.TOKEN:
                tokens.append(event["content"])
            elif event["type"] == TurnEventType.TOOL_END:
                tool_executions.append(
                    {
                        "tool": event["name"],
                        "tool_input": event["tool_input"],
                        "output": event["output"][:500],
                        "failure": event["failure"],
                    }
                )
            elif event["type"] == TurnEventType.LIMIT_REACHED:
                limit_reached = True
            elif event["type"] == TurnEventType.USAGE:
                usage = add_usage(usage, event["usage"])
            elif event["type"] == TurnEventType.FINAL and (final is None or event["message"].text):
                # The planner's empty reply that ends a turn after a step is not the turn's answer.
                final = event["message"]

    plan_in_progress = turn_activity.get_plan_in_progress()
    metadata = {
        **({"plan": asdict(plan_in_progress)} if plan_in_progress is not None else {}),
        **({"agent_in_progress": turn_activity.agent_in_progress} if turn_activity.agent_in_progress else {}),
        **(
            {"agent_proposed_call": asdict(turn_activity.agent_proposed_call)}
            if turn_activity.agent_proposed_call is not None
            else {}
        ),
        "agents": turn_activity.agents,
        "tool_executions": tool_executions,
        "num_executions": len(tool_executions),
        "limit_reached": limit_reached,
        "response_metadata": final.response_metadata if final else {},
        "usage_metadata": usage or {},
    }
    return NonStreamedReply(
        "".join(tokens),
        metadata,
        turn_activity.routing,
        turn_activity.agents,
        tool_executions,
        turn_activity.section_selections,
        turn_activity.returned_to_planner,
    )


async def stream_turn(
    messages: list[dict[str, Any]],
    provider: BaseChatProvider,
    max_tool_executions: int,
    *,
    planner_setup: PlannerSetup,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stream one turn on the planner as typed event dicts.

    Yields:
      {"type": "routed",    "routing": TurnRouting, "status": str}
                                               — who answers next, when a step starts, with what the author reads while
                                                 it works, or the refusal returns, without a
                                                 status; never sent when the planner answers
      {"type": "plan",      "steps": list[PlannedStep]}
                                               — the plan the turn made
      {"type": "plan_step", "number": int, "ran": bool}
                                               — a step of that plan, or of ``planner_setup``'s
                                                 existing plan, starting, or having run
      {"type": "plan_dropped"}                 — the planner dropped ``planner_setup``'s existing plan
      {"type": "step_status_updated", "agent": str, "outcome": StepOutcome}
                                               — how a step stands once its agent has replied, with
                                                 ``agent_proposed_call`` when a call waits for approval
      {"type": "token",     "content": str}   — text to display
      {"type": "tool_start","name": str}       — tool execution beginning, with ``status`` and ``attempt`` when the
                                                 tool has a status for the author, and ``status_values`` when the
                                                 status names the call's arguments
      {"type": "tool_end",  "name": str, "failure": ToolFailureKind | None}
                                               — tool execution finished, and how it failed, with ``status`` and
                                                 ``status_values`` when the tool has a status for the phase after it,
                                                 and ``attempt`` when that call failed
      {"type": "structured_reply", "agent": str, "reply": BaseModel}
                                               — the reply of an agent with a ``structured_reply``,
                                                 which the author never reads

    A call reported by ``tool_start``, or a step reported by ``routed``, runs only once the reader
    asks for the next event, so a reader that stops there keeps it from running.
    """
    events = _turn_events(messages, provider, max_tool_executions, planner_setup)
    async with aclosing(events):
        async for event in events:
            match event["type"]:
                case (
                    TurnEventType.ROUTED
                    | TurnEventType.PLAN
                    | TurnEventType.PLAN_STEP
                    | TurnEventType.PLAN_DROPPED
                    | TurnEventType.TOKEN
                    | TurnEventType.TOOL_START
                    | TurnEventType.STRUCTURED_REPLY
                    | TurnEventType.STEP_STATUS_UPDATED
                ):
                    yield event
                case TurnEventType.TOOL_END:
                    yield {
                        "type": TurnEventType.TOOL_END,
                        "name": event["name"],
                        "failure": event["failure"],
                        **{key: event[key] for key in ("status", "status_values", "attempt") if key in event},
                    }
