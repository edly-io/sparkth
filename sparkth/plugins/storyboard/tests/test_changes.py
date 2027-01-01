import copy
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

import pytest

from sparkth.plugins.storyboard.changes import (
    get_course_details_change_or_none,
    get_grading_change_or_none,
    get_section_changes,
)
from sparkth.plugins.storyboard.constants import COURSE_DETAILS_NODE_KEY
from sparkth.plugins.storyboard.enums import (
    AssessmentStepKind,
    ChangeAction,
    CourseNodeKind,
    ElementKind,
    FlagKind,
    ProblemKind,
    ResponseRequirement,
)
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    CourseChange,
    ResolvedAssessmentStep,
    ResolvedOpenResponse,
    ResolvedOption,
    ResolvedRubricCriterion,
    ResolvedRubricOption,
    SourcedDate,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.rendering import PLACEHOLDER_VIDEO_EMBED_URL
from sparkth.plugins.storyboard.tests.helpers import (
    create_cited_data,
    create_element,
    create_open_response_elements,
    create_open_response_outline_data,
    create_open_response_step_data,
    create_outline,
    create_outline_data,
    create_problem_data,
    create_problem_elements,
    create_reference_data,
    create_storyboard,
    get_first_component,
    get_first_unit,
    get_open_response_data,
)


def _get_changes(
    data: dict[str, Any] | None = None, flags: Sequence[StoryboardFlag] = (), *extra: StoryboardElement
) -> list[CourseChange]:
    outline = create_outline(data)
    storyboards = [create_storyboard(*extra)]
    settings = (
        get_course_details_change_or_none(outline, storyboards),
        get_grading_change_or_none(outline, storyboards),
    )
    sections = (
        change
        for section_index in range(len(outline.sections))
        for change in get_section_changes(outline, section_index, storyboards, flags)
    )
    return [*(change for change in settings if change is not None), *sections]


def test_section_changes_follow_the_outline_depth_first() -> None:
    changes = _get_changes()

    assert [(c.node_key, c.kind, c.parent_key, c.position) for c in changes] == [
        ("section-1", CourseNodeKind.SECTION, None, 0),
        ("subsection-1", CourseNodeKind.SUBSECTION, "section-1", 0),
        ("unit-1", CourseNodeKind.UNIT, "subsection-1", 0),
        ("text-1", CourseNodeKind.TEXT, "unit-1", 0),
    ]
    assert {c.action for c in changes} == {ChangeAction.ADD}


def test_section_changes_hold_titles_and_the_text_html() -> None:
    changes = {change.node_key: change for change in _get_changes()}

    assert changes["section-1"].title == "Week 1"
    assert changes["unit-1"].title == "Light"
    assert changes["text-1"].html == "<p>Plants make glucose.</p>"
    assert changes["text-1"].files == []


def test_a_placeholder_title_is_used_when_the_storyboard_gives_none() -> None:
    data = create_outline_data()
    data["sections"][0]["subsections"][0]["units"][0].update(title=None, placeholder_title="Unit 3")

    assert {c.node_key: c.title for c in _get_changes(data)}["unit-1"] == "Unit 3"


def test_a_text_component_without_a_title_takes_its_units_title() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://youtu.be/abc123")
    data = create_outline_data()
    get_first_unit(data)["components"].append({"key": "video-1", "type": "video", "video": {"element_id": "12.7"}})

    changes = {c.node_key: c for c in _get_changes(data, (), video)}

    assert changes["unit-1"].title == "Light"
    assert changes["text-1"].title == "Light"
    assert changes["video-1"].title == "Light"


def test_a_component_with_its_own_title_keeps_it() -> None:
    data = create_outline_data()
    get_first_component(data)["title"] = {"element_id": "12.2"}
    get_first_unit(data)["components"].append({"key": "text-2", "type": "text", "content": [{"element_id": "12.5"}]})
    get_first_unit(data)["components"][1]["placeholder_title"] = "Notes"

    changes = {c.node_key: c for c in _get_changes(data)}

    assert changes["text-1"].title == "Week 1"
    assert changes["text-2"].title == "Notes"


def test_a_problem_without_a_title_stays_without_one() -> None:
    data = create_outline_data()
    get_first_unit(data)["components"] = [create_problem_data()]

    change = {c.node_key: c for c in _get_changes(data, (), *create_problem_elements())}["problem-1"]

    assert change.title is None


def _create_data_with_two_units(asks: str | None) -> dict[str, Any]:
    """Create the plants outline with a second unit, where the first unit cites the element `asks` as its discussion."""
    data = create_outline_data()
    subsection = data["sections"][0]["subsections"][0]
    subsection["units"].append({"key": "unit-2", "title": {"element_id": "12.4"}, "components": []})
    if asks is not None:
        get_first_unit(data)["discussion"] = create_reference_data(asks)
    return data


def test_a_unit_that_asks_for_a_discussion_opens_it_and_every_other_unit_closes_its_own() -> None:
    """R36: Open edX opens a discussion in every unit by default, so the units that do not ask are set off."""
    data = _create_data_with_two_units("12.7")

    changes = {c.node_key: c for c in _get_changes(data, (), create_element("12.7", "Add a discussion here."))}

    assert [changes["unit-1"].discussion_enabled, changes["unit-2"].discussion_enabled] == [True, False]


def test_only_a_unit_has_a_discussion_setting() -> None:
    """R36: the positive control: a section, a subsection and a component hold no discussion setting."""
    changes = _get_changes(_create_data_with_two_units("12.7"), (), create_element("12.7", "Add a discussion here."))

    assert {c.node_key for c in changes if c.discussion_enabled is not None} == {"unit-1", "unit-2"}


def test_a_unit_discussion_carries_the_text_that_asks_for_it() -> None:
    """L105: every cited setting keeps its source text, so the author sees where the discussion comes from."""
    data = _create_data_with_two_units("12.7")

    changes = {c.node_key: c for c in _get_changes(data, (), create_element("12.7", "Add a discussion here."))}

    assert [changes["unit-1"].discussion_source_text, changes["unit-2"].discussion_source_text] == [
        "Add a discussion here.",
        None,
    ]


