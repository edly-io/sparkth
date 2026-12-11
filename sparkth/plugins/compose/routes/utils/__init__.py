import json
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter, ValidationError

from sparkth.lib.log import get_logger
from sparkth.lib.rag import SectionSelection
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.planner import ExistingPlan

logger = get_logger(__name__)


def _get_latest_reply_or_none(conversation_messages: Sequence[Message]) -> Message | None:
    """Get the latest reply, skipping error messages.

    Args:
        conversation_messages: The conversation's saved messages, oldest first.

    Returns:
        The reply, or None when the conversation has none.
    """
    # A failed turn saves its partial reply before the error message, so what it saved is on that reply.
    return next(
        (
            message
            for message in reversed(conversation_messages)
            if message.role == "assistant" and not message.is_error
        ),
        None,
    )


def get_saved_section_selection_or_none(conversation_messages: Sequence[Message]) -> SectionSelection | None:
    """Get the document sections saved in the context of the latest reply.

    Args:
        conversation_messages: The conversation's saved messages, oldest first.

    Returns:
        The sections, or None when the reply saved no context or its context can't be read.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None:
        return None
    saved_context = parse_metadata_value(latest_reply.model_metadata, "context")
    if saved_context is None:
        return None
    try:
        return SectionSelection.model_validate(saved_context)
    except ValidationError as exc:
        logger.error(
            "Dropping the context saved with message %s (conversation %s), which can't be read: %s",
            latest_reply.id,
            latest_reply.conversation_id,
            exc.errors(include_url=False, include_input=False),
        )
        return None


def get_existing_plan_or_none(conversation_messages: Sequence[Message]) -> ExistingPlan | None:
    """Get the plan saved with the latest reply.

    Args:
        conversation_messages: The conversation's saved messages, oldest first.

    Returns:
        The plan, or None when the reply saved none or its plan can't be read.
    """
    latest_reply = _get_latest_reply_or_none(conversation_messages)
    if latest_reply is None:
        return None
    saved_plan = parse_metadata_value(latest_reply.model_metadata, "plan")
    if saved_plan is None:
        return None
    try:
        return TypeAdapter(ExistingPlan).validate_python(saved_plan)
    except ValidationError as exc:
        logger.error(
            "Dropping the plan saved with message %s (conversation %s), which is not a valid plan: %s",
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
