"""End-to-end analytics producer tests through the Compose turn routes.

Every test drives the real endpoint and asserts on rows that actually landed in the
analytics database, rather than on a mocked emit helper — the thing worth protecting
is that a real request produces a real row.

Both response paths get their own tests, because each records `turn_served` in its own
place and writes `tool_invoked` with its own flush.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable, Iterable, Iterator, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from itertools import repeat
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from langchain_core.messages import AIMessage
from langchain_core.messages.ai import UsageMetadata
from sqlalchemy import select as sa_select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.analytics import AnalyticsEventBuffer
from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.llm import get_provider, small_model_for
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.rag import SectionRef
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import FakeRedis, ScriptedChatModel
from sparkth.plugins.compose.context.documents.schemas import DocumentSections, SectionSelection
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.lib.constants import REFUSAL_TOOL_NAME
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.planner.types import NonStreamedReply, TurnRouting
from sparkth.plugins.compose.routes.utils.live_turns import request_stop
from sparkth.plugins.compose.tests.conftest import STUB_AGENT, registered_agent
from sparkth.plugins.compose.tests.helpers import (
    START_CONVERSATION_URL,
    STREAM_TURN,
    answering_model,
    build_conversation_turn_url,
    hand_off,
    planning,
    replay_turn,
    returned_to_planner_step,
)


@pytest.fixture(autouse=True)
def _one_write_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Write one buffer at a time.

    The test database has one connection, so a write that ends would roll back another that is not committed.
    """
    lock = asyncio.Lock()
    flush = AnalyticsEventBuffer.flush

    async def flush_alone(event_buffer: AnalyticsEventBuffer) -> None:
        async with lock:
            await flush(event_buffer)

    monkeypatch.setattr(AnalyticsEventBuffer, "flush", flush_alone)


async def _seed_llm_config(session: AsyncSession, user_id: int) -> int:
    """Create an active LLMConfig and return its id."""
    settings = get_settings()
    enc = get_encryption_service(settings.ENCRYPTION_KEY)
    config = LLMConfig(
        user_id=user_id,
        name="test-cfg-analytics",
        provider="openai",
        model="gpt-4o",
        encrypted_key=enc.encrypt("sk-test"),
        masked_key="sk-***",
        is_active=True,
    )
    session.add(config)
    await session.flush()
    config_id = config.id or 0  # capture before expiry
    await session.commit()
    return config_id


async def _seed_conversation(session: AsyncSession, user_id: int, llm_config_id: int) -> str:
    """Create a conversation the request can continue, and return its uuid."""
    conversation = Conversation(
        user_id=user_id,
        provider="openai",
        model="gpt-4o",
        llm_config_id=llm_config_id,
    )
    session.add(conversation)
    await session.flush()
    conversation_uuid = str(conversation.uuid)
    await session.commit()
    return conversation_uuid


async def _events(analytics_session: SQLAlchemyAsyncSession, event_type: str) -> list[dict[str, Any]]:
    """Return payloads of every landed row of one event type, in insertion order."""
    rows = (await analytics_session.execute(sa_select(raw_events))).mappings().all()
    return [row["payload"] for row in rows if row["event_type"] == event_type]


async def _actors(analytics_session: SQLAlchemyAsyncSession, event_type: str) -> list[str]:
    """Return the actor_id of every landed row of one event type, in insertion order."""
    rows = (await analytics_session.execute(sa_select(raw_events))).mappings().all()
    return [row["actor_id"] for row in rows if row["event_type"] == event_type]


def _as_utc(value: datetime) -> datetime:
    """Read a stored timestamp back as UTC-aware.

    SQLite round-trips a ``timezone=True`` column as a naive value, so comparing what
    landed against what was stored would otherwise compare naive with aware and raise.
    """
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _occurred_at(analytics_session: SQLAlchemyAsyncSession, event_type: str) -> list[datetime]:
    """Return the occurred_at of every landed row of one event type, in insertion order."""
    rows = (await analytics_session.execute(sa_select(raw_events))).mappings().all()
    return [_as_utc(row["occurred_at"]) for row in rows if row["event_type"] == event_type]