def test_every_unit_closes_its_discussion_when_none_asks() -> None:
    changes = _get_changes(_create_data_with_two_units(None))

    assert [c.discussion_enabled for c in changes if c.kind == CourseNodeKind.UNIT] == [False, False]


def test_a_section_change_carries_its_start_date_and_where_it_comes_from() -> None:
    schedule = _get_changes()[0].schedule

    assert schedule is not None and schedule.start is not None
    assert schedule.start.value.isoformat() == "2026-03-01T00:00:00+00:00"
    assert schedule.start.source_text == "Week 1 starts on 1 March 2026 at 00:00 UTC."


def test_a_subsection_change_carries_its_grading_and_due_date() -> None:
    data = create_outline_data()
    subsection = data["sections"][0]["subsections"][0]
    subsection["graded_as"] = {"value": "Homework", "source": {"element_id": "12.5", "excerpt": "glucose"}}
    subsection["due"] = {"value": "2026-04-01T12:00:00Z", "source": {"element_id": "12.6"}}
    data["grading"] = {
        "assignment_types": [
            {
                "name": {"value": "Homework", "source": {"element_id": "12.5"}},
                "weight": {"value": 100, "source": {"element_id": "12.5"}},
            }
        ],
        "cutoffs": [],
    }

    schedule = {c.node_key: c for c in _get_changes(data)}["subsection-1"].schedule

    assert schedule is not None and schedule.due is not None and schedule.graded_as is not None
    assert schedule.graded_as.value == "Homework"
    assert schedule.graded_as.source_text == "glucose"
    assert schedule.due.source_text == "Week 1 starts on 1 March 2026 at 00:00 UTC."


def test_a_section_without_a_date_has_no_schedule() -> None:
    data = create_outline_data()
    del data["sections"][0]["start"]

    assert _get_changes(data)[0].schedule is None


def test_a_naive_date_is_left_out_of_its_change() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-03-01T00:00:00"

    assert _get_changes(data)[0].schedule is None


def test_a_naive_date_is_read_in_the_authors_time_zone_and_keeps_its_offset() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-06T23:59:00"
    data["author_time_zone"] = "Asia/Karachi"

    schedule = _get_changes(data)[0].schedule

    assert schedule is not None and schedule.start is not None
    assert schedule.start.value.isoformat() == "2026-07-06T23:59:00+05:00"
    assert schedule.start.value.astimezone(timezone.utc).isoformat() == "2026-07-06T18:59:00+00:00"
    assert schedule.start.source_text == "Week 1 starts on 1 March 2026 at 00:00 UTC."


def test_a_naive_subsection_due_date_is_read_in_the_authors_time_zone() -> None:
    data = create_outline_data()
    data["sections"][0]["subsections"][0]["due"] = {"value": "2026-07-06T23:59:00", "source": {"element_id": "12.6"}}
    data["author_time_zone"] = "America/New_York"

    schedule = {c.node_key: c for c in _get_changes(data)}["subsection-1"].schedule

    assert schedule is not None and schedule.due is not None
    assert schedule.due.value.isoformat() == "2026-07-06T23:59:00-04:00"


def test_a_naive_date_takes_the_offset_the_authors_zone_has_on_that_day() -> None:
    data = create_outline_data()
    data["author_time_zone"] = "Europe/London"

    offsets = []
    for written in ("2026-07-06T12:00:00", "2026-12-06T12:00:00"):
        data["sections"][0]["start"]["value"] = written
        schedule = _get_changes(data)[0].schedule
        assert schedule is not None and schedule.start is not None
        offsets.append(schedule.start.value.isoformat())

    assert offsets == ["2026-07-06T12:00:00+01:00", "2026-12-06T12:00:00+00:00"]


def test_a_date_with_an_offset_ignores_the_authors_time_zone() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-06T23:59:00+01:00"
    data["author_time_zone"] = "Asia/Karachi"

    schedule = _get_changes(data)[0].schedule

    assert schedule is not None and schedule.start is not None
    assert schedule.start.value.isoformat() == "2026-07-06T23:59:00+01:00"


def test_a_naive_date_is_left_out_when_the_authors_time_zone_is_not_known() -> None:
    data = create_outline_data()
    data["sections"][0]["start"]["value"] = "2026-07-06T23:59:00"
    data["author_time_zone"] = "Mars/Olympus"

    assert _get_changes(data)[0].schedule is None


def test_a_naive_course_start_is_read_in_the_authors_time_zone() -> None:
    data = create_outline_data()
    data["settings"]["start"] = {"value": "2026-07-06T23:59:00", "source": {"element_id": "12.6"}}
    data["author_time_zone"] = "Asia/Karachi"

    details = _get_changes(data)[0].course_details

    assert details is not None and details.start is not None
    assert details.start.value.isoformat() == "2026-07-06T23:59:00+05:00"


def _set_date(data: dict[str, Any], setting: str, value: str) -> None:
    scope, name = setting.split(".")
    cited = {"value": value, "source": {"element_id": "12.6"}}
    if scope == "section":
        data["sections"][0][name] = cited
    elif scope == "subsection":
        data["sections"][0]["subsections"][0][name] = cited
    else:
        data["settings"][name] = cited


def _get_date(changes: Sequence[CourseChange], setting: str) -> SourcedDate | None:
    scope, name = setting.split(".")
    by_key = {change.node_key: change for change in changes}
    holder = by_key[COURSE_DETAILS_NODE_KEY].course_details if scope == "course" else by_key[f"{scope}-1"].schedule
    return None if holder is None else getattr(holder, name)


# The time Sparkth sets for a date written without one, by the date's setting, written as scope.name.
_TIME_BY_SETTING = {
    "section.start": "00:00",
    "subsection.start": "00:00",
    "subsection.due": "23:59",
    "course.start": "00:00",
    "course.end": "23:59",
    "course.enrollment_start": "00:00",
    "course.enrollment_end": "23:59",
}


