"""Tests for the compose activity read: ``get_compose_activity`` and ``GET /api/v1/compose/analytics/activity``."""

import json
from datetime import date, datetime, timezone
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.models import raw_events
from sparkth.lib.analytics import AnalyticsEventSchema, Bucket, get_event_schema, summarize
from sparkth.lib.audit import ToolFailureKind
from sparkth.lib.models import User
from sparkth.lib.permissions import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE, revoke_role
from sparkth.lib.permissions.scopes import GLOBAL, PLUGIN, USER
from sparkth.lib.testing import AuditEventsFetcher, grant_global_permission, grant_permission_at_scope
from sparkth.plugins.compose.analytics import (
    ComposeRagSearchCompleted,
    ComposeScopeClassified,
    ComposeToolInvoked,
    ComposeTurnFailed,
    ScopeVerdict,
    SearchResult,
    ToolOutcome,
    TurnFailureCause,
)
from sparkth.plugins.compose.analytics.reads import ComposeActivityPoint, get_compose_activity
from sparkth.plugins.compose.constants import COMPOSE_PLUGIN_NAME

URL = "/api/v1/compose/analytics/activity"

_PAYLOADS: dict[str, dict[str, Any]] = {
    "compose.conversation_started": {"conversation_id": "c", "provider": "openai", "model": "m"},
    "compose.message_sent": {
        "conversation_id": "c",
        "provider": "openai",
        "model": "m",
        "message_length": 5,
        "has_attachment": False,
    },
    "compose.document_attached": {"conversation_id": "c", "document_id": 1, "source": "explicit"},
    "compose.document_detached": {"conversation_id": "c", "document_id": 1, "seconds_attached": 3},
}


def _at(day: str, hour: int = 12) -> datetime:
    return datetime.fromisoformat(day).replace(hour=hour, tzinfo=timezone.utc)


async def _insert(session: SQLAlchemyAsyncSession, event: AnalyticsEventSchema, occurred_at: datetime) -> None:
    await session.execute(raw_events.insert().values({**event.to_dict(), "occurred_at": occurred_at}))
    await session.commit()


async def _seed(session: SQLAlchemyAsyncSession, event_type: str, occurred_at: datetime) -> None:
    event = get_event_schema(event_type, 1)(actor_id="1", **_PAYLOADS[event_type])
    await _insert(session, event, occurred_at)


async def _seed_tool(
    session: SQLAlchemyAsyncSession, occurred_at: datetime, tool_name: str, outcome: str = "succeeded"
) -> None:
    event = ComposeToolInvoked(
        actor_id="1",
        conversation_id="c",
        tool_name=tool_name,
        tool_category="lms",
        outcome=ToolOutcome(outcome),
        failure_kind=None if outcome == "succeeded" else ToolFailureKind.UNKNOWN,
    )
    await _insert(session, event, occurred_at)


async def _seed_failed_turn(session: SQLAlchemyAsyncSession, occurred_at: datetime, cause: str) -> None:
    event = ComposeTurnFailed(
        actor_id="1", conversation_id="c", provider="openai", model="m", cause=TurnFailureCause(cause), streamed=True
    )
    await _insert(session, event, occurred_at)


async def _seed_pre_outcome_tool(session: SQLAlchemyAsyncSession, occurred_at: datetime, tool_name: str) -> None:
    """A tool row as written before tool outcomes were recorded: no ``outcome`` key."""
    stamp = occurred_at.strftime("%Y-%m-%d %H:%M:%S")
    await session.execute(
        text(
            "INSERT INTO raw_events (occurred_at, received_at, event_type, event_version, actor_id, payload)"
            " VALUES (:at, :at, 'compose.tool_invoked', 1, '1', :payload)"
        ),
        {"at": stamp, "payload": json.dumps({"conversation_id": "c", "tool_name": tool_name, "tool_category": "lms"})},
    )
    await session.commit()


async def test_counts_each_event_type_per_day(analytics_session: SQLAlchemyAsyncSession) -> None:
    for event_type in _PAYLOADS:
        await _seed(analytics_session, event_type, _at("2026-03-02"))
    await _seed(analytics_session, "compose.message_sent", _at("2026-03-02", 23))
    await _seed(analytics_session, "compose.message_sent", _at("2026-03-03", 0))

    result = await get_compose_activity(analytics_session, date(2026, 3, 1), date(2026, 3, 31), Bucket.day)

    assert result == [
        ComposeActivityPoint(bucket="2026-03-02", event_type="compose.conversation_started", event_count=1),
        ComposeActivityPoint(bucket="2026-03-02", event_type="compose.document_attached", event_count=1),
        ComposeActivityPoint(bucket="2026-03-02", event_type="compose.document_detached", event_count=1),
        ComposeActivityPoint(bucket="2026-03-02", event_type="compose.message_sent", event_count=2),
        ComposeActivityPoint(bucket="2026-03-03", event_type="compose.message_sent", event_count=1),
    ]