def _non_streaming_provider(content: str = "Here is your course outline.") -> MagicMock:
    """A provider mock whose model answers ``content``; its ``send_message`` writes conversation titles."""
    provider = MagicMock()
    provider.model = "gpt-4o"
    provider.system_prompt = ""
    provider.create_llm.return_value = answering_model(content)
    provider.send_message = AsyncMock(return_value={"content": content, "metadata": {}})
    return provider


def _get_planner_or_provider(
    planner: MagicMock, provider: MagicMock, provider_name: str, api_key: str, model: str, **kwargs: object
) -> MagicMock:
    """Stand in for the route's ``get_provider``, returning ``planner`` for the small model and ``provider``
    otherwise."""
    return planner if model == small_model_for(provider_name) else provider


# The served turn's event, as the turn's analytics create it.
TURN_SERVED_EVENT = "sparkth.plugins.compose.analytics.utils.ComposeTurnServedV3"


async def _error_message_count(session: AsyncSession) -> int:
    """Count the assistant messages stored with ``is_error`` set."""
    rows = (await session.exec(select(Message).where(col(Message.is_error).is_(True)))).all()
    return len(rows)


async def test_new_conversation_emits_conversation_started(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
        # conversation_title.py resolves its own provider for the title-generation background
        # task it schedules on the same create branch; without this it would reach out to the
        # real provider with the fake test API key.
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": False,
            },
        )

    assert response.status_code == 200

    started = await _events(analytics_session, "compose.conversation_started")
    assert len(started) == 1
    assert started[0] == {
        "conversation_id": str(response.json()["conversation_id"]),
        "provider": "openai",
        "model": "gpt-4o",
    }
    assert await _actors(analytics_session, "compose.conversation_started") == [str(current_user.id)]


async def test_continuing_a_conversation_does_not_re_emit_conversation_started(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """The event marks a conversation beginning, so a second turn must not repeat it."""
    config_id = await _seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await _seed_conversation(session, current_user.id or 1, config_id)

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            build_conversation_turn_url(conversation_uuid),
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Add a module on consent"}],
                "stream": False,
            },
        )

    assert response.status_code == 200
    assert await _events(analytics_session, "compose.conversation_started") == []


async def test_instructor_turn_emits_message_sent(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    question = "Create a course on data privacy"

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": question}],
                "stream": False,
            },
        )

    assert response.status_code == 200

    await join_live_tasks()  # compose.message_sent lands on a detached task
    sent = await _events(analytics_session, "compose.message_sent")
    assert len(sent) == 1
    assert sent[0]["message_length"] == len(question)
    assert sent[0]["has_attachment"] is False
    assert sent[0]["provider"] == "openai"
    assert sent[0]["model"] == "gpt-4o"
    assert sent[0]["conversation_id"] == str(response.json()["conversation_id"])


async def test_only_the_turn_a_file_is_sent_with_emits_message_sent_with_has_attachment(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
    fake_redis: FakeRedis,
) -> None:
    """The file stays with the conversation, but a later turn that brings no file has no attachment."""
    config_id = await _seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await _seed_conversation(session, current_user.id or 1, config_id)
    turns = [
        ("Build a quiz from this syllabus", [{"name": "syllabus.txt", "text": "Week 1: cells"}]),
        ("Make it shorter", []),
    ]

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
    ):
        for text, files in turns:
            response = await client.post(
                build_conversation_turn_url(conversation_uuid),
                json={
                    "llm_config_id": config_id,
                    "messages": [{"role": "user", "content": text}],
                    "files": files,
                    "stream": False,
                },
            )
            assert response.status_code == 200
            await join_live_tasks()  # compose.message_sent lands on a detached task

    sent = await _events(analytics_session, "compose.message_sent")
    assert [event["has_attachment"] for event in sent] == [True, False]


async def test_message_sent_payload_carries_no_message_text(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """A length, never the words. Course content must not reach the analytics store."""
    config_id = await _seed_llm_config(session, current_user.id or 1)
    question = "Draft a lesson about the Schrems II ruling"

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": question}],
                "stream": False,
            },
        )

    assert response.status_code == 200

    await join_live_tasks()  # compose.message_sent lands on a detached task
    sent = await _events(analytics_session, "compose.message_sent")
    assert set(sent[0]) == {
        "conversation_id",
        "provider",
        "model",
        "message_length",
        "has_attachment",
    }
    assert "Schrems" not in str(sent[0])