@pytest.mark.parametrize(("setting", "time"), _TIME_BY_SETTING.items())
def test_a_date_without_a_time_is_set_at_the_start_or_the_end_of_that_day_in_the_authors_zone(
    setting: str, time: str
) -> None:
    data = create_outline_data()
    _set_date(data, setting, "2026-07-06")
    data["author_time_zone"] = "Asia/Karachi"

    sourced = _get_date(_get_changes(data), setting)

    assert sourced is not None
    assert sourced.value.isoformat() == f"2026-07-06T{time}:00+05:00"


@pytest.mark.parametrize("setting", _TIME_BY_SETTING)
def test_a_date_with_a_time_keeps_its_time_whatever_the_setting(setting: str) -> None:
    data = create_outline_data()
    _set_date(data, setting, "2026-07-06T12:30:00")
    data["author_time_zone"] = "Asia/Karachi"

    sourced = _get_date(_get_changes(data), setting)

    assert sourced is not None
    assert sourced.value.isoformat() == "2026-07-06T12:30:00+05:00"


def test_a_date_without_a_time_is_left_out_when_the_authors_time_zone_is_not_known() -> None:
    data = create_outline_data()
    _set_date(data, "section.start", "2026-07-06")

    assert _get_changes(data)[0].schedule is None


def test_a_time_in_the_hour_a_clock_skips_is_set_an_hour_later() -> None:
    data = create_outline_data()
    _set_date(data, "section.start", "2026-03-08T02:30:00")
    data["author_time_zone"] = "America/New_York"

    start = _get_date(_get_changes(data), "section.start")

    assert start is not None
    assert start.value.astimezone(timezone.utc).isoformat() == "2026-03-08T07:30:00+00:00"


def test_a_time_in_the_hour_a_clock_repeats_is_set_at_its_first_occurrence() -> None:
    data = create_outline_data()
    _set_date(data, "section.start", "2026-11-01T01:30:00")
    data["author_time_zone"] = "America/New_York"

    start = _get_date(_get_changes(data), "section.start")

    assert start is not None
    assert start.value.astimezone(timezone.utc).isoformat() == "2026-11-01T05:30:00+00:00"


def test_a_component_a_flag_names_is_left_out_and_its_unit_stays() -> None:
    """FC2: only a component is left out of the course; its unit is still built."""
    flag = StoryboardFlag(kind=FlagKind.UNSUPPORTED, message="No", node_key="text-1")

    assert [c.node_key for c in _get_changes(None, [flag])] == ["section-1", "subsection-1", "unit-1"]


def test_a_unit_an_old_flag_names_is_still_built() -> None:
    """FC8: a change set saved before this phase may name a section or a unit, and it still builds them."""
    flags = [
        StoryboardFlag(kind=FlagKind.UNSUPPORTED, message="No", node_key="unit-1"),
        StoryboardFlag(kind=FlagKind.UNSUPPORTED, message="No", node_key="section-1"),
    ]

    assert [c.node_key for c in _get_changes(None, flags)] == ["section-1", "subsection-1", "unit-1", "text-1"]


def test_a_flag_on_a_kept_node_leaves_nothing_out() -> None:
    flag = StoryboardFlag(kind=FlagKind.MISSING, message="Placeholder", kept_node_key="unit-1")

    assert [c.node_key for c in _get_changes(None, [flag])] == ["section-1", "subsection-1", "unit-1", "text-1"]


def test_positions_count_only_the_kept_siblings() -> None:
    data = create_outline_data()
    unit = get_first_unit(data)
    unit["components"].append({**unit["components"][0], "key": "text-2"})
    unit["components"].append({**unit["components"][0], "key": "text-3"})
    flag = StoryboardFlag(kind=FlagKind.UNSUPPORTED, message="No", node_key="text-2")

    components = [c for c in _get_changes(data, [flag]) if c.kind == CourseNodeKind.TEXT]

    assert [(c.node_key, c.position) for c in components] == [("text-1", 0), ("text-3", 1)]


def test_course_details_are_a_change_only_when_a_setting_besides_the_title_is_set() -> None:
    assert "course_details" not in [c.node_key for c in _get_changes()]

    data = create_outline_data()
    data["settings"]["short_description"] = [{"element_id": "12.5", "excerpt": "Plants"}]
    data["settings"]["overview"] = [{"element_id": "12.5"}]
    data["settings"]["language"] = {"value": "en", "source": {"element_id": "12.5"}}
    data["settings"]["start"] = {"value": "2026-03-01T00:00:00Z", "source": {"element_id": "12.6"}}
    changes = _get_changes(data)

    assert changes[0].node_key == "course_details"
    assert changes[0].kind == CourseNodeKind.COURSE_DETAILS
    details = changes[0].course_details
    assert details is not None
    assert details.short_description == "Plants"
    assert details.overview_html == "<p>Plants make glucose.</p>"
    assert details.language is not None and details.language.value == "en"
    assert details.start is not None and details.start.source_text == "Week 1 starts on 1 March 2026 at 00:00 UTC."


def test_a_naive_course_start_is_left_out_of_the_details() -> None:
    data = create_outline_data()
    data["settings"]["start"] = {"value": "2026-03-01T00:00:00", "source": {"element_id": "12.6"}}
    data["settings"]["effort"] = {"value": "Plants", "source": {"element_id": "12.5", "excerpt": "Plants"}}

    details = _get_changes(data)[0].course_details

    assert details is not None and details.start is None
    assert details.effort is not None


