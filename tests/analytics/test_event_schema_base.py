from datetime import datetime, timezone
from uuid import UUID

import pytest
from pydantic import ValidationError

from sparkth.core.analytics.schemas import AssessmentSubmitted, UserLoggedIn
from sparkth.core.analytics.schemas.v1 import LoginMethod
from sparkth.lib.analytics import AnalyticsEventSchema


class _Dated(AnalyticsEventSchema):
    event_type = "test.dated"
    version = 1

    due_at: datetime
    course_id: UUID


def test_schemas_declare_identity() -> None:
    assert AssessmentSubmitted.event_type == "assessment.submitted"
    assert AssessmentSubmitted.version == 1
    assert UserLoggedIn.event_type == "user.logged_in"
    assert UserLoggedIn.version == 1


def test_identity_attrs_are_not_pydantic_fields() -> None:
    # event_type / version are ClassVar metadata, not validated payload.
    assert "event_type" not in UserLoggedIn.model_fields
    assert "version" not in UserLoggedIn.model_fields
    # The actual payload field is still present.
    assert "method" in UserLoggedIn.model_fields


def test_subclass_missing_identity_classvars_is_rejected() -> None:
    # __init_subclass__ enforces the identity ClassVars at class-definition time,
    # so a schema that omits them fails on definition — not later at registration.
    with pytest.raises(TypeError, match="_IncompleteEvent"):

        class _IncompleteEvent(AnalyticsEventSchema):
            detail: str  # forgot event_type and version


def test_an_event_becomes_a_row_without_its_actor_and_time_in_the_payload() -> None:
    before = datetime.now(timezone.utc)
    row = UserLoggedIn(actor_id="7", method=LoginMethod.GOOGLE).to_dict()

    assert set(row) == {"occurred_at", "event_type", "event_version", "actor_id", "payload"}
    assert (row["event_type"], row["event_version"], row["actor_id"]) == ("user.logged_in", 1, "7")
    assert row["payload"] == {"method": "google"}
    assert before <= row["occurred_at"] <= datetime.now(timezone.utc)


def test_date_and_uuid_fields_are_text_in_the_payload() -> None:
    course_id = UUID("0193f3a0-0000-7000-8000-000000000001")
    row = _Dated(actor_id="7", due_at=datetime(2026, 9, 18, 9, 15, tzinfo=timezone.utc), course_id=course_id).to_dict()

    assert row["payload"] == {"due_at": "2026-09-18T09:15:00Z", "course_id": str(course_id)}


def test_an_event_without_an_actor_is_rejected() -> None:
    with pytest.raises(ValidationError):
        UserLoggedIn.model_validate({"method": "google"})


def test_a_passed_time_is_rejected() -> None:
    with pytest.raises(TypeError):
        UserLoggedIn(actor_id="7", method=LoginMethod.GOOGLE, occurred_at=datetime(2020, 1, 1, tzinfo=timezone.utc))


def test_a_passed_time_is_rejected_by_model_validate() -> None:
    with pytest.raises(TypeError):
        UserLoggedIn.model_validate({"actor_id": "7", "method": "google", "occurred_at": "2020-01-01T00:00:00Z"})
