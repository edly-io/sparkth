"""The Compose plugin's analytics event schemas and their registration.

Registration happens in ComposePlugin.__init__, which the plugin loader runs once when
the app is imported — so these tests read the process-wide hook rather than
constructing a second ComposePlugin (which would raise DuplicateEventTypeError).
"""

import logging
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import BackgroundTasks
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.analytics import AnalyticsEventBuffer, AnalyticsEventSchema, get_event_schema
from sparkth.lib.audit import ToolFailureKind
from sparkth.plugins.compose.analytics import (
    ComposeConversationStarted,
    ComposeMessageSent,
    ComposeToolInvoked,
    ComposeTurnAnalytics,
    ComposeTurnServed,
    ComposeTurnServedV2,
    ComposeTurnServedV3,
    StopPoint,
    ToolOutcome,
    executed_tools_from,
    record_turn_served,
)
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution, ExecutedTool, ServedTurn, StreamedTurn
from sparkth.plugins.compose.detached import join_live_tasks, live_tasks
from sparkth.plugins.compose.enums import ApprovalAnswer
from sparkth.plugins.compose.planner import TurnRouting

ALL_SCHEMAS = [
    ComposeConversationStarted,
    ComposeMessageSent,
    ComposeTurnServed,
    ComposeTurnServedV2,
    ComposeTurnServedV3,
    ComposeToolInvoked,
]


def _schema_id(schema: type[AnalyticsEventSchema]) -> str:
    return f"{schema.event_type}.v{schema.version}"


TURN_SERVED = {
    "actor_id": "7",
    "conversation_id": "abc",
    "provider": "openai",
    "model": "gpt-4o",
    "streamed": True,
    "rag_used": False,
    "tool_call_count": 2,
    "stopped_at": None,
    "agent": None,
    "refused": False,
    "agents": [],
}

# One fully valid payload per schema, so the extra="forbid" test can fail on the
# unexpected key alone rather than on missing required fields.
VALID_PAYLOADS: list[tuple[type[AnalyticsEventSchema], dict[str, Any]]] = [
    (ComposeConversationStarted, {"actor_id": "7", "conversation_id": "abc", "provider": "openai", "model": "gpt-4o"}),
    (
        ComposeMessageSent,
        {
            "actor_id": "7",
            "conversation_id": "abc",
            "provider": "openai",
            "model": "gpt-4o",
            "message_length": 42,
            "has_attachment": False,
        },
    ),
    (ComposeTurnServed, TURN_SERVED),
    (ComposeTurnServedV2, {**TURN_SERVED, "routed_to_agent_in_progress": True, "returned_to_planner": True}),
    (ComposeTurnServedV3, {**TURN_SERVED, "call_proposed": True, "approval_answer": "cancelled"}),
    (
        ComposeToolInvoked,
        {
            "actor_id": "7",
            "conversation_id": "abc",
            "tool_name": "openedx_create_xblock",
            "tool_category": "openedx-course",
            "outcome": "succeeded",
            "failure_kind": None,
        },
    ),
]


@pytest.mark.parametrize("schema", ALL_SCHEMAS, ids=_schema_id)
def test_schema_is_registered_under_its_own_identity(schema: type[AnalyticsEventSchema]) -> None:
    assert get_event_schema(schema.event_type, schema.version) is schema


@pytest.mark.parametrize("schema", ALL_SCHEMAS, ids=_schema_id)
def test_event_types_are_namespaced_compose(schema: type[AnalyticsEventSchema]) -> None:
    assert schema.event_type.startswith("compose.")


def test_conversation_started_payload() -> None:
    event = ComposeConversationStarted(actor_id="7", conversation_id="abc", provider="openai", model="gpt-4o")
    assert event.to_dict()["payload"] == {
        "conversation_id": "abc",
        "provider": "openai",
        "model": "gpt-4o",
    }


def test_message_sent_payload() -> None:
    event = ComposeMessageSent(
        actor_id="7",
        conversation_id="abc",
        provider="openai",
        model="gpt-4o",
        message_length=42,
        has_attachment=False,
    )
    assert event.message_length == 42
    assert event.has_attachment is False


def test_turn_served_payload() -> None:
    event = ComposeTurnServed(
        actor_id="7",
        conversation_id="abc",
        provider="openai",
        model="gpt-4o",
        streamed=True,
        rag_used=False,
        tool_call_count=2,
        stopped_at=None,
        agent="course_design",
        refused=False,
        agents=["course_design"],
    )
    assert event.streamed is True
    assert event.tool_call_count == 2
    assert event.agent == "course_design"