def test_a_grading_policy_is_a_change_ahead_of_the_sections() -> None:
    data = create_outline_data()
    data["grading"] = {
        "assignment_types": [
            {
                "name": {"value": "Homework", "source": {"element_id": "12.5", "excerpt": "Plants"}},
                "weight": {"value": 40, "source": {"element_id": "12.5"}},
                "drop_count": {"value": 1, "source": {"element_id": "12.5"}},
            }
        ],
        "cutoffs": [
            {
                "label": {"value": "Pass", "source": {"element_id": "12.5"}},
                "minimum": {"value": 60, "source": {"element_id": "12.5"}},
            }
        ],
    }

    changes = _get_changes(data)
    grading = changes[0].grading

    assert (changes[0].node_key, changes[0].kind) == ("grading_policy", CourseNodeKind.GRADING_POLICY)
    assert grading is not None
    assert [(a.name, a.weight, a.drop_count) for a in grading.assignment_types] == [("Homework", 40, 1)]
    assert [(c.label, c.minimum) for c in grading.cutoffs] == [("Pass", 60)]


def _create_data_with_two_graded_sections() -> dict[str, Any]:
    """Create outline data of two sections, each with a subsection graded as Homework, and a type nothing uses."""
    data = create_outline_data()
    first = data["sections"][0]
    second = copy.deepcopy(first)
    second["key"] = "section-2"
    second["subsections"][0]["key"] = "subsection-2"
    second["subsections"][0]["units"][0]["key"] = "unit-2"
    second["subsections"][0]["units"][0]["components"][0]["key"] = "text-2"
    for section in (first, second):
        section["subsections"][0]["graded_as"] = create_cited_data("Homework", "12.5")
    data["sections"] = [first, second]
    data["grading"] = {
        "assignment_types": [
            {"name": create_cited_data("Homework", "12.5"), "weight": create_cited_data(60, "12.5")},
            {"name": create_cited_data("Exam", "12.5"), "weight": create_cited_data(40, "12.5")},
        ],
        "cutoffs": [],
    }
    return data


def test_the_grading_change_counts_the_graded_subsections_of_every_section() -> None:
    outline = create_outline(_create_data_with_two_graded_sections())

    change = get_grading_change_or_none(outline, [create_storyboard()])

    assert change is not None and change.grading is not None
    assert [(a.name, a.graded_count) for a in change.grading.assignment_types] == [("Homework", 2), ("Exam", 0)]


def test_the_grading_change_is_none_when_the_outline_has_no_grading() -> None:
    assert get_grading_change_or_none(create_outline(), [create_storyboard()]) is None


def test_section_changes_hold_only_that_section_at_its_index() -> None:
    outline = create_outline(_create_data_with_two_graded_sections())

    changes = get_section_changes(outline, 1, [create_storyboard()], [])

    assert [(c.node_key, c.kind, c.parent_key, c.position) for c in changes] == [
        ("section-2", CourseNodeKind.SECTION, None, 1),
        ("subsection-2", CourseNodeKind.SUBSECTION, "section-2", 0),
        ("unit-2", CourseNodeKind.UNIT, "subsection-2", 0),
        ("text-2", CourseNodeKind.TEXT, "unit-2", 0),
    ]


def test_the_section_changes_leave_out_the_components_a_flag_names() -> None:
    outline = create_outline(_create_data_with_two_graded_sections())
    flag = StoryboardFlag(kind=FlagKind.UNSUPPORTED, message="No", node_key="text-2")

    changes = get_section_changes(outline, 1, [create_storyboard()], [flag])

    assert "text-2" not in [c.node_key for c in changes]
    assert "unit-2" in [c.node_key for c in changes]


def test_the_course_details_change_is_none_when_only_the_title_is_set() -> None:
    assert get_course_details_change_or_none(create_outline(), [create_storyboard()]) is None


def test_the_course_details_change_holds_the_settings_the_outline_sets() -> None:
    data = create_outline_data()
    data["settings"]["language"] = create_cited_data("en", "12.5")

    change = get_course_details_change_or_none(create_outline(data), [create_storyboard()])

    assert change is not None and change.course_details is not None
    assert change.course_details.language is not None and change.course_details.language.value == "en"


def test_a_video_component_holds_its_iframe_and_embed_url() -> None:
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://youtu.be/abc123?t=90")
    data = create_outline_data()
    get_first_unit(data)["components"] = [{"key": "video-1", "type": "video", "video": {"element_id": "12.7"}}]

    change = {c.node_key: c for c in _get_changes(data, (), video)}["video-1"]

    assert change.kind == CourseNodeKind.VIDEO
    assert change.video_url == "https://www.youtube.com/embed/abc123?start=90"
    assert change.html is not None and f'src="{change.video_url}"' in change.html


def test_a_video_that_is_not_youtube_embeds_the_placeholder_video() -> None:
    """POC: a video link that is not a YouTube video embeds a placeholder YouTube video, and a flag says so."""
    video = create_element("12.7", "Watch", ElementKind.VIDEO_LINK, url="https://vimeo.com/1")
    data = create_outline_data()
    get_first_unit(data)["components"] = [{"key": "video-1", "type": "video", "video": {"element_id": "12.7"}}]

    change = {c.node_key: c for c in _get_changes(data, (), video)}["video-1"]

    assert change.video_url == PLACEHOLDER_VIDEO_EMBED_URL
    assert change.html is not None and f'<iframe src="{PLACEHOLDER_VIDEO_EMBED_URL}" title="Watch"' in change.html


def test_a_video_paragraph_with_a_drive_link_embeds_the_placeholder_video() -> None:
    link = "https://drive.google.com/file/d/abc/view"
    paragraph = create_element("12.7", runs=(TextRun(f"Video Link: {link}", link=link),))
    data = create_outline_data()
    get_first_unit(data)["components"] = [{"key": "video-1", "type": "video", "video": {"element_id": "12.7"}}]

    change = {c.node_key: c for c in _get_changes(data, (), paragraph)}["video-1"]

    assert change.video_url == PLACEHOLDER_VIDEO_EMBED_URL
    assert change.html is not None and PLACEHOLDER_VIDEO_EMBED_URL in change.html


