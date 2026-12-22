import json
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError

from sparkth.lib.i18n import gettext
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.enums import ApprovalAnswer
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.planner.types import AgentProposedCall

logger = get_logger(__name__)


def _get_latest_reply_or_none(conversation_messages: Sequence[Message]) -> Message | None:
    """Get the conversation's latest reply, skipping error messages.

    When a turn fails, its partial reply is saved before the error message, and that reply holds the plan
    and the agent in progress.

    Args:
        conversation_messages: The conversation's saved messages.

    Returns:
        The reply, or None when the conversation has no reply yet.
    """
    replies = (m for m in reversed(conversation_messages) if m.role == "assistant" and not m.is_error)
    return next(replies, None)


def get_agent_in_progress_or_none(conversation_messages: Sequence[Message], agents: Sequence[Agent]) -> str | None:
    """Get the agent working on a step in progress, from the conversation's latest reply.

    Args:
        conversation_messages: The conversation's saved messages.
        agents: The agents the next message may be handed to.

    Returns:
        The agent's name, or None when either a step isn't in progress or the agent isn't one of ``agents``.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None:
        return None
    name = parse_metadata_value(latest_reply.model_metadata, "agent_in_progress")
    return name if any(agent.name == name for agent in agents) else None


def get_approved_call_or_none(
    conversation_messages: Sequence[Message], author_message: str
) -> AgentProposedCall | None:
    """Get the call the author approved with ``author_message``, from the conversation's latest reply.

    Args:
        conversation_messages: The conversation's saved messages.
        author_message: The author's message.

    Returns:
        The call saved with the latest reply when ``author_message`` is the Confirm choice, with or without spaces
        around it. Otherwise None, also when the reply has no call or its call can't be read.
    """
    if author_message.strip() != gettext("Confirm"):
        return None
    return get_saved_value_or_none(conversation_messages, "agent_proposed_call", TypeAdapter(AgentProposedCall))


def get_approval_answer_or_none(
    conversation_messages: Sequence[Message], author_message: str, approved_call: AgentProposedCall | None
) -> ApprovalAnswer | None:
    """Get how the author's message answered the question about the call saved with the latest reply.

    Args:
        conversation_messages: The conversation's saved messages.
        author_message: The author's message.
        approved_call: The call the author's message approved, or None.

    Returns:
        - None when the latest reply has no call.
        - Approved when the message approved the call.
        - Cancelled when the message is the Cancel choice, with or without spaces around it.
        - Other for any other message.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None or parse_metadata_value(latest_reply.model_metadata, "agent_proposed_call") is None:
        return None
    if approved_call is not None:
        return ApprovalAnswer.APPROVED
    if author_message.strip() == gettext("Cancel"):
        return ApprovalAnswer.CANCELLED
    return ApprovalAnswer.OTHER


def get_saved_value_or_none[T](conversation_messages: Sequence[Message], key: str, adapter: TypeAdapter[T]) -> T | None:
    """Get one value saved with the latest reply.

    Args:
        conversation_messages: The conversation's saved messages, oldest first.
        key: The value's key in the reply's metadata.
        adapter: The value's type.

    Returns:
        The value, or None when the reply saved none or what it saved can't be read.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None:
        return None
    saved_value = parse_metadata_value(latest_reply.model_metadata, key)
    if saved_value is None:
        return None
    try:
        return adapter.validate_python(saved_value)
    except ValidationError as exc:
        logger.error(
            "Dropping the %s saved with message %s (conversation %s), which can't be read: %s",
            key,
            latest_reply.id,
            latest_reply.conversation_id,
            exc.errors(include_url=False, include_input=False),
        )
        return None


def parse_metadata_value(model_metadata: str | None, key: str) -> Any:
    """The value under ``key`` in a JSON-serialised metadata string, or None when it has none or can't
    be read."""
    if not model_metadata:
        return None
    try:
        metadata = json.loads(model_metadata)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse model_metadata for key %r: %s", key, exc)
        return None
    return metadata.get(key) if isinstance(metadata, dict) else None


def parse_metadata_list(model_metadata: str | None, key: str) -> list[dict[str, Any]] | None:
    """Extract a list value from a JSON-serialised metadata string."""
    value = parse_metadata_value(model_metadata, key)
    return value if isinstance(value, list) else None


def parse_metadata_flag(model_metadata: str | None, key: str) -> bool:
    """Read a boolean from a JSON-serialised metadata string, defaulting to False."""
    return bool(parse_metadata_value(model_metadata, key))
