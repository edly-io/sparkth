"""Administrators read the audit trail through the REST API: a filtered, paginated
listing, the categories it can be filtered by, and a streamed CSV / JSON Lines export,
all gated by ``audit.read``.
Authored with LLM (Claude) assistance."""

import codecs
import csv
import io
import json
from datetime import datetime, timedelta, timezone
from typing import cast

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from sparkth.core.audit.models import AuditEvent
from sparkth.core.models.user import User
from sparkth.core.permissions.models import Group
from sparkth.lib.audit import record_event
from sparkth.lib.audit.context import UserActor
from sparkth.lib.audit.events import (
    AuditChange,
    AuditOutcome,
    AuditTarget,
    GroupRoleAssignedAuditEvent,
    LoginAuditEvent,
    RoleAssignedAuditEvent,
    RoleUnassignedAuditEvent,
    RoleUpdatedAuditEvent,
    WhitelistEntryAddedAuditEvent,
)
from sparkth.lib.testing import AuditEventsFetcher, grant_global_permission

NOW = datetime.now(timezone.utc)
# The seeded rows are all older than this; the role grants a test's setup records are newer.
SEEDED_UNTIL = (NOW - timedelta(hours=1)).isoformat()
ALICE = UserActor(id="7", label="alice")
BOB = UserActor(id="8", label="bob")


async def _seed(session: AsyncSession) -> None:
    await record_event(
        session,
        LoginAuditEvent(outcome=AuditOutcome.SUCCESS, actor=ALICE, occurred_at=NOW - timedelta(days=3)),
    )
    await record_event(
        session,
        LoginAuditEvent(outcome=AuditOutcome.FAILURE, actor=BOB, occurred_at=NOW - timedelta(days=2)),
    )
    await record_event(
        session,
        WhitelistEntryAddedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=ALICE,
            occurred_at=NOW - timedelta(days=1),
            target=AuditTarget(type="whitelist_entry", id="3"),
        ),
    )
    await session.commit()


HISTORY_URL = "/api/v1/audit/history"
ROLE_42 = {"target_type": "role", "target_id": "42"}


async def _seed_role_history(session: AsyncSession) -> None:
    """Record events about role 42, and events about other objects that must stay out of its history."""
    for event in (
        RoleUpdatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=ALICE,
            target=AuditTarget(type="role", id="42"),
            change=AuditChange(old={"name": "grader"}, new={"name": "reviewer"}),
        ),
        RoleAssignedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=ALICE,
            target=AuditTarget(type="user", id="7"),
            change=AuditChange(new={"role_id": 42, "role": "reviewer"}),
        ),
        RoleUnassignedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=BOB,
            target=AuditTarget(type="user", id="7"),
            change=AuditChange(old={"role_id": "42", "role": "reviewer"}),
        ),
        RoleUpdatedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=ALICE,
            target=AuditTarget(type="role", id="43"),
            change=AuditChange(old={"name": "a"}, new={"name": "b"}),
        ),
        RoleAssignedAuditEvent(
            outcome=AuditOutcome.SUCCESS,
            actor=ALICE,
            target=AuditTarget(type="user", id="42"),
            change=AuditChange(new={"role_id": 43, "role": "b"}),
        ),
    ):
        await record_event(session, event)
    await session.commit()


async def _grant(session: AsyncSession, user: User) -> None:
    await grant_global_permission(session, cast(int, user.id), "audit.read")
    await session.commit()


async def test_listing_requires_audit_read(client: AsyncClient, current_user: User) -> None:
    assert (await client.get("/api/v1/audit/events")).status_code == 403
    assert (await client.get("/api/v1/audit/categories")).status_code == 403
    assert (await client.get("/api/v1/audit/events/export")).status_code == 403
    assert (await client.get("/api/v1/audit/events/1")).status_code == 403
    assert (await client.get(HISTORY_URL, params=ROLE_42)).status_code == 403


async def test_lists_newest_first_without_canonical_bytes(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await _seed(session)

    response = await client.get("/api/v1/audit/events", params={"to": SEEDED_UNTIL})

    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["category"] + "." + i["action"] for i in items] == [
        "whitelist.entry_added",
        "auth.login",
        "auth.login",
    ]
    assert items[0]["actor_label"] == "alice"
    assert items[0]["target_id"] == "3"
    assert "canonical_bytes" not in items[0]
    assert response.json()["next_before_id"] is None