def test_a_video_component_citing_a_paragraph_with_a_youtube_link_embeds_that_video() -> None:
    """The change's embed address is the one its HTML has."""
    paragraph = create_element("12.7", runs=(TextRun("Watch", link="https://youtu.be/abc123"),))
    data = create_outline_data()
    get_first_unit(data)["components"] = [{"key": "video-1", "type": "video", "video": {"element_id": "12.7"}}]

    change = {c.node_key: c for c in _get_changes(data, (), paragraph)}["video-1"]

    assert change.video_url == "https://www.youtube.com/embed/abc123"
    assert change.html is not None and '<iframe src="https://www.youtube.com/embed/abc123"' in change.html


def test_a_text_component_lists_the_files_of_its_images() -> None:
    image = create_element("12.7", kind=ElementKind.IMAGE, alt_text="Leaf")
    data = create_outline_data()
    get_first_component(data)["content"].append({"element_id": "12.7"})

    change = {c.node_key: c for c in _get_changes(data, (), image)}["text-1"]

    assert change.files == ["12.7"]
    assert change.html == '<p>Plants make glucose.</p><img src="sparkth-file:12.7" alt="Leaf"/>'


def test_a_problem_component_holds_every_part_rendered() -> None:
    data = create_outline_data()
    get_first_unit(data)["components"] = [create_problem_data()]

    change = {c.node_key: c for c in _get_changes(data, (), *create_problem_elements())}["problem-1"]
    problem = change.problem

    assert change.kind == CourseNodeKind.PROBLEM and change.title is None
    assert problem is not None and problem.kind == ProblemKind.SINGLE_SELECT
    assert problem.stem_html == "<p>Which gas do plants take in?</p>"
    assert [(o.text, o.html, o.correct, o.feedback_html) for o in problem.options] == [
        ("Carbon dioxide", "Carbon dioxide", True, "Right!"),
        ("Oxygen", "Oxygen", False, "Think again."),
    ]
    assert problem.hints_html == ["<p>Look at the leaf.</p>"]
    assert problem.explanation_html == "<p>It is the raw material.</p>"
    assert problem.weight is not None and (problem.weight.value, problem.weight.source_text) == (2, "Worth 2 points.")
    assert problem.attempts is not None and (problem.attempts.value, problem.attempts.source_text) == (
        3,
        "3 tries.",
    )
    assert problem.show_answer is not None and problem.show_answer.value == "after_attempt"


def test_input_and_drag_and_drop_problems_hold_their_parts_as_reference_text() -> None:
    numerical = {
        "key": "problem-1",
        "type": "problem",
        "problem": {
            "kind": "numerical_input",
            "stem": [create_reference_data("12.7")],
            "answers": [{"text": create_reference_data("12.8")}],
            "tolerance": {"value": "5%", "source": create_reference_data("12.9")},
        },
    }
    drag = {
        "key": "problem-2",
        "type": "problem",
        "problem": {
            "kind": "drag_and_drop",
            "stem": [create_reference_data("12.7")],
            "zones": [{"key": "z", "title": create_reference_data("12.8")}],
            "items": [{"text": create_reference_data("12.9"), "zone_keys": ["z"]}],
        },
    }
    data = create_outline_data()
    get_first_unit(data)["components"] = [numerical, drag]

    changes = {c.node_key: c.problem for c in _get_changes(data, (), *create_problem_elements())}
    numerical_problem, drag_problem = changes["problem-1"], changes["problem-2"]

    assert numerical_problem is not None and drag_problem is not None
    assert [a.text for a in numerical_problem.answers] == ["Carbon dioxide"]
    assert numerical_problem.tolerance == "5%"
    assert [(z.key, z.title) for z in drag_problem.zones] == [("z", "Carbon dioxide")]
    assert [(i.text, i.zone_keys) for i in drag_problem.items] == [("Oxygen", ["z"])]


def test_a_problem_lists_the_files_of_the_images_in_its_stem() -> None:
    image = create_element("12.16", kind=ElementKind.IMAGE, alt_text="Leaf")
    problem = create_problem_data()
    problem["problem"]["stem"].append({"element_id": "12.16"})
    data = create_outline_data()
    get_first_unit(data)["components"] = [problem]

    change = {c.node_key: c for c in _get_changes(data, (), *create_problem_elements(), image)}["problem-1"]

    assert change.files == ["12.16"]


def test_a_correct_option_carries_the_text_that_says_it_is_correct() -> None:
    data = create_outline_data()
    get_first_unit(data)["components"] = [create_problem_data()]

    problem = {c.node_key: c for c in _get_changes(data, (), *create_problem_elements())}["problem-1"].problem

    assert problem is not None
    assert [o.correct_source_text for o in problem.options] == ["Right!", None]


def _get_select_options(source_id: str | None) -> list[ResolvedOption]:
    """Create a select whose first choice is bold and underlined and correct, citing `source_id` or its own element."""
    elements = [
        create_element("12.20", runs=(TextRun("Carbon dioxide", bold=True, underline=True, italic=True),)),
        create_element("12.21", "Oxygen"),
        create_element("12.22", runs=(TextRun("Right!", bold=True),)),
        create_element("12.23", "The answer is Carbon dioxide."),
    ]
    option = {
        "text": create_reference_data("12.20"),
        "correct": True,
        "correct_source": create_reference_data(source_id or "12.20"),
        "feedback": [create_reference_data("12.22")],
    }
    return _get_options_built_from(option, elements)


def _get_select_change(first: dict[str, Any], elements: list[StoryboardElement], kind: str) -> CourseChange:
    """Build the change of a problem of the given first choice and a plain second choice, element 12.21."""
    problem = {
        "kind": kind,
        "stem": [create_reference_data("12.7")],
        "options": [first, {"text": create_reference_data("12.21"), "correct": False}],
    }
    data = create_outline_data()
    get_first_unit(data)["components"] = [{"key": "problem-1", "type": "problem", "problem": problem}]
    stem = [element for element in create_problem_elements() if element.id == "12.7"]

    return {c.node_key: c for c in _get_changes(data, (), *stem, *elements)}["problem-1"]


