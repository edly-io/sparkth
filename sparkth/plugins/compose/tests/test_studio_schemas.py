"""Tests for the draft contracts of Compose inside Open edX Studio."""

import pytest
from pydantic import ValidationError

from sparkth.plugins.compose.studio_schemas import BlockChange, ChangeSetEvent, StudioTurnContext

COURSE_KEY = "course-v1:Acme+BIO101+2027"
UNIT_KEY = "block-v1:Acme+BIO101+2027+type@vertical+block@abc"


def test_a_context_needs_only_the_site_course_and_surface() -> None:
    context = StudioTurnContext.model_validate({"site_id": "edly-acme", "course_key": COURSE_KEY, "surface": "outline"})

    assert context.block_key is None
    assert context.selected_block_keys == []


def test_a_unit_context_carries_the_unit_and_the_selection() -> None:
    context = StudioTurnContext.model_validate(
        {
            "site_id": "edly-acme",
            "course_key": COURSE_KEY,
            "surface": "unit",
            "block_key": UNIT_KEY,
            "selected_block_keys": ["block-v1:Acme+BIO101+2027+type@html+block@def"],
        }
    )

    assert context.surface == "unit"
    assert context.block_key == UNIT_KEY
    assert len(context.selected_block_keys) == 1


@pytest.mark.parametrize(
    "changes",
    [{"surface": "library"}, {"unexpected": True}, {"site_id": ""}],
    ids=["unknown-surface", "unknown-field", "empty-site"],
)
def test_a_context_that_does_not_fit_the_contract_is_rejected(changes: dict[str, object]) -> None:
    body = {"site_id": "edly-acme", "course_key": COURSE_KEY, "surface": "outline", **changes}

    with pytest.raises(ValidationError):
        StudioTurnContext.model_validate(body)


def test_a_change_set_event_has_the_shape_studio_reads() -> None:
    change = BlockChange.model_validate(
        {
            "action": "created",
            "locator": UNIT_KEY,
            "block_type": "vertical",
            "display_name": "Net ATP yield",
            "parent_locator": "block-v1:Acme+BIO101+2027+type@sequential+block@xyz",
            "course_key": COURSE_KEY,
        }
    )

    event = ChangeSetEvent(changes=[change]).model_dump(mode="json")

    assert event["status"] == "change_set"
    assert event["done"] is False
    assert event["changes"][0]["action"] == "created"
    assert event["changes"][0]["locator"] == UNIT_KEY


def test_a_change_with_an_unknown_action_is_rejected() -> None:
    with pytest.raises(ValidationError):
        BlockChange.model_validate(
            {
                "action": "published",
                "locator": UNIT_KEY,
                "block_type": "vertical",
                "display_name": "Net ATP yield",
                "course_key": COURSE_KEY,
            }
        )
