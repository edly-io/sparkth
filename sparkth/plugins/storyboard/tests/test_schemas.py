from typing import Any

import pytest
from pydantic import ValidationError

from sparkth.plugins.storyboard.lib.schemas import (
    CitedDate,
    CourseIdentity,
    CourseOutline,
    ElementReference,
    ProblemSpec,
    Unit,
    VideoComponent,
)


def _ref(element_id: str) -> dict[str, str]:
    return {"element_id": element_id}


def _unit(key: str, **changes: Any) -> dict[str, Any]:
    return {"key": key, "title": _ref("12.2"), "components": [], **changes}


def _outline(**changes: Any) -> CourseOutline:
    data: dict[str, Any] = {
        "writer": "openedx",
        "storyboard_revisions": [{"document_id": 12, "revision": "rev-1"}],
        "settings": {"title": _ref("12.1")},
        "sections": [
            {
                "key": "s1",
                "title": _ref("12.2"),
                "subsections": [{"key": "ss1", "title": _ref("12.2"), "units": [_unit("u1")]}],
            }
        ],
        **changes,
    }
    return CourseOutline.model_validate(data)


def _problem(**changes: Any) -> dict[str, Any]:
    return {"kind": "single_select", "stem": [_ref("12.5")], **changes}


def test_a_component_is_read_by_its_type() -> None:
    unit = Unit.model_validate(
        {
            "key": "u1",
            "title": _ref("12.2"),
            "components": [{"type": "video", "key": "v1", "video": _ref("12.9")}],
        }
    )

    assert unit.components[0] == VideoComponent(type="video", key="v1", video=ElementReference(element_id="12.9"))


def test_an_outline_refuses_a_node_key_used_twice() -> None:
    section = {
        "key": "s1",
        "title": _ref("12.2"),
        "subsections": [{"key": "ss1", "title": _ref("12.2"), "units": [_unit("u1"), _unit("u1")]}],
    }

    with pytest.raises(ValidationError) as raised:
        _outline(sections=[section])

    assert "node key 'u1' is used twice" in str(raised.value)


def test_a_flag_must_name_a_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No due date", "node_key": "nowhere"}

    with pytest.raises(ValidationError) as raised:
        _outline(flags=[flag])

    assert "flag names node key 'nowhere', which the outline does not have" in str(raised.value)


def test_a_flag_may_name_a_node_of_the_outline() -> None:
    flag = {"kind": "missing", "message": "No due date", "node_key": "u1"}

    assert _outline(flags=[flag]).flags[0].node_key == "u1"


def test_a_unit_needs_a_title_or_a_placeholder_title() -> None:
    with pytest.raises(ValidationError) as raised:
        Unit.model_validate({"key": "u1", "components": []})

    assert "give a title from the storyboard or a placeholder title" in str(raised.value)


def test_a_unit_cannot_have_both_a_title_and_a_placeholder_title() -> None:
    with pytest.raises(ValidationError) as raised:
        Unit.model_validate({"key": "u1", "title": _ref("12.2"), "placeholder_title": "Unit 1", "components": []})

    assert "give a title from the storyboard or a placeholder title, not both" in str(raised.value)


def test_a_component_may_have_no_title() -> None:
    unit = Unit.model_validate(_unit("u1", components=[{"type": "video", "key": "v1", "video": _ref("12.9")}]))

    assert unit.components[0].title is None


def test_options_belong_only_to_select_and_dropdown_problems() -> None:
    option = {"text": _ref("12.6"), "correct": True}

    with pytest.raises(ValidationError) as raised:
        ProblemSpec.model_validate(_problem(kind="text_input", options=[option]))

    assert "options belong only to single_select, multiple_select and dropdown problems" in str(raised.value)


def test_a_select_problem_keeps_its_options() -> None:
    option = {"text": _ref("12.6"), "correct": True}

    problem = ProblemSpec.model_validate(_problem(options=[option]))

    assert problem.options[0].correct


def test_a_drag_and_drop_item_must_name_a_zone_of_the_problem() -> None:
    zone = {"key": "z1", "title": _ref("12.6")}
    item = {"text": _ref("12.7"), "zone_keys": ["z2"]}

    with pytest.raises(ValidationError) as raised:
        ProblemSpec.model_validate(_problem(kind="drag_and_drop", zones=[zone], items=[item]))

    assert "item names zone key 'z2', which the problem does not have" in str(raised.value)


def test_an_outline_refuses_a_field_it_does_not_define() -> None:
    with pytest.raises(ValidationError) as raised:
        _outline(colour="blue")

    assert "colour" in str(raised.value)


def test_a_course_identity_refuses_a_space_in_its_org() -> None:
    with pytest.raises(ValidationError) as raised:
        CourseIdentity.model_validate({"org": "My Org", "number": "101", "run": "2027"})

    assert "org" in str(raised.value)


def test_a_date_without_a_time_zone_is_kept_naive() -> None:
    date = CitedDate.model_validate({"value": "2027-01-10T09:00", "source": _ref("12.4")})

    assert date.value.tzinfo is None