def test_a_version_1_served_turn_is_a_valid_version_2_served_turn() -> None:
    event = ComposeTurnServedV2.model_validate(TURN_SERVED)

    assert event.routed_to_agent_in_progress is False
    assert event.returned_to_planner is False


def test_a_version_2_served_turn_is_a_valid_version_3_served_turn() -> None:
    event = ComposeTurnServedV3.model_validate({**TURN_SERVED, "routed_to_agent_in_progress": True})

    assert event.call_proposed is False
    assert event.approval_answer is None


def test_tool_invoked_payload() -> None:
    event = ComposeToolInvoked(
        actor_id="7",
        conversation_id="abc",
        tool_name="openedx_create_xblock",
        tool_category="openedx-course",
        outcome=ToolOutcome.FAILED,
        failure_kind=ToolFailureKind.AUTH,
    )
    assert event.tool_name == "openedx_create_xblock"
    assert event.tool_category == "openedx-course"
    assert event.model_dump(mode="json")["failure_kind"] == "auth"


@pytest.mark.parametrize(
    ("schema", "payload"), VALID_PAYLOADS, ids=[_schema_id(schema) for schema, _ in VALID_PAYLOADS]
)
def test_schemas_forbid_extra_fields(schema: type[AnalyticsEventSchema], payload: dict[str, Any]) -> None:
    """extra="forbid" on the base class stops a producer smuggling content into a payload.

    Everything but the extra key is valid, so ``extra_forbidden`` must be the *only*
    error raised — a missing-field error would make this pass even without the guard.
    """
    with pytest.raises(ValidationError) as exc_info:
        schema.model_validate({**payload, "unexpected_field": "leak"})

    assert [error["type"] for error in exc_info.value.errors()] == ["extra_forbidden"]


def test_message_length_rejects_a_negative_count() -> None:
    """A producer bug must fail validation rather than silently skew aggregates."""
    with pytest.raises(ValidationError) as exc_info:
        ComposeMessageSent(
            actor_id="7",
            conversation_id="abc",
            provider="openai",
            model="gpt-4o",
            message_length=-1,
            has_attachment=False,
        )

    assert [error["type"] for error in exc_info.value.errors()] == ["greater_than_equal"]


def _turn_served_payload(**overrides: Any) -> dict[str, Any]:
    return {**TURN_SERVED, **overrides}


@pytest.mark.parametrize("field", ["outcome", "failure_kind"])
def test_tool_invoked_requires_its_outcome_fields(field: str) -> None:
    """New writes must carry the keys, so a missing one is a producer bug."""
    payload: dict[str, Any] = {
        "actor_id": "7",
        "conversation_id": "abc",
        "tool_name": "openedx_create_xblock",
        "tool_category": "openedx-course",
        "outcome": "succeeded",
        "failure_kind": None,
    }
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        ComposeToolInvoked(**payload)

    assert [error["type"] for error in exc_info.value.errors()] == ["missing"]


@pytest.mark.parametrize("field", ["stopped_at", "agent", "refused", "agents"])
def test_turn_served_requires_its_outcome_fields(field: str) -> None:
    """New writes must carry the keys, so a missing one is a producer bug."""
    payload = _turn_served_payload()
    del payload[field]

    with pytest.raises(ValidationError) as exc_info:
        ComposeTurnServed(**payload)

    assert [error["type"] for error in exc_info.value.errors()] == ["missing"]


def test_turn_served_accepts_each_stop_point() -> None:
    for stop_point in StopPoint:
        assert ComposeTurnServed(**_turn_served_payload(stopped_at=stop_point)).stopped_at == stop_point


def test_turn_served_rejects_an_unknown_stop_point() -> None:
    with pytest.raises(ValidationError):
        ComposeTurnServed(**_turn_served_payload(stopped_at="later"))


def test_tool_call_count_rejects_a_negative_count() -> None:
    """A producer bug must fail validation rather than silently skew aggregates."""
    with pytest.raises(ValidationError) as exc_info:
        ComposeTurnServed(
            actor_id="7",
            conversation_id="abc",
            provider="openai",
            model="gpt-4o",
            streamed=True,
            rag_used=False,
            tool_call_count=-1,
            stopped_at=None,
            agent=None,
            refused=False,
            agents=[],
        )

    assert [error["type"] for error in exc_info.value.errors()] == ["greater_than_equal"]


def test_attribution_is_frozen() -> None:
    attribution = AnalyticsAttribution("conv-1", "openai", "gpt-4o", "7")
    with pytest.raises(FrozenInstanceError):
        attribution.provider = "changed"  # type: ignore[misc]


