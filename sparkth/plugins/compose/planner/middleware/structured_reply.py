"""The middleware that keeps an agent's structured reply from looping or crashing the run when the model's reply is
not valid."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentState, ModelRequest, ModelResponse, wrap_model_call
from langchain.agents.middleware.types import ModelCallResult
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime

from sparkth.lib.log import get_logger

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


@wrap_model_call
async def keep_an_unreadable_structured_reply(
    request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
) -> ModelCallResult:
    """Keep a model reply whose text is not a valid native structured reply as the end of the run, without one.

    Args:
        request: The model call.
        handler: Calls the model and reads its reply.

    Returns:
        The model's reply. A reply that cannot be read as the structured reply is returned as a plain message, so
        the run ends with no structured reply instead of raising.
    """
    try:
        return await handler(request)
    except StructuredOutputValidationError as error:
        logger.warning("The model's structured reply could not be read; the run ends without one")
        logger.debug("The structured reply could not be read: %s", error)
        return ModelResponse(result=[error.ai_message])