def _get_options_built_from(
    first: dict[str, Any], elements: list[StoryboardElement], kind: str = "single_select"
) -> list[ResolvedOption]:
    change = _get_select_change(first, elements, kind)

    assert change.problem is not None
    return change.problem.options


def test_choices_answered_from_formatting_lose_their_bold_and_underline() -> None:
    """FC1, R7: the formatting that marks the answer is not shown to learners; the text and other styles stay."""
    first, second = _get_select_options(None)

    assert first.html == "<em>Carbon dioxide</em>"
    assert first.text == "Carbon dioxide"
    assert second.html == "Oxygen"


def test_the_feedback_of_a_choice_keeps_its_bold() -> None:
    """FC1: feedback is shown only after an answer, so its bold marks nothing and stays."""
    first, _ = _get_select_options(None)

    assert first.feedback_html == "<strong>Right!</strong>"


def test_choices_answered_from_an_answer_key_lose_the_bold_that_singles_them_out() -> None:
    """R7: the decision follows the marks on the choices, so how the answer is cited does not matter."""
    first, _ = _get_select_options("12.23")

    assert first.html == "<em>Carbon dioxide</em>"


def test_choices_with_no_correct_option_lose_the_bold_that_singles_one_out() -> None:
    """R7: an unanswered problem must not show the choice the storyboard marked either."""
    elements = [
        create_element("12.20", runs=(TextRun("Carbon dioxide", bold=True),)),
        create_element("12.21", "Oxygen"),
    ]
    first = {"text": create_reference_data("12.20"), "correct": False}

    options = _get_options_built_from(first, elements)

    assert [option.html for option in options] == ["Carbon dioxide", "Oxygen"]


def test_choices_that_are_all_bold_keep_their_bold() -> None:
    """FC1: the positive control of the tests above: bold on every choice marks nothing, so it is text."""
    elements = [
        create_element("12.20", runs=(TextRun("Carbon dioxide", bold=True, italic=True),)),
        create_element("12.21", runs=(TextRun("Oxygen", bold=True),)),
    ]
    first = {"text": create_reference_data("12.20"), "correct": False}

    options = _get_options_built_from(first, elements)

    assert [option.html for option in options] == [
        "<strong><em>Carbon dioxide</em></strong>",
        "<strong>Oxygen</strong>",
    ]


def _create_ticked_option(text: str) -> tuple[dict[str, Any], list[StoryboardElement]]:
    first = {
        "text": create_reference_data("12.20"),
        "correct": True,
        "correct_source": create_reference_data("12.20"),
    }
    return first, [create_element("12.20", text), create_element("12.21", "Oxygen")]


def test_a_tick_that_marks_the_answer_is_taken_out_of_the_choice_learners_see() -> None:
    """R30, FC1: the built choice has no tick, so it does not give the answer away."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")

    built, second = _get_options_built_from(first, elements)

    assert (built.text, built.html) == ("Carbon dioxide", "Carbon dioxide")
    assert (second.text, second.html) == ("Oxygen", "Oxygen")


@pytest.mark.parametrize("text", ["Carbon dioxide ✓", "Carbon dioxide (✓)", "Carbon dioxide ✔️"])
def test_a_tick_at_the_end_of_a_choice_is_taken_out_of_the_choice_learners_see(text: str) -> None:
    """R30, FC1, FC6: a trailing tick marks the answer like a leading one, so it does not reach learners."""
    first, elements = _create_ticked_option(text)

    built, second = _get_options_built_from(first, elements)

    assert (built.text, built.html) == ("Carbon dioxide", "Carbon dioxide")
    assert built.correct_source_text == text
    assert (second.text, second.html) == ("Oxygen", "Oxygen")


def test_a_tick_in_the_middle_of_a_choice_stays_in_the_text() -> None:
    """R30: the positive control of the test above: a tick with text after it marks nothing."""
    first, elements = _create_ticked_option("Carbon ✓ dioxide")

    built, _ = _get_options_built_from(first, elements)

    assert (built.text, built.html) == ("Carbon ✓ dioxide", "Carbon ✓ dioxide")


def test_the_source_text_of_a_ticked_choice_keeps_the_tick_as_written() -> None:
    """R30: the change keeps the storyboard text as written; only the built choice differs."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")

    built, _ = _get_options_built_from(first, elements)

    assert built.correct is True
    assert built.correct_source_text == "✓ Carbon dioxide"


def test_a_tick_is_taken_out_of_a_dropdown_choice_too() -> None:
    first, elements = _create_ticked_option("✔️ Carbon dioxide")

    built, _ = _get_options_built_from(first, elements, "dropdown")

    assert built.text == "Carbon dioxide"


def test_a_tick_is_taken_out_whoever_the_answer_is_cited_from() -> None:
    """R30, FC6: the answer key gives the answer, and the tick must still not reach learners."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")
    first["correct_source"] = create_reference_data("12.30")

    built, _ = _get_options_built_from(first, [*elements, create_element("12.30", "The answer is the first.")])

    assert (built.text, built.html, built.correct) == ("Carbon dioxide", "Carbon dioxide", True)


def test_a_tick_is_taken_out_of_a_problem_built_with_no_answer() -> None:
    """R30, FC6: a problem with no correct choice must not show the choice the storyboard ticked."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")
    first.update({"correct": False, "correct_source": None})

    built, _ = _get_options_built_from(first, elements)

    assert (built.text, built.html, built.correct) == ("Carbon dioxide", "Carbon dioxide", False)


def test_a_tick_is_taken_out_when_only_the_tick_is_cited_as_the_source() -> None:
    first, elements = _create_ticked_option("✓ Carbon dioxide")
    first["correct_source"] = {"element_id": "12.20", "excerpt": "✓"}

    built, _ = _get_options_built_from(first, elements)

    assert built.text == "Carbon dioxide"


