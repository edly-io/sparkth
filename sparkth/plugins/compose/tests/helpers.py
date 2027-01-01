"""Helpers of the Compose plugin's tests: seeded rows, LMS configs, settings, mocked providers, Google's errors."""

from collections.abc import AsyncGenerator, Callable, Iterator, Sequence
from contextlib import contextmanager
from itertools import chain, repeat
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import aiohttp
import pytest
from google.genai import errors as google_genai_errors
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import BaseModel, Field
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.llm import small_model_for
from sparkth.lib.models import LLMConfig
from sparkth.lib.rag import DocumentChunk, DocumentChunkLink, SectionRef
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import ScriptedChatModel
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import (
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME,
)
from sparkth.plugins.compose.enums import TurnEventType
from sparkth.plugins.compose.lib.constants import REFUSAL_TOOL_NAME
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.planner import PlannedStep, PlannerSetup, TurnRouting

# The route a first message is sent to: it starts a conversation.
START_CONVERSATION_URL = "/api/v1/compose/conversations"

GOOGLE_INVALID_KEY = "Invalid API key. Please check your Google API key in AI Keys."
GOOGLE_UNREACHABLE = "Could not reach Google. Please check your network connection."
GOOGLE_OVERLOADED = "Google API error (503). Please try again."

OPENEDX_CONFIG = {
    "lms_url": "https://lms.example.com",
    "studio_url": "https://studio.example.com",
    "lms_username": "edx-author-7731",
    "lms_password": "edx-pass-9d4c",
}
CANVAS_CONFIG = {"api_url": "https://canvas.example.com", "api_key": "token-abc123"}

# Where the stream processor looks up the function that streams a turn; tests patch a scripted
# turn in here to stand in for the model.
STREAM_TURN = "sparkth.plugins.compose.routes.utils.stream_processor.stream_turn"


async def replay_turn(
    events: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    *,
    planner_setup: PlannerSetup,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stand in for ``stream_turn`` with a turn that streams ``events``.

    Bind the events with ``functools.partial(replay_turn, events)`` and patch the result in at
    :data:`STREAM_TURN`.
    """
    for event in events:
        yield event


class RecordingChatModel(ScriptedChatModel):
    """A scripted chat model that keeps the messages of every call it gets.

    Attributes:
        seen: The messages of each call, in order.
    """

    seen: list[list[BaseMessage]] = Field(default_factory=list)

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        self.seen.append(messages)
        return super()._generate(messages, *args, **kwargs)


def finished_step(reply: str) -> AIMessage:
    """An agent's ``reply`` that reports its step of a plan finished."""
    report = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": "finished"}, "id": "callback"}
    return AIMessage(reply, tool_calls=[report])


def returned_to_planner_step() -> AIMessage:
    """An agent's reply that returns the author's message to the planner."""
    return AIMessage("", tool_calls=[{"name": RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME, "args": {}, "id": "callback"}])


class Picked(BaseModel):
    """The sections an agent picked.

    Attributes:
        sections: The numbers of the picked sections, e.g "1.2".
    """

    sections: list[str]


def create_picked_message() -> AIMessage:
    """Create an agent's reply that gives one picked section as its structured reply."""
    return AIMessage("", tool_calls=[{"name": "Picked", "args": {"sections": ["1.2"]}, "id": "picked"}])


def create_native_picked_message() -> AIMessage:
    """Create an agent's reply that gives one picked section as its structured reply, in the reply's own text."""
    return AIMessage('{"sections": ["1.2"]}')


class BindRecordingChatModel(RecordingChatModel):
    """A recording chat model that keeps the keyword arguments of every ``bind_tools`` call.

    Attributes:
        bound: The keyword arguments of each ``bind_tools`` call, in order.
    """

    bound: list[dict[str, Any]] = Field(default_factory=list)

    def bind_tools(
        self, tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        self.bound.append(kwargs)
        return super().bind_tools(tools, **kwargs)


def answering_model(content: str, total_tokens: int | None = None) -> RecordingChatModel:
    """A chat model that answers every call with ``content``, reporting ``total_tokens`` when given."""
    usage = (
        {"input_tokens": 0, "output_tokens": total_tokens, "total_tokens": total_tokens}
        if total_tokens is not None
        else None
    )
    return RecordingChatModel(messages=repeat(AIMessage(content=content, usage_metadata=usage)))


def _raising(failure: Exception) -> Iterator[AIMessage]:
    raise failure
    yield AIMessage(content="never")


def failing_model(failure: Exception) -> ScriptedChatModel:
    """A chat model whose first call raises ``failure``."""
    return ScriptedChatModel(messages=_raising(failure))


class _PlannerModel(ScriptedChatModel):
    """A scripted planner's model that answers nothing when asked again after an agent's reply, which ends the
    turn."""

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        last = messages[-1]
        if isinstance(last, ToolMessage) and last.status != "error":
            self.messages = chain([AIMessage("")], self.messages)
        return super()._generate(messages, *args, **kwargs)


def planner_model(reply: AIMessage) -> ScriptedChatModel:
    """A planner's model answering every message with ``reply``, whole: the fake drops tool calls when it streams."""
    return _PlannerModel(messages=repeat(reply), disable_streaming=True)


def hand_off(agent: Agent) -> AIMessage:
    """A planner reply handing the message to ``agent``."""
    return AIMessage("", tool_calls=[{"name": agent.name, "args": {"request": "Go ahead."}, "id": "hand_off"}])


def refusal() -> AIMessage:
    """A planner reply refusing the message."""
    return AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "refuse"}])


