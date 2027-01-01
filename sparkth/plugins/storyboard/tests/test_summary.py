from typing import cast

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.plugins.storyboard.change_sets import set_chunk_waiting
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeAction,
    ChangeSetStatus,
    CourseNodeKind,
    FlagKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, StoryboardFlag
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import ReviewGroup, ReviewItem, UnsettledPart
from sparkth.plugins.storyboard.summary import (
    get_course_title_or_none,
    get_module_count,
    get_modules_written,
    get_questions,
    get_review_groups,
    get_unsettled_parts,
)
from sparkth.plugins.storyboard.tests.helpers import (
    COURSE_KEY,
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


def create_parts_changes() -> list[CourseChange]:
    """Create the changes that add a titled unit, an untitled video, a titled problem and a titled text."""
    return [
        CourseChange(action=ChangeAction.ADD, node_key=key, kind=kind, title=title)
        for key, kind, title in (
            ("u1", CourseNodeKind.UNIT, "Pieces"),
            ("v1", CourseNodeKind.VIDEO, None),
            ("p1", CourseNodeKind.PROBLEM, "Quiz 1"),
            ("t1", CourseNodeKind.TEXT, "Welcome"),
        )
    ]


def create_applied_changes(statuses: dict[str, AppliedChangeStatus]) -> list[AppliedChange]:
    """Create how each change stands once it is applied, by node key."""
    return [
        AppliedChange(node_key=key, status=status, locator=f"block-{key}", fingerprint=f"fp-{key}")
        for key, status in statuses.items()
    ]


def create_course(change_set: StoryboardChangeSet, applied: list[AppliedChange]) -> StoryboardCourse:
    """Create the unsaved course built from a change set, with a block for each change that did not fail."""
    return StoryboardCourse(
        user_id=change_set.user_id,
        publishing_plugin="openedx",
        course_key=COURSE_KEY,
        document_ids=[],
        applied_outline={},
        revisions=[],
        node_map={
            change.node_key: {"locator": change.locator, "fingerprint": change.fingerprint, "status": change.status}
            for change in applied
            if change.status != AppliedChangeStatus.FAILED
        },
    )


async def test_the_unsettled_parts_are_the_changes_not_created_changed_or_not_verified_in_change_order(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(session, cast(int, current_user.id), changes=create_parts_changes())
    applied = create_applied_changes(
        {
            "u1": AppliedChangeStatus.FAILED,
            "v1": AppliedChangeStatus.DIFFERS,
            "p1": AppliedChangeStatus.NOT_VERIFIED,
            "t1": AppliedChangeStatus.APPLIED,
        }
    )
    course = create_course(change_set, applied)

    assert get_unsettled_parts(change_set, course) == [
        UnsettledPart(title="Pieces", unit_title=None, kind="unit", status=AppliedChangeStatus.FAILED),
        UnsettledPart(title=None, unit_title=None, kind="video", status=AppliedChangeStatus.DIFFERS),
        UnsettledPart(title="Quiz 1", unit_title=None, kind="problem", status=AppliedChangeStatus.NOT_VERIFIED),
    ]


async def test_a_change_the_course_has_no_block_for_is_an_unsettled_part_that_was_not_created(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(session, cast(int, current_user.id), changes=create_parts_changes())
    applied = create_applied_changes({key: AppliedChangeStatus.APPLIED for key in ("u1", "p1", "t1")})
    course = create_course(change_set, applied)
    assert "v1" not in course.node_map

    assert get_unsettled_parts(change_set, course) == [
        UnsettledPart(title=None, unit_title=None, kind="video", status=AppliedChangeStatus.FAILED)
    ]


async def test_a_course_whose_every_part_is_applied_has_no_unsettled_parts(
    session: AsyncSession, current_user: User
) -> None:
    change_set = await create_stored_change_set(session, cast(int, current_user.id), changes=create_parts_changes())
    applied = create_applied_changes({key: AppliedChangeStatus.APPLIED for key in ("u1", "v1", "p1", "t1")})
    course = create_course(change_set, applied)

    assert get_unsettled_parts(change_set, course) == []


async def test_an_untitled_component_names_the_unit_it_is_in_and_other_parts_name_none(
    session: AsyncSession, current_user: User
) -> None:
    changes = [
        CourseChange(action=ChangeAction.ADD, node_key=key, kind=kind, title=title, parent_key=parent_key)
        for key, kind, title, parent_key in (
            ("details", CourseNodeKind.COURSE_DETAILS, None, None),
            ("u1", CourseNodeKind.UNIT, "Pieces", None),
            ("v1", CourseNodeKind.VIDEO, None, "u1"),
            ("p1", CourseNodeKind.PROBLEM, "Quiz 1", "u1"),
        )
    ]
    change_set = await create_stored_change_set(session, cast(int, current_user.id), changes=changes)
    applied = create_applied_changes({key: AppliedChangeStatus.DIFFERS for key in ("details", "u1", "v1", "p1")})
    course = create_course(change_set, applied)

    assert get_unsettled_parts(change_set, course) == [
        UnsettledPart(title=None, unit_title=None, kind="course_details", status=AppliedChangeStatus.DIFFERS),
        UnsettledPart(title="Pieces", unit_title=None, kind="unit", status=AppliedChangeStatus.DIFFERS),
        UnsettledPart(title=None, unit_title="Pieces", kind="video", status=AppliedChangeStatus.DIFFERS),
        UnsettledPart(title="Quiz 1", unit_title=None, kind="problem", status=AppliedChangeStatus.DIFFERS),
    ]