async def test_assistant_turns_in_the_request_do_not_emit_message_sent(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """A client replaying history sends assistant turns too; only instructor turns count."""
    config_id = await _seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await _seed_conversation(session, current_user.id or 1, config_id)

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            build_conversation_turn_url(conversation_uuid),
            json={
                "llm_config_id": config_id,
                "messages": [
                    {"role": "assistant", "content": "Here is the outline so far."},
                    {"role": "user", "content": "Add a consent module"},
                ],
                "stream": False,
            },
        )

    assert response.status_code == 200

    await join_live_tasks()  # compose.message_sent lands on a detached task
    sent = await _events(analytics_session, "compose.message_sent")
    assert len(sent) == 1
    assert sent[0]["message_length"] == len("Add a consent module")


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.parametrize(
    ("reply", "agent", "refused"),
    [
        (hand_off(STUB_AGENT), STUB_AGENT.name, False),
        (AIMessage("", tool_calls=[{"name": REFUSAL_TOOL_NAME, "args": {}, "id": "c1"}]), None, True),
    ],
    ids=["handed_off", "refused"],
)
@pytest.mark.usefixtures("stub_agent")
async def test_a_served_turn_records_who_answered(
    stream: bool,
    reply: AIMessage,
    agent: str | None,
    refused: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    with (
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            side_effect=planning(_non_streaming_provider("Outline ready."), reply),
        ),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": stream,
            },
        )
        await response.aread()
        await join_live_tasks()

    (served,) = await _events(analytics_session, "compose.turn_served")
    assert (served["agent"], served["refused"]) == (agent, refused)
    assert served["agents"] == ([agent] if agent else [])


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.usefixtures("stub_agent")
async def test_a_served_turn_records_a_message_sent_straight_to_the_agent_in_progress(
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await _seed_conversation(session, current_user.id or 1, config_id)

    with patch(
        "sparkth.plugins.compose.routes.utils.turn.get_provider",
        side_effect=planning(_non_streaming_provider("Who are your learners?"), hand_off(STUB_AGENT)),
    ):
        for message in ("Create a course on data privacy", "Nurses"):
            response = await client.post(
                build_conversation_turn_url(conversation_uuid),
                json={
                    "llm_config_id": config_id,
                    "messages": [{"role": "user", "content": message}],
                    "stream": stream,
                },
            )
            await response.aread()
            await join_live_tasks()

    served = await _events(analytics_session, "compose.turn_served")
    assert [event["routed_to_agent_in_progress"] for event in served] == [False, True]
    assert [event["returned_to_planner"] for event in served] == [False, False]


async def _delete_page(page_url: str) -> str:
    """Delete a page."""
    return "Deleted."


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.parametrize(
    ("author_message", "approval_answer"), [("Confirm", "approved"), ("Cancel", "cancelled"), ("Not yet", "other")]
)
async def test_a_served_turn_records_a_proposed_call_and_the_answer_to_it(
    author_message: str,
    approval_answer: str,
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    conversation_uuid = await _seed_conversation(session, current_user.id or 1, config_id)
    provider = _non_streaming_provider()
    deletion = {"name": "_delete_page", "args": {"page_url": "intro"}, "id": "delete"}
    provider.create_llm.return_value = ScriptedChatModel(
        messages=iter([AIMessage("I'll delete the page.", tool_calls=[deletion]), AIMessage("Understood.")]),
        disable_streaming=True,
    )
    agent = replace(STUB_AGENT, tools=(Tool(_delete_page, approval_required=True),))

    with (
        registered_agent("stub", agent),
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            side_effect=planning(provider, hand_off(STUB_AGENT)),
        ),
    ):
        for message in ("Delete the intro page", author_message):
            response = await client.post(
                build_conversation_turn_url(conversation_uuid),
                json={
                    "llm_config_id": config_id,
                    "messages": [{"role": "user", "content": message}],
                    "stream": stream,
                },
            )
            await response.aread()
            await join_live_tasks()

    served = await _events(analytics_session, "compose.turn_served")
    assert [event["call_proposed"] for event in served] == [True, False]
    assert [event["approval_answer"] for event in served] == [None, approval_answer]
    invoked = await _events(analytics_session, "compose.tool_invoked")
    assert [event["tool_name"] for event in invoked] == (["_delete_page"] if approval_answer == "approved" else [])


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
@pytest.mark.usefixtures("stub_agent")
async def test_a_served_turn_records_a_message_returned_to_the_planner(
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    provider = _non_streaming_provider()
    provider.create_llm.return_value = ScriptedChatModel(
        messages=repeat(returned_to_planner_step()), disable_streaming=True
    )
    # The planner hands the message to the agent, then answers it once the agent returns it.
    planner = MagicMock()
    planner.create_llm.return_value = ScriptedChatModel(
        messages=iter([hand_off(STUB_AGENT), AIMessage("I can't help with the weather.")]), disable_streaming=True
    )

    with (
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            side_effect=partial(_get_planner_or_provider, planner, provider),
        ),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "What's the weather?"}],
                "stream": stream,
            },
        )
        await response.aread()
        await join_live_tasks()

    (served,) = await _events(analytics_session, "compose.turn_served")
    assert served["returned_to_planner"] is True
    assert served["routed_to_agent_in_progress"] is False
    assert await _events(analytics_session, "compose.tool_invoked") == []


