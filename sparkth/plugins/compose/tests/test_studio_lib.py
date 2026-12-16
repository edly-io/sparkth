"""Tests for what Compose shares with the plugin that runs it inside Open edX Studio."""

from contextvars import Context

import pytest
from pydantic import ValidationError

from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.studio import (
    BlockChange,
    StudioTurn,
    StudioTurnContext,
    bind_studio_turn,
    get_block_type,
    get_studio_turn_or_none,
)
from sparkth.plugins.compose.schemas import ChangeSetEvent

COURSE_KEY = "course-v1:Acme+BIO101+2027"
UNIT_KEY = "block-v1:Acme+BIO101+2027+type@vertical+block@abc"
HTML_KEY = "block-v1:Acme+BIO101+2027+type@html+block@def"


def get_context_body(**changes: object) -> dict[str, object]:
    return {"site_id": "edly-acme", "course_key": COURSE_KEY, "surface": "outline", **changes}


def test_a_context_needs_only_the_site_course_and_surface() -> None:
    context = StudioTurnContext.model_validate(get_context_body())

    assert context.block_key is None
    assert context.selected_block_keys == []


def test_a_unit_context_carries_the_unit_and_the_selection() -> None:
    context = StudioTurnContext.model_validate(
        get_context_body(surface="unit", block_key=UNIT_KEY, selected_block_keys=[HTML_KEY])
    )

    assert context.surface == "unit"
    assert context.block_key == UNIT_KEY
    assert context.selected_block_keys == [HTML_KEY]


@pytest.mark.parametrize(
    "changes",
    [
        {"surface": "library"},
        {"unexpected": True},
        {"site_id": ""},
        {"site_id": "Edly Acme"},
        {"course_key": "Acme/BIO101/2027"},
        {"course_key": "course-v1:Acme+BIO101"},
        {"block_key": "vertical-abc"},
        {"block_key": "block-v1:Acme+BIO101+2027+type@vertical"},
        {"block_key": "block-v1:Other+BIO101+2027+type@vertical+block@abc"},
        {"selected_block_keys": ["html-def"]},
        {"selected_block_keys": ["block-v1:Acme+BIO101+2028+type@html+block@def"]},
        {"selected_block_keys": [HTML_KEY] * 101},
    ],
    ids=[
        "unknown-surface",
        "unknown-field",
        "empty-site",
        "site-not-a-slug",
        "old-style-course-key",
        "course-key-without-run",
        "block-key-not-a-locator",
        "block-key-without-block-id",
        "block-of-another-course",
        "selection-not-a-locator",
        "selection-of-another-course",
        "too-many-selected",
    ],
)
def test_a_context_that_does_not_fit_the_contract_is_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        StudioTurnContext.model_validate(get_context_body(**changes))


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

    assert event == {
        "done": False,
        "status": "change_set",
        "changes": [
            {
                "action": "created",
                "locator": UNIT_KEY,
                "block_type": "vertical",
                "display_name": "Net ATP yield",
                "parent_locator": "block-v1:Acme+BIO101+2027+type@sequential+block@xyz",
                "course_key": COURSE_KEY,
                "undone": False,
                "changed_fields": None,
            }
        ],
    }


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


def test_no_studio_turn_is_bound_outside_a_turn_sent_from_studio() -> None:
    assert Context().run(get_studio_turn_or_none) is None


def _collect_a_change() -> StudioTurn | None:
    """Bind a Studio turn, append a change to the turn in progress, and return the turn in progress."""
    bind_studio_turn(StudioTurn(StudioTurnContext.model_validate(get_context_body())))
    turn = get_studio_turn_or_none()
    assert turn is not None
    turn.changes.append(
        BlockChange(
            action=ChangeAction.CREATED,
            locator=HTML_KEY,
            block_type="html",
            display_name="Intro",
            parent_locator=UNIT_KEY,
            course_key=COURSE_KEY,
        )
    )
    return get_studio_turn_or_none()


def test_a_bound_studio_turn_collects_the_changes_appended_to_it() -> None:
    turn = Context().run(_collect_a_change)

    assert turn is not None
    assert [change.locator for change in turn.changes] == [HTML_KEY]
    assert turn.get_created_locators() == {HTML_KEY}


def test_a_usage_key_names_its_block_type() -> None:
    assert get_block_type(UNIT_KEY) == "vertical"
    assert get_block_type("not-a-usage-key") == ""
