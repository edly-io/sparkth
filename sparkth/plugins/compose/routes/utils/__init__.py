import json
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError

from sparkth.lib.log import get_logger
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.planner import ExistingPlan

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


def get_existing_plan_or_none(conversation_messages: Sequence[Message]) -> ExistingPlan | None:
    """Get the existing plan from the conversation's latest reply.

    Args:
        conversation_messages: The conversation's saved messages.

    Returns:
        The plan, or None when the reply has no plan or its plan can't be read.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None:
        return None
    stored = parse_metadata_value(latest_reply.model_metadata, "plan")
    if stored is None:
        return None
    try:
        return TypeAdapter(ExistingPlan).validate_python(stored)
    except ValidationError as exc:
        logger.error(
            "The plan stored with message %s (conversation %s) is not a valid plan; the plan is dropped: %s",
            latest_reply.id,
            latest_reply.conversation_id,
            exc.errors(include_url=False, include_input=False),
        )
        return None


def get_plan_id_awaiting_approval_or_none(conversation_messages: Sequence[Message]) -> str | None:
    """Get the id of the plan that waits for the author's approval, from the conversation's latest reply.

    A plan waits for approval when the latest reply showed it without running any of it.

    Args:
        conversation_messages: The conversation's saved messages.

    Returns:
        The plan's id, or None when the latest reply holds no plan that waits for approval.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    plan = get_existing_plan_or_none(conversation_messages)
    if latest_reply is None or plan is None or plan.current_step != 1 or plan.has_current_step_run:
        return None
    plan_id = parse_metadata_value(latest_reply.model_metadata, "plan_id")
    return plan_id if isinstance(plan_id, str) else None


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
