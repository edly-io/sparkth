"""The Compose plugin's analytics event schemas and their registration.

Registration happens in ComposePlugin.__init__, which the plugin loader runs once when
the app is imported — so these tests read the process-wide hook rather than
constructing a second ComposePlugin (which would raise DuplicateEventTypeError).
"""

from dataclasses import FrozenInstanceError
from typing import Any
from unittest.mock import patch

import pytest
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
    ComposeTurnServed,
    ComposeTurnServedV2,
    ComposeTurnServedV3,
    StopPoint,
    ToolOutcome,
    TurnFailureCause,
    record_tool_call,
    record_turn_failed,
    record_turn_served,
)
from sparkth.plugins.compose.analytics.types import AnalyticsAttribution, ServedTurn, StreamedTurn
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


class TestRecordingATurnEvent:
    async def test_record_turn_failed_writes_the_failed_turn(self, analytics_session: AsyncSession) -> None:
        await record_turn_failed(
            conversation_id="conv-1",
            provider="openai",
            model="gpt-4o",
            cause=TurnFailureCause.PROVIDER_API_ERROR,
            streamed=True,
            actor_id="7",
        )

        row = (await analytics_session.execute(select(raw_events))).mappings().one()
        assert (row["event_type"], row["event_version"], row["actor_id"]) == ("compose.turn_failed", 1, "7")
        assert row["payload"] == {
            "conversation_id": "conv-1",
            "provider": "openai",
            "model": "gpt-4o",
            "cause": "provider_api_error",
            "streamed": True,
        }

    async def test_record_turn_served_writes_the_served_turn(self, analytics_session: AsyncSession) -> None:
        attribution = AnalyticsAttribution("conv-2", "anthropic", "claude-sonnet-5", "9")
        served_turn = StreamedTurn(
            tool_call_count=2,
            rag_used=True,
            routing=TurnRouting(agent="course_design"),
            agents=["canvas", "course_design"],
            routed_to_agent_in_progress=True,
            returned_to_planner=True,
            call_proposed=True,
            approval_answer=ApprovalAnswer.APPROVED,
        )
        event_buffer = AnalyticsEventBuffer()
        record_turn_served(event_buffer, attribution, served_turn)
        await event_buffer.flush()

        row = (await analytics_session.execute(select(raw_events))).mappings().one()
        assert (row["event_type"], row["event_version"], row["actor_id"]) == ("compose.turn_served", 3, "9")
        assert row["payload"] == {
            "conversation_id": "conv-2",
            "provider": "anthropic",
            "model": "claude-sonnet-5",
            "streamed": True,
            "rag_used": True,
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

    async def test_record_tool_call_writes_a_success_and_a_failure(self, analytics_session: AsyncSession) -> None:
        attribution = AnalyticsAttribution("conv-2", "anthropic", "claude-sonnet-5", "9")
        event_buffer = AnalyticsEventBuffer()
        with patch("sparkth.plugins.compose.analytics.utils.tool_category", return_value="openedx-course"):
            record_tool_call(event_buffer, attribution, "openedx_create_xblock", None)
            record_tool_call(event_buffer, attribution, "canvas_create_quiz", ToolFailureKind.UPSTREAM)
        await event_buffer.flush()

        rows = (await analytics_session.execute(select(raw_events))).mappings().all()
        assert [(row["event_type"], row["event_version"], row["actor_id"]) for row in rows] == [
            ("compose.tool_invoked", 1, "9")
        ] * 2
        assert [row["payload"] for row in rows] == [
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

    async def test_record_turn_served_says_when_a_turn_was_not_streamed(self, analytics_session: AsyncSession) -> None:
        attribution = AnalyticsAttribution("conv-4", "openai", "gpt-4o", "7")
        served_turn = ServedTurn(
            tool_call_count=0,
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
