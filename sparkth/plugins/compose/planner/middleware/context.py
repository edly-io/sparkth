"""Middleware that shows a model call the turn's context without adding it to the conversation."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse, wrap_model_call
from langchain_core.messages import HumanMessage

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.plugins.compose.context import Context


def append_context(context: Context) -> AgentMiddleware[Any, Any, Any]:
    """Build the middleware that appends the turn's context to the last user message of each model call.

    The context is read at each call, so what a step adds reaches the calls after it. Only the call sees the
    longer message: the conversation keeps the message as it was written.

    Args:
        context: The turn's context.

    Returns:
        The middleware, which leaves a call unchanged when the context is empty or the call has no user message.
    """

    @wrap_model_call(name="append_context")
    async def _append_context(
        request: ModelRequest[AuditModelInfo],
        handler: Callable[[ModelRequest[AuditModelInfo]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        formatted_context = context.format()
        # Search backwards for the last user message. The last message overall is often a tool's result or
        # the model's own reply, and the context must read as coming from the user.
        last_user_message_index = next(
            (
                index
                for index in reversed(range(len(request.messages)))
                if isinstance(request.messages[index], HumanMessage)
            ),
            None,
        )
        if not formatted_context or last_user_message_index is None:
            return await handler(request)
        last_user_message = request.messages[last_user_message_index]
        content_with_context = (
            f"{last_user_message.content}\n\n{formatted_context}"
            if isinstance(last_user_message.content, str)
            else [*last_user_message.content, {"type": "text", "text": formatted_context}]
        )
        messages_with_context = list(request.messages)
        messages_with_context[last_user_message_index] = last_user_message.model_copy(
            update={"content": content_with_context}
        )
        return await handler(request.override(messages=messages_with_context))

    return _append_context