async def test_dimension_is_tool_name_or_cause_and_outcome_splits_tools(
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    await _seed_tool(analytics_session, _at("2026-03-02"), "create_course")
    await _seed_tool(analytics_session, _at("2026-03-02"), "create_course", outcome="failed")
    await _seed_tool(analytics_session, _at("2026-03-02"), "create_course")
    await _seed_pre_outcome_tool(analytics_session, _at("2026-03-02"), "create_course")
    await _seed_failed_turn(analytics_session, _at("2026-03-02"), "provider_api_error")

    result = await get_compose_activity(analytics_session, date(2026, 3, 2), date(2026, 3, 2), Bucket.day)

    assert result == [
        ComposeActivityPoint(
            bucket="2026-03-02", event_type="compose.tool_invoked", dimension="create_course", event_count=1
        ),
        ComposeActivityPoint(
            bucket="2026-03-02",
            event_type="compose.tool_invoked",
            dimension="create_course",
            outcome="failed",
            event_count=1,
        ),
        ComposeActivityPoint(
            bucket="2026-03-02",
            event_type="compose.tool_invoked",
            dimension="create_course",
            outcome="succeeded",
            event_count=2,
        ),
        ComposeActivityPoint(
            bucket="2026-03-02", event_type="compose.turn_failed", dimension="provider_api_error", event_count=1
        ),
    ]


async def test_activity_counts_searches_by_result(analytics_session: SQLAlchemyAsyncSession) -> None:
    for result, chunks in ((SearchResult.FOUND, 3), (SearchResult.EMPTY, 0), (SearchResult.EMPTY, 0)):
        event = ComposeRagSearchCompleted(
            actor_id="1",
            conversation_id="c",
            provider="openai",
            result=result,
            chunks_found=chunks,
            document_count=1,
            streamed=True,
        )
        await _insert(analytics_session, event, _at("2026-03-02"))

    points = await get_compose_activity(analytics_session, date(2026, 3, 1), date(2026, 3, 31), Bucket.month)

    assert [(p.event_type, p.dimension, p.event_count) for p in points] == [
        ("compose.rag_search_completed", "empty", 2),
        ("compose.rag_search_completed", "found", 1),
    ]


async def test_week_buckets_start_monday_and_month_buckets_the_first(analytics_session: SQLAlchemyAsyncSession) -> None:
    # 2025-12-29 is a Monday; that week runs to Sunday 2026-01-04.
    for day in ("2025-12-29", "2026-01-04", "2026-01-05"):
        await _seed(analytics_session, "compose.message_sent", _at(day))

    weeks = await get_compose_activity(analytics_session, date(2025, 12, 1), date(2026, 1, 31), Bucket.week)
    months = await get_compose_activity(analytics_session, date(2025, 12, 1), date(2026, 1, 31), Bucket.month)

    assert [(p.bucket, p.event_count) for p in weeks] == [("2025-12-29", 2), ("2026-01-05", 1)]
    assert [(p.bucket, p.event_count) for p in months] == [("2025-12-01", 1), ("2026-01-01", 2)]


async def test_range_is_inclusive_on_both_ends(analytics_session: SQLAlchemyAsyncSession) -> None:
    for at in (_at("2026-02-28", 23), _at("2026-03-01", 0), _at("2026-03-10", 23), _at("2026-03-11", 0)):
        await _seed(analytics_session, "compose.message_sent", at)

    result = await get_compose_activity(analytics_session, date(2026, 3, 1), date(2026, 3, 10), Bucket.day)

    assert [p.bucket for p in result] == ["2026-03-01", "2026-03-10"]


async def test_ignores_events_outside_the_activity_set(analytics_session: SQLAlchemyAsyncSession) -> None:
    event = ComposeScopeClassified(
        actor_id="1",
        conversation_id="c",
        provider="openai",
        classifier_model="m",
        verdict=ScopeVerdict.IN_SCOPE,
        history_turns=0,
        attachment_count=0,
        query_length=3,
    )
    await _insert(analytics_session, event, _at("2026-03-02"))

    assert await get_compose_activity(analytics_session, date(2026, 3, 1), date(2026, 3, 31), Bucket.day) == []


async def test_orders_null_dimension_and_outcome_first(analytics_session: SQLAlchemyAsyncSession) -> None:
    await _seed_tool(analytics_session, _at("2026-03-02"), "createa")
    await _seed_tool(analytics_session, _at("2026-03-02"), "create_x")
    await _seed_pre_outcome_tool(analytics_session, _at("2026-03-02"), "create_x")

    result = await get_compose_activity(analytics_session, date(2026, 3, 2), date(2026, 3, 2), Bucket.day)

    assert [(p.dimension, p.outcome) for p in result] == [
        ("create_x", None),
        ("create_x", "succeeded"),
        ("createa", "succeeded"),
    ]


async def _as_reader(session: AsyncSession, user: User) -> None:
    session.add(user)
    await session.flush()
    await grant_global_permission(session, 1, "analytics.read")
    await session.commit()


async def test_endpoint_returns_points_for_permitted_user(
    client: AsyncClient, current_user: User, session: AsyncSession, analytics_session: SQLAlchemyAsyncSession
) -> None:
    await _as_reader(session, current_user)
    await _seed_tool(analytics_session, _at("2026-03-02"), "create_course")

    response = await client.get(URL, params={"from": "2026-03-01", "to": "2026-03-31", "bucket": "week"})

    assert response.status_code == 200
    assert response.json() == [
        {
            "bucket": "2026-03-02",
            "event_type": "compose.tool_invoked",
            "dimension": "create_course",
            "outcome": "succeeded",
            "event_count": 1,
        }
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-03-10", "to": "2026-03-09"},
        {"from": "2025-01-01", "to": "2026-01-02"},
        {"from": "2026-03-01", "to": "2026-03-31", "bucket": "year"},
    ],
    ids=["from-after-to", "span-367-days", "unknown-bucket"],
)
async def test_endpoint_rejects_invalid_query(
    client: AsyncClient, current_user: User, session: AsyncSession, params: dict[str, str]
) -> None:
    await _as_reader(session, current_user)

    response = await client.get(URL, params=params)

    assert response.status_code == 422


