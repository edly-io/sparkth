from typing import cast

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.plugins.storyboard.change_sets import set_chunk_waiting
from sparkth.plugins.storyboard.enums import ChangeSetStatus, FlagKind, FlagSeverity
from sparkth.plugins.storyboard.lib.schemas import StoryboardFlag
from sparkth.plugins.storyboard.schemas import ReviewGroup, ReviewItem
from sparkth.plugins.storyboard.summary import (
    get_course_title_or_none,
    get_module_count,
    get_modules_written,
    get_questions,
    get_review_groups,
)
from sparkth.plugins.storyboard.tests.helpers import (
    create_built_change_set,
    create_stored_change_set,
)


def create_flag(message: str, node_key: str | None = None, kept_node_key: str | None = None) -> StoryboardFlag:
    """Create a review-later flag, which names a node when a key is given."""
    return StoryboardFlag(kind=FlagKind.MISSING, message=message, node_key=node_key, kept_node_key=kept_node_key)


QUESTION = StoryboardFlag(kind=FlagKind.CONFLICT, severity=FlagSeverity.CRITICAL, message="Which date is right?")


async def test_review_flags_are_grouped_by_module_in_order_with_the_course_first(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_built_change_set(
        session,
        cast(int, current_user.id),
        [
            [create_flag("No course end date.")],
            [create_flag("Module one, first."), create_flag("Module one, second.")],
            [create_flag("Module two.")],
        ],
        plan_flags=[create_flag("No enrollment dates.")],
    )

    assert get_review_groups(change_set) == [
        ReviewGroup(
            module=None,
            title=None,
            items=[
                ReviewItem(unit=None, message="No enrollment dates."),
                ReviewItem(unit=None, message="No course end date."),
            ],
        ),
        ReviewGroup(
            module=1,
            title="Week 1",
            items=[
                ReviewItem(unit=None, message="Module one, first."),
                ReviewItem(unit=None, message="Module one, second."),
            ],
        ),
        ReviewGroup(module=2, title="Week 2", items=[ReviewItem(unit=None, message="Module two.")]),
    ]


async def test_a_module_without_review_flags_has_no_group_and_keeps_its_number(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_built_change_set(
        session, cast(int, current_user.id), [[], [], [create_flag("Module two.")]]
    )

    assert [(group.module, group.title) for group in get_review_groups(change_set)] == [(2, "Week 2")]


async def test_a_flag_on_a_component_names_its_unit(session: AsyncSession, current_user: User) -> None:
    change_set = await create_built_change_set(
        session,
        cast(int, current_user.id),
        [
            [],
            [
                create_flag("The problem has no answer.", kept_node_key="problem-1"),
                create_flag("The video is a link.", node_key="text-1"),
                create_flag("The unit has no discussion.", kept_node_key="unit-1"),
                create_flag("The section has no dates.", kept_node_key="section-1"),
            ],
            [create_flag("The problem has no answer.", kept_node_key="problem-2")],
        ],
    )

    groups = get_review_groups(change_set)

    assert [(item.unit, item.message) for item in groups[0].items] == [
        ("Light", "The problem has no answer."),
        ("Light", "The video is a link."),
        ("Light", "The unit has no discussion."),
        ("Week 1", "The section has no dates."),
    ]
    assert [item.unit for item in groups[1].items] == ["Water"]  # positive control: the other module's unit


async def test_a_flag_that_names_no_known_node_has_no_unit(session: AsyncSession, current_user: User) -> None:
    change_set = await create_built_change_set(
        session, cast(int, current_user.id), [[], [create_flag("Lost.", node_key="gone")]]
    )

    assert get_review_groups(change_set)[0].items == [ReviewItem(unit=None, message="Lost.")]


async def test_a_critical_flag_is_a_question_and_never_a_review_item(session: AsyncSession, current_user: User) -> None:
    change_set = await create_built_change_set(
        session, cast(int, current_user.id), [[create_flag("Course note.")], [create_flag("Module note.")]]
    )
    assert get_questions(change_set) == []
    await set_chunk_waiting(change_set, 2, [QUESTION], session)

    groups = get_review_groups(change_set)

    assert get_questions(change_set) == [QUESTION]
    messages = [item.message for group in groups for item in group.items]
    assert messages == ["Course note.", "Module note."]
    assert QUESTION.message not in messages


async def test_a_stale_change_set_shows_no_questions(session: AsyncSession, current_user: User) -> None:
    change_set = await create_built_change_set(session, cast(int, current_user.id), [[create_flag("Course note.")]])
    await set_chunk_waiting(change_set, 1, [QUESTION], session)
    assert change_set.status == ChangeSetStatus.BUILDING
    assert get_questions(change_set) == [QUESTION]

    change_set.status = ChangeSetStatus.STALE

    assert get_questions(change_set) == []


async def test_the_plan_flags_form_the_course_group_before_the_settings_are_written(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_built_change_set(
        session, cast(int, current_user.id), [], plan_flags=[create_flag("Plan one.")]
    )

    assert get_review_groups(change_set) == [
        ReviewGroup(module=None, title=None, items=[ReviewItem(unit=None, message="Plan one.")])
    ]


async def test_every_review_flag_lands_in_exactly_one_group(session: AsyncSession, current_user: User) -> None:
    flags_by_chunk = [
        [create_flag("Settings one."), create_flag("Settings two.")],
        [create_flag("Same."), create_flag("Same.", kept_node_key="unit-1"), create_flag("Unknown.", node_key="gone")],
        [create_flag("Module two.", kept_node_key="problem-2")],
    ]
    plan_flags = [create_flag("Plan one.")]
    change_set = await create_built_change_set(session, cast(int, current_user.id), flags_by_chunk, plan_flags)

    groups = get_review_groups(change_set)

    review_flags = [flag for flag in change_set.flags if flag["severity"] == FlagSeverity.REVIEW_LATER]
    assert len(review_flags) == 7
    assert sum(len(group.items) for group in groups) == len(review_flags)
    assert [item.message for group in groups for item in group.items] == [flag["message"] for flag in review_flags]


async def test_the_module_count_and_the_modules_written_follow_the_chunks(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_built_change_set(session, cast(int, current_user.id), [[], []])

    assert (get_module_count(change_set), get_modules_written(change_set)) == (2, 1)

    finished = await create_built_change_set(
        session, cast(int, current_user.id), [[], [], []], course_key="course-v1:Edly+P102+2026"
    )

    assert (get_module_count(finished), get_modules_written(finished)) == (2, 2)


async def test_the_course_title_is_its_excerpt_or_its_elements_text(session: AsyncSession, current_user: User) -> None:
    change_set = await create_built_change_set(session, cast(int, current_user.id), [[]])
    assert get_course_title_or_none(change_set) == "Plants"

    change_set.outline = {
        **change_set.outline,
        "settings": {**change_set.outline["settings"], "title": {"element_id": "12.1", "excerpt": "Green plants"}},
    }

    assert get_course_title_or_none(change_set) == "Green plants"

    change_set.outline = {**change_set.outline, "settings": {"title": {"element_id": "12.99"}}}

    assert get_course_title_or_none(change_set) is None


async def test_an_old_change_set_counts_its_sections_as_modules(session: AsyncSession, current_user: User) -> None:
    user_id = cast(int, current_user.id)
    change_set = await create_stored_change_set(session, user_id)

    assert (get_module_count(change_set), get_modules_written(change_set)) == (1, 0)
    assert get_questions(change_set) == []
    assert get_review_groups(change_set) == [
        ReviewGroup(module=None, title=None, items=[ReviewItem(unit=None, message="No end date.")])
    ]

    change_set.status = ChangeSetStatus.APPLIED  # an old change set was applied by the whole-course create path

    assert (get_module_count(change_set), get_modules_written(change_set)) == (1, 1)


async def test_an_old_partly_applied_change_set_counts_its_modules_as_written(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(session, cast(int, current_user.id))
    assert change_set.status == ChangeSetStatus.PROPOSED
    assert get_modules_written(change_set) == 0

    change_set.status = ChangeSetStatus.PARTLY_APPLIED

    assert get_modules_written(change_set) == 1