def test_a_tick_on_every_choice_stays_in_the_text() -> None:
    """R30: the positive control: a tick that marks no answer is text, kept as written."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")
    elements[1] = create_element("12.21", "✓ Oxygen")

    built, second = _get_options_built_from(first, elements)

    assert (built.text, second.text) == ("✓ Carbon dioxide", "✓ Oxygen")


def test_a_tick_in_the_stem_stays_in_the_text() -> None:
    """R30: a tick that is not on a choice is kept."""
    first, elements = _create_ticked_option("✓ Carbon dioxide")

    change = _get_select_change(first, [*elements, create_element("12.7", "✓ Pick the gas")], "single_select")

    assert change.problem is not None
    assert "✓ Pick the gas" in change.problem.stem_html


def test_a_tolerance_carries_the_text_it_was_read_from() -> None:
    numerical = {
        "key": "problem-1",
        "type": "problem",
        "problem": {
            "kind": "numerical_input",
            "stem": [create_reference_data("12.7")],
            "answers": [{"text": create_reference_data("12.8")}],
            "tolerance": {"value": "5%", "source": create_reference_data("12.9")},
        },
    }
    data = create_outline_data()
    get_first_unit(data)["components"] = [numerical]

    problem = {c.node_key: c for c in _get_changes(data, (), *create_problem_elements())}["problem-1"].problem

    assert problem is not None and problem.tolerance_source_text == "Oxygen"


def test_the_pacing_carries_the_text_it_was_read_from() -> None:
    data = create_outline_data()
    data["settings"]["pacing"] = {"value": "self_paced", "source": {"element_id": "12.6"}}

    details = _get_changes(data)[0].course_details

    assert details is not None
    assert details.pacing_source_text == "Week 1 starts on 1 March 2026 at 00:00 UTC."


def test_each_grading_value_carries_the_text_it_was_read_from() -> None:
    data = create_outline_data()
    data["grading"] = {
        "assignment_types": [
            {
                "name": {"value": "Homework", "source": {"element_id": "12.5"}},
                "weight": {"value": 40, "source": {"element_id": "12.6"}},
            }
        ],
        "cutoffs": [
            {
                "label": {"value": "Pass", "source": {"element_id": "12.5"}},
                "minimum": {"value": 60, "source": {"element_id": "12.6"}},
            }
        ],
    }

    grading = _get_changes(data)[0].grading

    assert grading is not None
    assert [a.weight_source_text for a in grading.assignment_types] == ["Week 1 starts on 1 March 2026 at 00:00 UTC."]
    assert [c.minimum_source_text for c in grading.cutoffs] == ["Week 1 starts on 1 March 2026 at 00:00 UTC."]


def _get_open_response(data: dict[str, Any], *extra: StoryboardElement) -> ResolvedOpenResponse:
    """Build the changes of the open response component and get the open response it resolves to."""
    changes = {c.node_key: c for c in _get_changes(data, (), *create_open_response_elements(), *extra)}
    problem = changes["open-response-1"].problem

    assert problem is not None and problem.open_response is not None
    return problem.open_response


def test_an_open_response_resolves_its_rubric_steps_and_files() -> None:
    """FC1, FC2, FC5: every part of the rubric is copied from its element, and the points and dates are values."""
    resolved = _get_open_response(create_open_response_outline_data(alone=True))

    assert resolved == ResolvedOpenResponse(
        text_response=None,
        file_upload_response=ResponseRequirement.REQUIRED,
        file_types=[".ipynb", ".pdf"],
        criteria=[
            ResolvedRubricCriterion(
                label="Clarity",
                prompt="Is the analysis easy to follow?",
                options=[
                    ResolvedRubricOption(
                        label="Unclear", points=0, explanation="The reader cannot follow the analysis."
                    ),
                    ResolvedRubricOption(label="Clear", points=2, explanation=""),
                ],
            )
        ],
        steps=[ResolvedAssessmentStep(kind=AssessmentStepKind.STAFF)],
        submission_due=SourcedDate(
            value=datetime(2026, 7, 6, 23, 59, tzinfo=timezone.utc), source_text="Submit by 6 July 2026, 11:59 PM UTC."
        ),
    )


def test_a_criterion_and_an_option_with_several_elements_join_them_with_a_new_line() -> None:
    """FC1: the prompt and the explanation are the text of every element, one element to a line."""
    data = create_open_response_outline_data(alone=True)
    criterion = get_open_response_data(data)["criteria"][0]
    criterion["prompt"].append(create_reference_data("12.20"))
    criterion["options"][1]["explanation"] = [create_reference_data("12.21"), create_reference_data("12.22")]
    extra = [
        create_element("12.20", "Look at the structure."),
        create_element("12.21", "It flows."),
        create_element("12.22", "Each step follows."),
    ]

    resolved = _get_open_response(data, *extra)

    assert resolved.criteria[0].prompt == "Is the analysis easy to follow?\nLook at the structure."
    assert resolved.criteria[0].options[1].explanation == "It flows.\nEach step follows."


def test_a_peer_step_resolves_its_numbers_and_dates() -> None:
    """FC7, R29: the numbers are whole values, and a date with no time is set at the start or end of its day."""
    data = create_open_response_outline_data(alone=True)
    data["author_time_zone"] = "Asia/Karachi"
    step = create_open_response_step_data(
        "peer",
        must_grade=create_cited_data(3, "12.20"),
        must_be_graded_by=create_cited_data(2, "12.20"),
        start=create_cited_data("2026-07-01", "12.21"),
        due=create_cited_data("2026-07-13", "12.22"),
    )
    get_open_response_data(data)["steps"] = [step, create_open_response_step_data("staff")]
    extra = [
        create_element("12.20", "Grade 3 peers; 2 peers grade you."),
        create_element("12.21", "Peer review opens on 1 July 2026"),
        create_element("12.22", "Peer due 13 July 2026"),
    ]

    steps = _get_open_response(data, *extra).steps

    assert [(s.kind, s.must_grade, s.must_be_graded_by) for s in steps] == [
        (AssessmentStepKind.PEER, 3, 2),
        (AssessmentStepKind.STAFF, None, None),
    ]
    assert steps[0].start is not None and steps[0].due is not None
    assert steps[0].start.value.isoformat() == "2026-07-01T00:00:00+05:00"
    assert steps[0].due.value.isoformat() == "2026-07-13T23:59:00+05:00"
    assert steps[0].due.source_text == "Peer due 13 July 2026"


def test_an_open_response_date_without_a_time_zone_is_left_unset() -> None:
    """FC7, R6: a due date with no time zone, and no author time zone to read it in, is not set."""
    data = create_open_response_outline_data(alone=True)
    get_open_response_data(data)["submission_due"]["value"] = "2026-07-06T23:59:00"

    resolved = _get_open_response(data)

    assert resolved.submission_due is None


def test_an_open_response_date_without_a_time_zone_is_read_in_the_authors_time_zone() -> None:
    """FC7: the positive control of the test above: the same date is set when the author's time zone is known."""
    data = create_open_response_outline_data(alone=True)
    get_open_response_data(data)["submission_due"]["value"] = "2026-07-06T23:59:00"
    data["author_time_zone"] = "Asia/Karachi"

    resolved = _get_open_response(data)

    assert resolved.submission_due is not None
    assert resolved.submission_due.value.isoformat() == "2026-07-06T23:59:00+05:00"