async def test_endpoint_forbidden_without_permission(client: AsyncClient, current_user: User) -> None:
    response = await client.get(URL, params={"from": "2026-03-01", "to": "2026-03-31"})

    assert response.status_code == 403


async def test_endpoint_requires_authentication(client: AsyncClient) -> None:
    response = await client.get(URL, params={"from": "2026-03-01", "to": "2026-03-31"})

    assert response.status_code == 401


async def test_endpoint_allows_a_grant_at_the_compose_plugin_only(
    client: AsyncClient, current_user: User, session: AsyncSession
) -> None:
    session.add(current_user)
    await session.flush()
    await revoke_role(1, PLUGIN_USER_ROLE, GLOBAL, None, session)
    await revoke_role(1, SPARKTH_USER_ROLE, USER, "1", session)
    await grant_permission_at_scope(session, 1, "analytics.read", PLUGIN, COMPOSE_PLUGIN_NAME)
    await session.commit()

    response = await client.get(URL, params={"from": "2026-03-01", "to": "2026-03-31"})

    assert response.status_code == 200


async def test_endpoint_denies_a_grant_at_another_plugin(
    client: AsyncClient, current_user: User, session: AsyncSession, audit_events: AuditEventsFetcher
) -> None:
    session.add(current_user)
    await session.flush()
    await grant_permission_at_scope(session, 1, "analytics.read", PLUGIN, "slack")
    await session.commit()

    response = await client.get(URL, params={"from": "2026-03-01", "to": "2026-03-31"})

    assert response.status_code == 403
    (event,) = await audit_events()
    assert event.action == "denied"
    assert event.target_id == "analytics.read"
    assert event.error_detail == f"scope=plugin:{COMPOSE_PLUGIN_NAME}"


async def test_compose_figures_count_their_event_type_for_both_periods(
    analytics_session: SQLAlchemyAsyncSession,
) -> None:
    await _seed(analytics_session, "compose.conversation_started", _at("2026-03-12"))
    await _seed(analytics_session, "compose.message_sent", _at("2026-03-12"))
    await _seed(analytics_session, "compose.message_sent", _at("2026-03-13"))
    await _seed(analytics_session, "compose.message_sent", _at("2026-03-05"))  # previous period

    rows = await summarize(analytics_session, date(2026, 3, 11), date(2026, 3, 20))

    chat = {r.key: (r.label, r.view, r.plugin, r.current, r.previous) for r in rows if r.plugin == "compose"}
    assert chat == {
        "compose.conversations": ("Conversations started", "authoring", "compose", 1, 0),
        "compose.messages": ("Messages sent", "authoring", "compose", 2, 1),
        "compose.tool_calls": ("Tool calls", "authoring", "compose", 0, 0),
        "compose.failed_turns": ("Messages failed", "authoring", "compose", 0, 0),
    }
    assert [r.key for r in rows if r.plugin == "compose"] == list(chat)  # in their own order
