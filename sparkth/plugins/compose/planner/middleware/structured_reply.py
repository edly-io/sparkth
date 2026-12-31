"""The middleware that keeps an agent's structured reply from looping or crashing the run when the model's reply is
not valid."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ModelCallResult
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from pydantic import ValidationError

from sparkth.lib.audit import get_validation_error_summary
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import STRUCTURED_REPLY_INVALID_NOTE, STRUCTURED_REPLY_NOT_JSON_NOTE

logger = get_logger(__name__)


def end_after_invalid_structured_replies(
    tool_name: str, max_attempts: int, state: AgentState[Any], runtime: Runtime[Any]
) -> dict[str, Any] | None:
    """End an agent's run once the model has given ``max_attempts`` structured replies by a tool call that were not
    valid.

    Each invalid reply is answered with an error result, so that the model is asked again, and the run holds no
    structured reply when it ends here.

    Args:
        tool_name: The name of the tool call that gives the structured reply.
        max_attempts: How many invalid replies end the run.
        state: The agent's conversation so far.
        runtime: The agent's run.

    Returns:
        A jump to the end of the run when the attempts are used up, or None.
    """
    if "structured_response" in state:
        return None
    attempts = sum(1 for message in state["messages"] if isinstance(message, ToolMessage) and message.name == tool_name)
    if attempts < max_attempts:
        return None
    logger.warning("The model gave %d structured replies that were not valid; the run ends without one", attempts)
    return {"jump_to": "end"}


def _create_retry_message(error: StructuredOutputValidationError) -> HumanMessage:
    """Create the message that asks the model for its structured reply again, saying where the last one was not valid.

    Args:
        error: How the model's structured reply was not valid.

    Returns:
        The message, which names where the reply broke the schema and never the values it held.
    """
    # The parser wraps the schema's validation error in a ValueError, whose own text repeats the input.
    cause = error.source.__cause__
    validation_error = error.source if isinstance(error.source, ValidationError) else cause
    if isinstance(validation_error, ValidationError):
        return HumanMessage(STRUCTURED_REPLY_INVALID_NOTE.format(errors=get_validation_error_summary(validation_error)))
    return HumanMessage(STRUCTURED_REPLY_NOT_JSON_NOTE)


async def keep_an_unreadable_structured_reply(
    max_attempts: int, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
) -> ModelCallResult:
    """Ask the model again for a native structured reply that is not valid, and keep the last one as the end of the run.

    Each time the reply cannot be read, the model is shown it with where it was not valid, and asked again. The
    invalid replies are not kept in the conversation.

    Args:
        max_attempts: How many times the model is asked in all.
        request: The model call.
        handler: Calls the model and reads its reply.

    Returns:
        The model's reply. When the attempts are used up, the last reply that cannot be read is returned as a plain
        message, so the run ends with no structured reply instead of raising.
    """
    for _ in range(max_attempts - 1):
        try:
            return await handler(request)
        except StructuredOutputValidationError as error:
            logger.warning("The model's structured reply could not be read; the model is asked again")
            logger.debug("The structured reply could not be read: %s", error)
            request = request.override(messages=[*request.messages, error.ai_message, _create_retry_message(error)])
    try:
        return await handler(request)
    except StructuredOutputValidationError as error:
        logger.warning("The model's structured reply could not be read; the run ends without one")
        logger.debug("The structured reply could not be read: %s", error)
        return ModelResponse(result=[error.ai_message])