def planner_answering(reply: AIMessage, agent: Agent) -> PlannerSetup:
    """The planner of a turn offering ``agent`` with no existing plan, whose planner answers every message with
    ``reply``."""
    return PlannerSetup([agent], planner_model(reply), None)


def handing_off_to(agent: Agent) -> PlannerSetup:
    """The planner of a turn with no existing plan, whose planner hands every message to ``agent``."""
    return planner_answering(hand_off(agent), agent)


def planning(provider: Any, reply: AIMessage) -> Callable[..., Any]:
    """Stand in for the route's ``get_provider``: the planner's small model answers every message
    with ``reply``, and every other model is ``provider``'s."""
    return _planning(provider, repeat(reply))


def _planning(provider: Any, replies: Iterator[AIMessage]) -> Callable[..., Any]:
    """Stand in for the route's ``get_provider``: the planner's small model answers with ``replies`` in
    turn, and every other model is ``provider``'s."""
    planner = MagicMock()
    planner.create_llm.return_value = _PlannerModel(messages=replies, disable_streaming=True)

    def get_provider(provider_name: str, api_key: str, model: str, **kwargs: Any) -> Any:
        return planner if model == small_model_for(provider_name) else provider

    return get_provider


async def seed_llm_config(session: AsyncSession, user_id: int) -> int:
    """An active OpenAI key for ``user_id``, committed, returning its id."""
    enc = get_encryption_service(get_settings().ENCRYPTION_KEY)
    config = LLMConfig(
        user_id=user_id,
        name="test-cfg",
        provider="openai",
        model="gpt-4o",
        encrypted_key=enc.encrypt("sk-test"),
        masked_key="sk-***",
        is_active=True,
    )
    session.add(config)
    await session.flush()
    config_id = config.id or 0
    await session.commit()
    return config_id


async def seed_conversation(session: AsyncSession, user_id: int) -> str:
    """An empty conversation for ``user_id``, committed, returning its uuid."""
    conversation = Conversation(user_id=user_id, provider="openai", model="gpt-4o")
    session.add(conversation)
    await session.flush()
    conversation_uuid = str(conversation.uuid)
    await session.commit()
    return conversation_uuid