async def test_non_streaming_turn_emits_turn_served(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    with (
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            return_value=_non_streaming_provider("Outline ready."),
        ),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": False,
            },
        )

    assert response.status_code == 200

    served = await _events(analytics_session, "compose.turn_served")
    assert len(served) == 1
    assert served[0]["streamed"] is False
    assert served[0]["rag_used"] is False
    assert served[0]["tool_call_count"] == 0
    assert served[0]["stopped_at"] is None
    assert served[0]["provider"] == "openai"
    assert served[0]["model"] == "gpt-4o"
    assert served[0]["conversation_id"] == str(response.json()["conversation_id"])

    # No executions → no authoring-output events.
    assert await _events(analytics_session, "compose.tool_invoked") == []


async def test_each_non_streamed_section_selection_that_names_a_document_emits_a_search(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    cells = DocumentSections(document_id=7, sections=[SectionRef(chapter="Cells"), SectionRef(chapter="DNA")])
    turn = AsyncMock(
        return_value=NonStreamedReply(
            "Here is the lesson.",
            metadata={},
            routing=TurnRouting(),
            agents=(),
            tool_executions=(),
            section_selections=[
                SectionSelection(documents=[cells]),
                SectionSelection(documents=[DocumentSections(document_id=8, sections=[])]),
                SectionSelection(),
            ],
            returned_to_planner=False,
        )
    )

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
        patch("sparkth.plugins.compose.routes.utils.turn.complete_turn", new=turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Write a lesson on cells"}],
                "stream": False,
            },
        )

    assert response.status_code == 200
    searches = await _events(analytics_session, "compose.rag_search_completed")
    assert [(event["result"], event["chunks_found"], event["document_count"]) for event in searches] == [
        ("found", 2, 1),
        ("empty", 0, 1),
    ]
    assert all(event["streamed"] is False for event in searches)


async def test_a_turn_succeeds_when_the_analytics_write_fails(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    await analytics_session.execute(text("DROP TABLE raw_events"))
    await analytics_session.commit()

    with (
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            return_value=_non_streaming_provider("Outline ready."),
        ),
        patch(
            "sparkth.plugins.compose.conversation_title.get_provider",
            return_value=_non_streaming_provider("Data privacy course"),
        ),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": False,
            },
        )
        await join_live_tasks()

    assert response.status_code == 200
    assert response.json()["message"]["content"] == "Outline ready."
    assert (await session.exec(select(Conversation.title))).one() == "Data privacy course"
    # The request's events are the started conversation and the served turn. The sent message is written alone.
    assert "Failed to write 2 analytics events" in caplog.text
    assert "Failed to write 1 analytics events" in caplog.text


def _streaming_provider() -> MagicMock:
    """A provider mock for a streamed turn; the turn's events are scripted at ``STREAM_TURN``."""
    provider = MagicMock()
    provider.model = "gpt-4o"
    provider.system_prompt = ""
    return provider


async def _stopping_mid_answer(
    turn_id: str,
    user_id: int,
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    **planner: Any,
) -> AsyncGenerator[dict[str, Any], None]:
    """A streamed turn whose instructor presses Stop after the first token."""
    yield {"type": "token", "content": "Half a "}
    request_stop(turn_id, user_id)
    yield {"type": "token", "content": "sentence"}
    yield {"type": "token", "content": " that never arrives"}


