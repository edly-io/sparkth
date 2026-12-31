"""Producer tests for ``compose.rag_search_completed`` on a streamed turn: a step's selection writes a real row.

Each drives ``ComposeStreamProcessor`` with a real attribution and the real analytics database; only the
provider, the chat service and the turn itself are stubbed.
"""

import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timezone
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select as sa_select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.rag import DocumentSections, SectionRef, SectionSelection
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.routes.utils.stream_processor import ComposeStreamProcessor
from sparkth.plugins.compose.tests.conftest import STUB_AGENT
from sparkth.plugins.compose.tests.helpers import STREAM_TURN, handing_off_to, replay_turn, routed

EVENT = "compose.rag_search_completed"
CONVERSATION = uuid.UUID("550e8400-e29b-41d4-a716-446655440000")

# The turns here are replayed, so the planner never runs.
PLANNER = handing_off_to(STUB_AGENT)


@pytest.fixture(autouse=True)
async def _author_is_requesting() -> None:
    """The stream looks the selected documents up as the requesting user."""
    bind_current_user_id(1)


def _selecting_turn(
    section_selection: SectionSelection, tool_name: str | None = None
) -> partial[AsyncGenerator[dict[str, Any], None]]:
    """Replay a step that selects sections, then the reply.

    Args:
        section_selection: The selection the step replies with.
        tool_name: The tool called before the reply, or None for no tool call.

    Returns:
        The stand-in for the streamed turn.
    """
    tool_events = (
        [{"type": "tool_start", "name": tool_name}, {"type": "tool_end", "name": tool_name}] if tool_name else []
    )
    return partial(
        replay_turn,
        [
            routed(STUB_AGENT.name),
            {"type": "structured_reply", "agent": STUB_AGENT.name, "reply": section_selection},
            *tool_events,
            {"type": "token", "content": "Hello"},
        ],
    )


# A search of one document that matched none of its sections.
NOTHING_MATCHED = SectionSelection(documents=[DocumentSections(document_id=10, sections=[])])

# A search of three documents that found four sections.
SECTIONS_FOUND = SectionSelection(
    documents=[
        DocumentSections(
            document_id=10,
            sections=[SectionRef(chapter="Cells", section="Membranes"), SectionRef(chapter="Cells")],
        ),
        DocumentSections(document_id=11, sections=[SectionRef(chapter="Genes")]),
        DocumentSections(document_id=12, sections=[SectionRef(chapter="Tissues")]),
    ]
)


def _provider() -> MagicMock:
    provider = MagicMock()
    provider.model = "gpt-4o"
    return provider


def _service() -> MagicMock:
    service = MagicMock()
    message = MagicMock()
    message.id = 1
    message.created_at = datetime.now(timezone.utc)
    service.add_message = AsyncMock(return_value=message)
    return service


def _conversation() -> MagicMock:
    conversation = MagicMock()
    conversation.id = 1
    conversation.uuid = CONVERSATION
    return conversation


async def _stream(
    service: MagicMock | None = None,
    section_selection: SectionSelection = NOTHING_MATCHED,
    tool_name: str | None = None,
    turn: Callable[..., AsyncGenerator[dict[str, Any], None]] | None = None,
) -> None:
    with patch(STREAM_TURN, turn or _selecting_turn(section_selection, tool_name)):
        async for _ in ComposeStreamProcessor(
            _provider(),
            [{"role": "user", "content": "Create a course"}],
            _conversation(),
            service or _service(),
            1,
            analytics=AnalyticsAttribution("conv-1", "openai", "gpt-4o", "1"),
            planner_setup=PLANNER,
        ).stream():
            pass
    await join_live_tasks()  # the stream task emits after its sentinel


async def _rows(analytics_session: SQLAlchemyAsyncSession, event_type: str = EVENT) -> list[dict[str, Any]]:
    rows = (await analytics_session.execute(sa_select(raw_events))).mappings().all()
    return [dict(r) for r in rows if r["event_type"] == event_type]


async def test_a_step_selection_records_a_search(analytics_session: SQLAlchemyAsyncSession) -> None:
    await _stream()

    [row] = await _rows(analytics_session)
    assert row["actor_id"] == "1"
    assert row["payload"] == {
        "conversation_id": str(CONVERSATION),
        "provider": "openai",
        "result": "empty",
        "chunks_found": 0,
        "document_count": 1,
        "streamed": True,
    }


async def test_a_step_selection_that_found_sections_records_a_search(analytics_session: SQLAlchemyAsyncSession) -> None:
    await _stream(section_selection=SECTIONS_FOUND)

    [row] = await _rows(analytics_session)
    assert row["actor_id"] == "1"
    assert row["payload"] == {
        "conversation_id": str(CONVERSATION),
        "provider": "openai",
        "result": "found",
        "chunks_found": 4,
        "document_count": 3,
        "streamed": True,
    }


async def test_a_selection_that_names_no_document_records_no_search(analytics_session: SQLAlchemyAsyncSession) -> None:
    await _stream(section_selection=SectionSelection(unavailable="No document is attached."))

    assert await _rows(analytics_session) == []


async def test_a_turn_that_fails_after_its_search_records_the_search(
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    async def failing_turn(*_args: Any, **_kwargs: Any) -> AsyncGenerator[dict[str, Any], None]:
        yield routed(STUB_AGENT.name)
        yield {"type": "structured_reply", "agent": STUB_AGENT.name, "reply": NOTHING_MATCHED}
        raise RuntimeError("provider down")

    await _stream(turn=failing_turn)

    assert len(await _rows(analytics_session)) == 1
    assert await _rows(analytics_session, "compose.turn_served") == []


async def test_a_failed_write_leaves_no_error_message(
    analytics_session: SQLAlchemyAsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The write runs after the stream closes, so its failure can't become an error in the transcript."""
    service = _service()
    await analytics_session.execute(text("DROP TABLE raw_events"))
    await analytics_session.commit()

    await _stream(service)

    assert "Failed to write 2 analytics events" in caplog.text
    assert not any(call.kwargs.get("is_error") for call in service.add_message.call_args_list)


async def test_a_failed_tool_event_keeps_the_served_turn_and_loses_the_search(
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    with patch("sparkth.plugins.compose.analytics.utils.tool_category", side_effect=RuntimeError("analytics down")):
        await _stream(tool_name="canvas_create_quiz")

    assert len(await _rows(analytics_session, "compose.turn_served")) == 1
    assert await _rows(analytics_session, "compose.tool_invoked") == []
    assert await _rows(analytics_session) == []