class TestExecutedToolsFrom:
    """One normaliser for both turn paths' differently-shaped records."""

    def test_reads_streaming_shape(self) -> None:
        records: list[dict[str, Any]] = [
            {"name": "openedx_create_xblock", "failure": None},
            {"name": "canvas_create_quiz", "failure": ToolFailureKind.AUTH},
        ]
        assert executed_tools_from(records) == [
            ExecutedTool("openedx_create_xblock", None),
            ExecutedTool("canvas_create_quiz", ToolFailureKind.AUTH),
        ]

    def test_reads_non_streaming_shape(self) -> None:
        records = [
            {"tool": "openedx_create_xblock", "tool_input": {"a": 1}, "output": "created"},
            {"tool": "canvas_create_quiz", "tool_input": {}, "output": "ok", "failure": ToolFailureKind.NOT_FOUND},
        ]
        assert executed_tools_from(records) == [
            ExecutedTool("openedx_create_xblock", None),
            ExecutedTool("canvas_create_quiz", ToolFailureKind.NOT_FOUND),
        ]

    def test_returns_only_names_never_inputs_or_outputs(self) -> None:
        """tool_input and output can hold course content — they must never be read."""
        records = [{"tool": "openedx_create_xblock", "tool_input": {"secret": "pii"}, "output": "learner data"}]
        assert executed_tools_from(records) == [ExecutedTool("openedx_create_xblock", None)]

    def test_empty_list_yields_no_names(self) -> None:
        assert executed_tools_from([]) == []

    def test_records_without_a_usable_name_are_dropped(self) -> None:
        assert executed_tools_from([{"tool_input": {}}, {"name": ""}, {"name": None}]) == []

    def test_a_dropped_record_is_logged_with_keys_only(self, caplog: pytest.LogCaptureFixture) -> None:
        """A silent drop would zero tool analytics with no trace if a path renamed its key.

        Only the record's keys may be logged — its values can hold course content.
        """
        record = {"tool_input": {"secret": "pii"}, "output": "learner data"}
        with caplog.at_level(logging.WARNING, logger="sparkth.plugins.compose.analytics.utils"):
            assert executed_tools_from([record]) == []

        assert "tool_input" in caplog.text
        assert "pii" not in caplog.text
        assert "learner data" not in caplog.text

    def test_preserves_order_and_duplicates(self) -> None:
        """Two executions of the same tool are two authoring actions, not one."""
        records = [{"name": "canvas_create_question"}, {"name": "canvas_create_question"}]
        assert executed_tools_from(records) == [ExecutedTool("canvas_create_question", None)] * 2


MOMENT = datetime(2026, 9, 18, 12, 30, tzinfo=timezone.utc)


def _turn_seam(background_tasks: BackgroundTasks) -> ComposeTurnAnalytics:
    return ComposeTurnAnalytics(
        background_tasks=background_tasks,
        conversation_id="conv-1",
        provider="openai",
        model="gpt-4o",
        actor_id="7",
    )