async def test_streaming_turn_emits_turn_served(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    provider = _streaming_provider()
    turn = partial(
        replay_turn,
        [
            {"type": "tool_start", "name": "canvas_create_quiz"},
            {"type": "tool_end", "name": "canvas_create_quiz"},
            {"type": "tool_start", "name": "canvas_create_question"},
            {"type": "tool_end", "name": "canvas_create_question"},
            {"type": "token", "content": "Quiz created."},
        ],
    )

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=provider),
        patch(STREAM_TURN, turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a quiz on data privacy"}],
                "stream": True,
            },
        )
        # The response is complete once the SSE sentinel is popped, but the analytics writes
        # are attempted after that, on the detached stream task. Joining that task — not the
        # body — is what makes the row assertions below deterministic.
        await join_live_tasks()

    assert response.status_code == 200
    assert "data: " in response.text

    served = await _events(analytics_session, "compose.turn_served")
    assert len(served) == 1
    assert served[0]["streamed"] is True
    assert served[0]["rag_used"] is False
    assert served[0]["tool_call_count"] == 2
    assert served[0]["stopped_at"] is None
    assert served[0]["provider"] == "openai"
    assert served[0]["model"] == "gpt-4o"

    assert await _actors(analytics_session, "compose.turn_served") == [str(current_user.id)]


async def test_streaming_turn_without_tools_emits_zero_count(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    provider = _streaming_provider()
    turn = partial(replay_turn, [{"type": "token", "content": "Here is an outline."}])

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=provider),
        patch(STREAM_TURN, turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on ethics"}],
                "stream": True,
            },
        )
        # The streaming emits run after the sentinel, so join the task before asserting.
        await join_live_tasks()

    assert response.status_code == 200
    assert "data: " in response.text

    served = await _events(analytics_session, "compose.turn_served")
    assert len(served) == 1
    assert served[0]["tool_call_count"] == 0
    assert served[0]["stopped_at"] is None
    assert await _events(analytics_session, "compose.tool_invoked") == []


async def test_a_turn_stopped_mid_stream_records_where_it_stopped(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)
    turn_id = str(uuid4())

    provider = _streaming_provider()
    turn = partial(_stopping_mid_answer, turn_id, current_user.id or 1)

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=provider),
        patch(STREAM_TURN, turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on ethics"}],
                "stream": True,
                "turn_id": turn_id,
            },
        )
        await join_live_tasks()

    assert response.status_code == 200

    rows = [
        row
        for row in (await analytics_session.execute(sa_select(raw_events))).mappings().all()
        if row["event_type"] == "compose.turn_served"
    ]
    assert [row["event_version"] for row in rows] == [3]
    assert rows[0]["payload"]["stopped_at"] == "streaming"


async def test_streaming_analytics_failure_does_not_corrupt_the_conversation(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """A failed streaming analytics write stays off the stream and out of the transcript.

    The streaming emits run on the detached stream task, which wraps the whole response
    in ``except BaseException`` and turns anything caught into an ``is_error`` assistant
    row plus an error SSE. Emitted inside that guard, a broken analytics database would
    make a successfully delivered reply render as a failure and leave a fake error
    message in the conversation forever. The emits therefore run after the guard and
    after the stream has closed, where a failure is unhandled on that task and reaches
    neither the client nor the database.

    The mock carries the one positive assertion: without it every check here
    is an absence, and a seam that never recorded at all would satisfy them just as well
    as one that recorded safely outside the guard.
    """
    config_id = await _seed_llm_config(session, current_user.id or 1)

    provider = _streaming_provider()
    turn = partial(replay_turn, [{"type": "token", "content": "Here is an outline."}])

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=provider),
        patch(STREAM_TURN, turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
        patch(TURN_SERVED_EVENT, side_effect=RuntimeError("analytics exploded")) as failing_event,
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on ethics"}],
                "stream": True,
            },
        )
        assert response.status_code == 200
        body = response.text
        # The emits are attempted only once the stream is closed, on the detached task.
        await join_live_tasks()

    # The streaming seam really did try to write, and failed — the absences below are the
    # consequences of that failure being contained, not of nothing having happened.
    failing_event.assert_called_once()
    assert '"error"' not in body
    assert "Here is an outline." in body
    assert await _error_message_count(session) == 0