async def seed_biology_document(session: AsyncSession, user_id: int, chunks: Sequence[tuple[SectionRef, str]]) -> None:
    """Seed document 10, Biology.pdf, ready to be read.

    Args:
        session: The database session to write through.
        user_id: The user who owns the document.
        chunks: The headings and the text of each chunk, in order.
    """
    session.add(Document(id=10, user_id=user_id, name="Biology.pdf", status=DocumentStatus.READY))
    for chunk_id, (section, content) in enumerate(chunks, start=1):
        session.add(DocumentChunk(id=chunk_id, source_name="Biology.pdf", content=content, **section.model_dump()))
        session.add(DocumentChunkLink(document_id=10, chunk_id=chunk_id))
    await session.commit()


@contextmanager
def cap_context_tokens(monkeypatch: pytest.MonkeyPatch, tokens: int) -> Iterator[None]:
    """Cap the tokens each kind of context may take, uploaded files or document sections.

    Args:
        monkeypatch: Sets the cap, and restores it when the test ends.
        tokens: The most tokens each kind may take.
    """
    monkeypatch.setenv("COMPOSE_CONTEXT_TOKEN_CAP", str(tokens))
    get_compose_settings.cache_clear()
    try:
        yield
    finally:
        get_compose_settings.cache_clear()


def build_conversation_turn_url(conversation_uuid: UUID | str) -> str:
    """The route a turn into the conversation with this uuid is sent to."""
    return f"/api/v1/compose/conversations/{conversation_uuid}/turns"


async def stored_messages(session: AsyncSession, conversation_uuid: str) -> list[Message]:
    """The conversation's messages, oldest first, read back from the database."""
    conversation = (
        await session.exec(select(Conversation).where(col(Conversation.uuid) == UUID(conversation_uuid)))
    ).one()
    result = await session.exec(
        select(Message).where(col(Message.conversation_id) == conversation.id).order_by(col(Message.id))
    )
    return list(result.all())


def google_client_error(code: int, status: str, reason: str | None = None) -> google_genai_errors.ClientError:
    """A 4xx as Google's SDK raises it, with an ErrorInfo detail when ``reason`` is given."""
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    return google_genai_errors.ClientError(
        code, {"error": {"code": code, "message": "Request failed.", "status": status, "details": details}}
    )


def wrapped_google_error(cause: google_genai_errors.APIError) -> ChatGoogleGenerativeAIError:
    """What langchain-google-genai raises from a non-streamed call: its own error, Google's as the cause."""
    error = ChatGoogleGenerativeAIError(f"Error calling model 'gemini-2.0-flash' ({cause.status}): {cause}")
    error.__cause__ = cause
    return error


# Google reports a bad key as a 400 whose ErrorInfo reason is API_KEY_INVALID.
GOOGLE_KEY_INVALID = google_client_error(400, "INVALID_ARGUMENT", "API_KEY_INVALID")
GOOGLE_OVERLOADED_ERROR = google_genai_errors.ServerError(
    503, {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}}
)

# What langchain-google-genai raises, with the text the user reads for each: a wrapped 4xx, a raw
# 5xx, and an aiohttp transport failure.
GOOGLE_FAILURES = [
    pytest.param(wrapped_google_error(GOOGLE_KEY_INVALID), GOOGLE_INVALID_KEY, id="google-bad-key"),
    pytest.param(GOOGLE_OVERLOADED_ERROR, GOOGLE_OVERLOADED, id="google-5xx"),
    pytest.param(aiohttp.ClientConnectionError("Connection refused"), GOOGLE_UNREACHABLE, id="google-transport"),
]


def routed(agent: str | None) -> dict[str, Any]:
    """The event of a turn routed to ``agent``, or refused when it is None."""
    return {"type": TurnEventType.ROUTED, "routing": TurnRouting(agent=agent, refused=agent is None)}


def shown_plan(steps: Sequence[PlannedStep]) -> dict[str, Any]:
    """The event of a turn showing the author a plan of ``steps``."""
    return {"type": TurnEventType.PLAN, "steps": list(steps)}


def plan_step(number: int, *, ran: bool) -> dict[str, Any]:
    """The event of a plan's step ``number`` starting, or having run when ``ran``."""
    return {"type": TurnEventType.PLAN_STEP, "number": number, "ran": ran}