class TestSchedulingATurnEvent:
    """A seam sends one event and builds its payload when the task runs, not at the seam.

    ``schedule_message_sent`` detaches its task; every other seam queues it on
    ``background_tasks``.

    Driven through the seam rather than a per-event emit helper: the seam is the only
    surface a call site touches, and building inside the task is the property that keeps
    a bad payload from reaching the request. Both are only visible from here.

    Every event carries ``occurred_at`` rather than letting the write path default it:
    these all run from tasks that fire after the turn they describe, so a defaulted time
    would stamp a whole turn at the end of it.
    """

    async def test_conversation_started_is_emitted_when_the_queue_runs(self) -> None:
        background_tasks = BackgroundTasks()
        with patch("sparkth.plugins.compose.analytics.utils.emit_event", new_callable=AsyncMock) as emit:
            _turn_seam(background_tasks).schedule_conversation_started(occurred_at=MOMENT)
            emit.assert_not_awaited()  # queued, not awaited: nothing happens until the response is flushed
            await background_tasks()

        emit.assert_awaited_once_with(
            "compose.conversation_started",
            1,
            {"conversation_id": "conv-1", "provider": "openai", "model": "gpt-4o"},
            actor_id="7",
            occurred_at=MOMENT,
        )

    async def test_message_sent_lands_without_the_response(self) -> None:
        """Detached rather than queued, so it lands even when the turn's route raises and
        the response that would run the queue never goes out."""
        background_tasks = BackgroundTasks()
        with patch("sparkth.plugins.compose.analytics.utils.emit_event", new_callable=AsyncMock) as emit:
            _turn_seam(background_tasks).schedule_message_sent(
                message_length=12, has_attachment=True, occurred_at=MOMENT
            )
            assert background_tasks.tasks == []
            await join_live_tasks()

        emit.assert_awaited_once_with(
            "compose.message_sent",
            1,
            {
                "conversation_id": "conv-1",
                "provider": "openai",
                "model": "gpt-4o",
                "message_length": 12,
                "has_attachment": True,
            },
            actor_id="7",
            occurred_at=MOMENT,
        )

    async def test_record_turn_served_records_the_served_turn_then_every_tool(
        self, analytics_session: AsyncSession
    ) -> None:
        attribution = AnalyticsAttribution("conv-2", "anthropic", "claude-sonnet-5", "9")
        served_turn = StreamedTurn(
            executed_tools=[
                ExecutedTool("openedx_create_xblock", None),
                ExecutedTool("canvas_create_quiz", ToolFailureKind.UPSTREAM),
            ],
            occurred_at=MOMENT,
            rag_used=True,
            routing=TurnRouting(agent="course_design"),
            agents=["canvas", "course_design"],
            routed_to_agent_in_progress=True,
            returned_to_planner=True,
            call_proposed=True,
            approval_answer=ApprovalAnswer.APPROVED,
        )
        event_buffer = AnalyticsEventBuffer()
        with patch("sparkth.plugins.compose.analytics.utils.tool_category", return_value="openedx-course"):
            record_turn_served(event_buffer, attribution, served_turn)
        await event_buffer.flush()

        rows = (await analytics_session.execute(select(raw_events))).mappings().all()
        assert [row["event_type"] for row in rows] == [
            "compose.turn_served",
            "compose.tool_invoked",
            "compose.tool_invoked",
        ]
        assert {row["actor_id"] for row in rows} == {"9"}
        times = [row["occurred_at"] for row in rows]
        assert times == sorted(times)
        assert rows[0]["event_version"] == 3
        assert rows[0]["payload"] == {
            "conversation_id": "conv-2",
            "provider": "anthropic",
            "model": "claude-sonnet-5",
            "streamed": True,
            "rag_used": True,
            # Derived from the tool list, so it cannot disagree with the events beside it.
            "tool_call_count": 2,
            "stopped_at": None,
            "agent": "course_design",
            "refused": False,
            "agents": ["canvas", "course_design"],
            "routed_to_agent_in_progress": True,
            "returned_to_planner": True,
            "call_proposed": True,
            "approval_answer": "approved",
        }
        assert [row["payload"] for row in rows[1:]] == [
            {
                "conversation_id": "conv-2",
                "tool_name": "openedx_create_xblock",
                "tool_category": "openedx-course",
                "outcome": "succeeded",
                "failure_kind": None,
            },
            {
                "conversation_id": "conv-2",
                "tool_name": "canvas_create_quiz",
                "tool_category": "openedx-course",
                "outcome": "failed",
                "failure_kind": "upstream",
            },
        ]

    async def test_record_turn_served_without_tools_records_only_the_served_turn(
        self, analytics_session: AsyncSession
    ) -> None:
        attribution = AnalyticsAttribution("conv-4", "openai", "gpt-4o", "7")
        served_turn = ServedTurn(
            executed_tools=[],
            occurred_at=MOMENT,
            rag_used=False,
            routing=TurnRouting(refused=True),
            agents=[],
            routed_to_agent_in_progress=False,
            returned_to_planner=False,
            call_proposed=False,
            approval_answer=None,
        )
        event_buffer = AnalyticsEventBuffer()
        record_turn_served(event_buffer, attribution, served_turn)
        await event_buffer.flush()

        row = (await analytics_session.execute(select(raw_events))).mappings().one()
        assert row["event_type"] == "compose.turn_served"
        assert (row["payload"]["tool_call_count"], row["payload"]["streamed"], row["payload"]["stopped_at"]) == (
            0,
            False,
            None,
        )

    async def test_a_negative_count_raises_in_the_task_and_not_at_the_seam(self) -> None:
        """The non-negative guard fires at the producer, so no skewed row can be written —
        but it must fire in the detached task, not while the request is still running.

        The schema is built by the task rather than by ``schedule_*``, so scheduling a bad
        count is silent and the ``ValidationError`` surfaces in the task, where asyncio logs
        it as an unretrieved task exception, as for ``record_turn_failed``. Were the event
        built at the seam, a skewed count would destroy the turn it only measures.
        """
        background_tasks = BackgroundTasks()
        with patch("sparkth.plugins.compose.analytics.utils.emit_event", new_callable=AsyncMock) as emit:
            _turn_seam(background_tasks).schedule_message_sent(
                message_length=-1, has_attachment=False, occurred_at=MOMENT
            )
            # join_live_tasks swallows task errors, so await the task itself to see this one.
            (task,) = live_tasks
            with pytest.raises(ValidationError):
                await task

        emit.assert_not_awaited()