async def test_a_streamed_turn_timestamps_its_events_in_the_order_they_happened(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """occurred_at is when the thing happened, not when the row was written.

    This is the regression test for the ordering the events used to land in. Route
    events are queued on Starlette's background queue, which runs only after the whole
    response has been sent — so on a streamed turn they were written *after* the
    served event that the stream's own task wrote the moment the stream closed. Every
    row was stamped at write time, so a conversation appeared to start after the reply it
    produced.

    Each event takes its time when it is created, so the order holds however late the
    request's events are written.
    """
    config_id = await _seed_llm_config(session, current_user.id or 1)

    provider = _streaming_provider()
    turn = partial(
        replay_turn,
        [
            {"type": "token", "content": "Quiz created."},
        ],
    )

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=provider),
        patch(STREAM_TURN, turn),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a quiz on data privacy"}],
                "stream": True,
            },
        )
        await join_live_tasks()

    assert response.status_code == 200

    (started,) = await _occurred_at(analytics_session, "compose.conversation_started")
    (sent,) = await _occurred_at(analytics_session, "compose.message_sent")
    (served,) = await _occurred_at(analytics_session, "compose.turn_served")

    assert started <= sent < served, (
        f"a conversation must not start after the reply it produced: started={started} sent={sent} served={served}"
    )


async def test_event_times_are_not_before_the_rows_they_describe(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    config_id = await _seed_llm_config(session, current_user.id or 1)

    with (
        patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_non_streaming_provider()),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a course on data privacy"}],
                "stream": False,
            },
        )

    assert response.status_code == 200

    conversation_uuid = UUID(response.json()["conversation_id"])
    conversation = (await session.exec(select(Conversation).where(col(Conversation.uuid) == conversation_uuid))).one()
    stored_messages = (await session.exec(select(Message).where(col(Message.conversation_id) == conversation.id))).all()
    instructor_turn = next(message for message in stored_messages if message.role == "user")

    await join_live_tasks()  # compose.message_sent lands on a detached task
    (started,) = await _occurred_at(analytics_session, "compose.conversation_started")
    (sent,) = await _occurred_at(analytics_session, "compose.message_sent")

    assert _as_utc(conversation.created_at) <= started
    assert _as_utc(instructor_turn.created_at) <= sent


async def create_page(title: str) -> dict[str, Any]:
    """Create a page."""
    return {"page_id": 1, "title": title}


async def publish_page(title: str) -> dict[str, Any]:
    """Publish a page."""
    # Longer than the 500 characters the non-streaming path keeps of a tool's output, so a
    # classification read from the truncated copy would see unparseable text.
    return {"error": {"status_code": 401, "message": "Invalid access token. " + "x" * 600}}


async def delete_page(title: str) -> dict[str, Any]:
    """Delete a page."""
    raise ValueError("the LMS went away")


def _create_tool_call_reply(*handlers: Callable[..., Any]) -> AIMessage:
    """Create a model reply that asks for one call of each tool.

    Args:
        handlers: The tools to call, in order.

    Returns:
        The reply.
    """
    return AIMessage(
        content="",
        tool_calls=[
            {"name": handler.__name__, "args": {"title": "Data Privacy"}, "id": f"call_{index}"}
            for index, handler in enumerate(handlers)
        ],
    )


def _call_a_tool_then_fail() -> Iterator[AIMessage]:
    """Give the replies of a model that asks for one tool call, then fails.

    Returns:
        The replies, the second of which raises.
    """
    yield _create_tool_call_reply(create_page)
    raise RuntimeError("the model went away")