async def test_filters_combine(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed(session)

    by_category = await client.get("/api/v1/audit/events", params={"category": "auth", "outcome": "failure"})
    assert [i["actor_id"] for i in by_category.json()["items"]] == ["8"]

    by_actor = await client.get("/api/v1/audit/events", params={"actor_id": "7"})
    assert len(by_actor.json()["items"]) == 2

    window = await client.get(
        "/api/v1/audit/events",
        params={"from": (NOW - timedelta(days=2, hours=1)).isoformat(), "to": NOW.isoformat()},
    )
    assert len(window.json()["items"]) == 2


async def test_paginates_with_before_id(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed(session)

    first = (await client.get("/api/v1/audit/events", params={"limit": 2, "to": SEEDED_UNTIL})).json()
    assert len(first["items"]) == 2
    assert first["next_before_id"] == first["items"][-1]["id"]

    second = (
        await client.get(
            "/api/v1/audit/events", params={"limit": 2, "before_id": first["next_before_id"], "to": SEEDED_UNTIL}
        )
    ).json()
    assert [i["action"] for i in second["items"]] == ["login"]
    assert second["next_before_id"] is None


async def test_rejects_a_range_that_ends_before_it_starts(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)

    response = await client.get(
        "/api/v1/audit/events", params={"from": NOW.isoformat(), "to": (NOW - timedelta(days=1)).isoformat()}
    )

    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert (error["type"], error["msg"]) == ("range_reversed", "'from' must not be after 'to'")


@pytest.mark.parametrize("path", ["/api/v1/audit/events", "/api/v1/audit/events/export"])
@pytest.mark.parametrize("actor_id", ["abc", "0", "-7", "7.5", "07"])
async def test_rejects_an_actor_id_that_is_not_a_user_id(
    client: AsyncClient, session: AsyncSession, current_user: User, path: str, actor_id: str
) -> None:
    await _grant(session, current_user)

    response = await client.get(path, params={"actor_id": actor_id})

    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert (error["loc"], error["type"], error["msg"]) == (
        ["query", "actor_id"],
        "actor_id_invalid",
        "'actor_id' must be a positive whole number",
    )


@pytest.mark.parametrize("path", ["/api/v1/audit/events", "/api/v1/audit/events/export"])
async def test_rejects_an_actor_id_longer_than_the_column(
    client: AsyncClient, session: AsyncSession, current_user: User, path: str
) -> None:
    await _grant(session, current_user)

    response = await client.get(path, params={"actor_id": "1" * 65})

    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert (error["loc"], error["type"]) == (["query", "actor_id"], "string_too_long")


async def test_an_event_shows_every_column_but_the_sealed_bytes(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await _seed(session)

    newest = (await client.get("/api/v1/audit/events")).json()["items"][0]
    event = (await client.get(f"/api/v1/audit/events/{newest['id']}")).json()

    assert set(event) == set(AuditEvent.model_fields) - {"canonical_bytes", "created_at", "updated_at"}


async def test_lists_the_registered_categories(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)

    response = await client.get("/api/v1/audit/categories")

    assert response.status_code == 200
    categories = response.json()
    assert {"audit", "auth", "role", "tool", "whitelist"} <= set(categories)
    assert categories == sorted(set(categories))


async def test_exports_csv_and_records_the_export(
    client: AsyncClient, session: AsyncSession, current_user: User, audit_events: AuditEventsFetcher
) -> None:
    await _grant(session, current_user)
    await _seed(session)

    response = await client.get("/api/v1/audit/events/export", params={"category": "auth"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [r["actor_label"] for r in rows] == ["bob", "alice"]

    exported = (await audit_events())[-1]
    assert (exported.category, exported.action) == ("audit", "exported")
    assert exported.actor_id == str(current_user.id)
    assert exported.new_values == {"format": "csv", "filters": {"category": "auth"}}


@pytest.mark.parametrize("label", ['=HYPERLINK("http://x")', "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
async def test_csv_export_neutralizes_formula_cells(
    client: AsyncClient, session: AsyncSession, current_user: User, label: str
) -> None:
    await _grant(session, current_user)
    await record_event(session, LoginAuditEvent(outcome=AuditOutcome.FAILURE, actor=UserActor(id="9", label=label)))
    await session.commit()

    response = await client.get("/api/v1/audit/events/export", params={"action": "login"})

    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert [r["actor_label"] for r in rows] == ["'" + label]


async def test_csv_export_starts_with_a_utf8_bom(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await record_event(session, LoginAuditEvent(outcome=AuditOutcome.SUCCESS, actor=UserActor(id="9", label="José")))
    await session.commit()

    response = await client.get("/api/v1/audit/events/export", params={"action": "login"})

    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.content.startswith(codecs.BOM_UTF8)
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert list(rows[0])[0] == "id"
    assert [r["actor_label"] for r in rows] == ["José"]


async def test_exports_json_lines(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed(session)

    response = await client.get("/api/v1/audit/events/export", params={"format": "jsonl", "actor_id": "7"})

    assert response.status_code == 200
    assert not response.content.startswith(codecs.BOM_UTF8)
    lines = [json.loads(line) for line in response.text.splitlines()]
    assert [line["action"] for line in lines] == ["entry_added", "login"]


async def test_export_streams_past_one_batch(
    client: AsyncClient, session: AsyncSession, current_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sparkth.services.audit.service.EXPORT_BATCH_SIZE", 2)
    await _grant(session, current_user)
    await _seed(session)

    response = await client.get("/api/v1/audit/events/export", params={"format": "jsonl", "category": "auth"})

    assert [json.loads(line)["actor_label"] for line in response.text.splitlines()] == ["bob", "alice"]
    everything = await client.get("/api/v1/audit/events/export", params={"format": "jsonl", "to": NOW.isoformat()})
    assert len(everything.text.splitlines()) == 3


async def test_export_is_fail_closed_when_the_record_cannot_be_written(
    client: AsyncClient, session: AsyncSession, current_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken_record(*args: object, **kwargs: object) -> None:
        raise SQLAlchemyError("audit unavailable")

    monkeypatch.setattr("sparkth.services.audit.service.record_event_now", broken_record)
    await _grant(session, current_user)
    await _seed(session)

    with pytest.raises(SQLAlchemyError):
        await client.get("/api/v1/audit/events/export", params={"format": "jsonl"})


async def test_export_records_a_failure_when_a_batch_cannot_be_read(
    client: AsyncClient,
    session: AsyncSession,
    current_user: User,
    audit_events: AuditEventsFetcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sparkth.services.audit import service

    read_rows = service._read_rows
    calls = 0

    async def failing_second_batch(
        batch_session: AsyncSession, statement: SelectOfScalar[AuditEvent], *, limit: int, before_id: int | None
    ) -> tuple[list[AuditEvent], int | None]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise SQLAlchemyError("connection lost")
        return await read_rows(batch_session, statement, limit=limit, before_id=before_id)

    monkeypatch.setattr(service, "EXPORT_BATCH_SIZE", 1)
    monkeypatch.setattr(service, "_read_rows", failing_second_batch)
    await _grant(session, current_user)
    await _seed(session)

    with pytest.raises(SQLAlchemyError):
        await client.get("/api/v1/audit/events/export", params={"format": "jsonl"})

    started, failed = (await audit_events())[-2:]
    assert [(e.action, e.outcome) for e in (started, failed)] == [("exported", "success"), ("exported", "failure")]
    assert failed.actor_id == str(current_user.id)
    assert failed.new_values == {"format": "jsonl", "filters": {}}
    assert failed.error_detail is not None and "connection lost" in failed.error_detail


async def test_listing_sends_a_summary_per_row(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed(session)

    item = (await client.get("/api/v1/audit/events")).json()["items"][0]

    assert set(item) == {
        "id",
        "occurred_at",
        "category",
        "action",
        "source",
        "actor_type",
        "actor_id",
        "actor_label",
        "outcome",
        "target_type",
        "target_id",
    }


async def test_reads_one_event_in_full(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed(session)
    newest = (await client.get("/api/v1/audit/events", params={"limit": 1})).json()["items"][0]

    response = await client.get(f"/api/v1/audit/events/{newest['id']}")

    assert response.status_code == 200
    event = response.json()
    assert (event["id"], event["category"], event["action"]) == (newest["id"], "whitelist", "entry_added")
    assert event["target_id"] == "3"


async def test_reading_a_missing_event_is_404(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)

    assert (await client.get("/api/v1/audit/events/999999")).status_code == 404


async def test_history_lists_the_events_that_target_or_name_the_object(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await _seed_role_history(session)

    response = await client.get(HISTORY_URL, params=ROLE_42)

    assert response.status_code == 200
    unassigned, assigned, updated = response.json()["items"]
    assert (unassigned["action"], unassigned["old_values"]) == ("unassigned", {"role_id": "42", "role": "reviewer"})
    assert (assigned["action"], assigned["new_values"]) == ("assigned", {"role_id": 42, "role": "reviewer"})
    assert (updated["action"], updated["target_id"]) == ("updated", "42")
    assert (updated["old_values"], updated["new_values"]) == ({"name": "grader"}, {"name": "reviewer"})


async def test_history_pages_with_before_id(client: AsyncClient, session: AsyncSession, current_user: User) -> None:
    await _grant(session, current_user)
    await _seed_role_history(session)

    first = (await client.get(HISTORY_URL, params={**ROLE_42, "limit": 2})).json()
    second = (await client.get(HISTORY_URL, params={**ROLE_42, "before_id": first["next_before_id"]})).json()

    assert [i["action"] for i in first["items"]] == ["unassigned", "assigned"]
    assert first["next_before_id"] == first["items"][-1]["id"]
    assert [i["action"] for i in second["items"]] == ["updated"]
    assert second["next_before_id"] is None


async def test_history_takes_the_listing_filters(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await _seed_role_history(session)

    by_bob = (await client.get(HISTORY_URL, params={**ROLE_42, "actor_id": BOB.id})).json()["items"]
    too_old = (await client.get(HISTORY_URL, params={**ROLE_42, "to": SEEDED_UNTIL})).json()["items"]

    assert [i["action"] for i in by_bob] == ["unassigned"]
    assert too_old == []


async def test_history_reads_a_target_type_with_an_underscore(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    await _seed(session)

    params = {"target_type": "whitelist_entry", "target_id": "3"}
    items = (await client.get(HISTORY_URL, params=params)).json()["items"]

    assert [i["action"] for i in items] == ["entry_added"]


async def test_history_needs_a_target_type_and_id(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)

    assert (await client.get(HISTORY_URL, params={"target_type": "role"})).status_code == 422
    assert (await client.get(HISTORY_URL, params={"target_id": "42"})).status_code == 422


@pytest.mark.parametrize(
    "params", [{"target_type": 'ro"le', "target_id": "42"}, {"target_type": "role", "target_id": "4\x002"}]
)
async def test_history_refuses_a_target_it_cannot_look_up(
    client: AsyncClient, session: AsyncSession, current_user: User, params: dict[str, str]
) -> None:
    await _grant(session, current_user)

    assert (await client.get(HISTORY_URL, params=params)).status_code == 422


async def test_history_names_the_person_or_group_an_event_targets(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    await _grant(session, current_user)
    sara = User(name="Sara Ahmed", username="sara", email="sara@example.com", hashed_password="x")
    staff = Group(name="CS staff")
    session.add_all([sara, staff])
    await session.flush()
    sara.soft_delete()
    for target in (
        AuditTarget(type="user", id=str(sara.id)),
        AuditTarget(type="group", id=str(staff.id)),
        AuditTarget(type="user", id="999999"),
    ):
        event_type = GroupRoleAssignedAuditEvent if target.type == "group" else RoleAssignedAuditEvent
        await record_event(
            session,
            event_type(
                outcome=AuditOutcome.SUCCESS, actor=ALICE, target=target, change=AuditChange(new={"role_id": 42})
            ),
        )
    await record_event(
        session,
        RoleUpdatedAuditEvent(outcome=AuditOutcome.SUCCESS, actor=ALICE, target=AuditTarget(type="role", id="42")),
    )
    await session.commit()

    items = (await client.get(HISTORY_URL, params=ROLE_42)).json()["items"]

    assert [i["target_label"] for i in items] == [None, None, "CS staff", "Sara Ahmed"]