def test_an_open_response_with_text_and_a_file_upload_resolves_both_requirements() -> None:
    data = create_open_response_outline_data(alone=True)
    open_response = get_open_response_data(data)
    open_response["text_response"] = create_cited_data("optional", "12.8")
    open_response["file_upload_response"] = create_cited_data("required", "12.8")

    resolved = _get_open_response(data)

    assert (resolved.text_response, resolved.file_upload_response) == (
        ResponseRequirement.OPTIONAL,
        ResponseRequirement.REQUIRED,
    )


def _set_rubric_labels(data: dict[str, Any], criterion_label: str, option_label: str) -> list[StoryboardElement]:
    """Make the label of the criterion and of its first option the elements 12.20 and 12.21, and return them."""
    criterion = get_open_response_data(data)["criteria"][0]
    criterion["label"] = create_reference_data("12.20")
    criterion["options"][0]["label"] = create_reference_data("12.21")
    return [create_element("12.20", criterion_label), create_element("12.21", option_label)]


_WORDS = " ".join(["analysis"] * 30)


def test_a_criterion_label_over_the_limit_is_cut_at_a_word_boundary_and_kept_as_its_prompt() -> None:
    """FC1, R32: ORA fails on a longer label, so the label is cut and the full text is kept, never lost."""
    data = create_open_response_outline_data(alone=True)
    elements = _set_rubric_labels(data, _WORDS, "Unclear")

    criterion = _get_open_response(data, *elements).criteria[0]

    assert criterion.label == " ".join(["analysis"] * 11) + "…"
    assert len(criterion.label) <= MAX_RUBRIC_LABEL_LENGTH
    assert criterion.prompt == f"{_WORDS}\nIs the analysis easy to follow?"


def test_an_option_label_over_the_limit_is_cut_and_kept_as_its_explanation() -> None:
    """FC1, R32: the same for the label of an option, which keeps its own explanation after the full text."""
    data = create_open_response_outline_data(alone=True)
    elements = _set_rubric_labels(data, "Clarity", _WORDS)

    option = _get_open_response(data, *elements).criteria[0].options[0]

    assert option.label == " ".join(["analysis"] * 11) + "…"
    assert option.explanation == f"{_WORDS}\nThe reader cannot follow the analysis."


def test_a_label_over_the_limit_inside_a_word_is_cut_at_the_word_before_it() -> None:
    """R32: the cut never splits a word."""
    data = create_open_response_outline_data(alone=True)
    elements = _set_rubric_labels(data, " ".join(["abcdefg"] * 30), "Unclear")

    label = _get_open_response(data, *elements).criteria[0].label

    assert label == " ".join(["abcdefg"] * 12) + "…"


def test_a_label_of_one_long_word_is_cut_within_the_limit() -> None:
    data = create_open_response_outline_data(alone=True)
    elements = _set_rubric_labels(data, "a" * 150, "Unclear")

    label = _get_open_response(data, *elements).criteria[0].label

    assert label == "a" * (MAX_RUBRIC_LABEL_LENGTH - 1) + "…"


def test_a_label_of_the_limit_is_not_cut_and_its_prompt_is_as_written() -> None:
    """R32: the positive control of the tests above: a label that fits is copied as it is."""
    data = create_open_response_outline_data(alone=True)
    label = "a" * MAX_RUBRIC_LABEL_LENGTH
    elements = _set_rubric_labels(data, label, "b" * MAX_RUBRIC_LABEL_LENGTH)

    criterion = _get_open_response(data, *elements).criteria[0]

    assert criterion.label == label
    assert criterion.prompt == "Is the analysis easy to follow?"
    assert criterion.options[0].label == "b" * MAX_RUBRIC_LABEL_LENGTH
    assert criterion.options[0].explanation == "The reader cannot follow the analysis."


def test_a_criterion_with_no_prompt_uses_its_label_as_the_prompt() -> None:
    """R35: ORA refuses a blank criterion prompt, so the label is the prompt, with no text invented."""
    data = create_open_response_outline_data(alone=True)
    get_open_response_data(data)["criteria"][0]["prompt"] = []

    criterion = _get_open_response(data).criteria[0]

    assert (criterion.label, criterion.prompt) == ("Clarity", "Clarity")


def test_a_criterion_with_a_prompt_keeps_it() -> None:
    """R35: the positive control of the test above: a written prompt is never replaced by the label."""
    data = create_open_response_outline_data(alone=True)

    criterion = _get_open_response(data).criteria[0]

    assert criterion.prompt == "Is the analysis easy to follow?"