async def _run_tool_turn(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    replies: Iterable[AIMessage],
    handlers: Sequence[Callable[..., Any]],
    *,
    stream: bool,
    turn_id: str | None = None,
) -> Response:
    """Run one turn of an agent with real tools, and wait for its analytics.

    Args:
        client: The client that sends the turn.
        current_user: The user who sends the turn.
        session: The database session the AI key is saved with.
        replies: The replies of the agent's model, in order.
        handlers: The agent's tools.
        stream: Whether the reply is streamed.
        turn_id: The id the turn can be stopped by, or None.

    Returns:
        The response of the turn.
    """
    config_id = await _seed_llm_config(session, current_user.id or 1)
    provider = get_provider("openai", api_key="sk-test", model="gpt-4o")
    llm = ScriptedChatModel(messages=iter(replies), disable_streaming=True)
    agent = replace(STUB_AGENT, tools=tuple(Tool(handler) for handler in handlers))

    with (
        registered_agent("stub", agent),
        patch.object(provider, "_create_llm", lambda streaming=False, callbacks=None: llm),
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider", side_effect=planning(provider, hand_off(agent))
        ),
        patch("sparkth.plugins.compose.conversation_title.get_provider", return_value=_non_streaming_provider()),
    ):
        response = await client.post(
            START_CONVERSATION_URL,
            json={
                "llm_config_id": config_id,
                "messages": [{"role": "user", "content": "Create a page on data privacy"}],
                "stream": stream,
                "turn_id": turn_id,
            },
        )
        await join_live_tasks()
    return response


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_tool_invoked_records_whether_each_call_succeeded(
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    """Real tools of an agent through the real provider: a success, a returned error, and a raise."""
    handlers = (create_page, publish_page, delete_page)
    usage = UsageMetadata(input_tokens=1, output_tokens=1, total_tokens=2)
    replies = [_create_tool_call_reply(*handlers), AIMessage(content="Done.", usage_metadata=usage)]

    response = await _run_tool_turn(client, current_user, session, replies, handlers, stream=stream)

    assert response.status_code == 200
    rows = (await analytics_session.execute(sa_select(raw_events))).mappings().all()
    invoked = [row for row in rows if row["event_type"] == "compose.tool_invoked"]
    assert {(row["event_version"], row["actor_id"]) for row in invoked} == {(1, str(current_user.id))}
    assert [
        (row["payload"]["tool_name"], row["payload"]["outcome"], row["payload"]["failure_kind"]) for row in invoked
    ] == [
        ("create_page", "succeeded", None),
        ("publish_page", "failed", "auth"),
        ("delete_page", "failed", "unknown"),
    ]
    (served,) = await _events(analytics_session, "compose.turn_served")
    assert served["tool_call_count"] == 3
    # The error message and the tool's arguments never reach a payload.
    for row in invoked:
        assert set(row["payload"]) == {"conversation_id", "tool_name", "tool_category", "outcome", "failure_kind"}
    assert "Invalid access token" not in str([row["payload"] for row in invoked])
    assert "Data Privacy" not in str([row["payload"] for row in invoked])


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_tool_event_is_timed_when_its_tool_finishes(
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    second_tool_start_times: list[datetime] = []

    async def update_page(title: str) -> str:
        """Update a page."""
        second_tool_start_times.append(datetime.now(timezone.utc))
        return title

    handlers = (create_page, update_page)

    await _run_tool_turn(
        client, current_user, session, [_create_tool_call_reply(*handlers), AIMessage("Done.")], handlers, stream=stream
    )

    first, second = await _occurred_at(analytics_session, "compose.tool_invoked")
    (served,) = await _occurred_at(analytics_session, "compose.turn_served")
    assert first <= second_tool_start_times[0] <= second <= served


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_a_failed_turn_records_the_tools_that_ran(
    stream: bool,
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    await _run_tool_turn(client, current_user, session, _call_a_tool_then_fail(), [create_page], stream=stream)

    assert [event["tool_name"] for event in await _events(analytics_session, "compose.tool_invoked")] == ["create_page"]
    assert len(await _events(analytics_session, "compose.turn_failed")) == 1
    assert await _events(analytics_session, "compose.turn_served") == []


async def test_a_turn_stopped_while_a_tool_runs_records_that_tool_once(
    client: AsyncClient,
    current_user: User,
    session: AsyncSession,
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    turn_id = str(uuid4())

    async def create_page_during_stop(title: str) -> str:
        """Create a page while the author stops the turn."""
        request_stop(turn_id, current_user.id or 1)
        return title

    replies = [_create_tool_call_reply(create_page_during_stop, create_page), AIMessage("Never written.")]

    await _run_tool_turn(
        client, current_user, session, replies, [create_page_during_stop, create_page], stream=True, turn_id=turn_id
    )

    assert [event["tool_name"] for event in await _events(analytics_session, "compose.tool_invoked")] == [
        "create_page_during_stop"
    ]
    (served,) = await _events(analytics_session, "compose.turn_served")
    assert (served["stopped_at"], served["tool_call_count"]) == ("streaming", 1)
