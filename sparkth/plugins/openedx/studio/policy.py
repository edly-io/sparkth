"""What a turn sent from Studio may write in its course, by the page it was sent from.

This module was generated with LLM (Claude) assistance.
"""

from dataclasses import dataclass
from enum import StrEnum

from sparkth.plugins.compose.lib.enums import StudioSurface
from sparkth.plugins.compose.lib.studio import StudioTurn, get_block_type

# The types of the blocks of a course's outline, from the course down to a unit.
COURSE_CATEGORY = "course"
SECTION_CATEGORY = "chapter"
SUBSECTION_CATEGORY = "sequential"
UNIT_CATEGORY = "vertical"

# The type of parent each outline block is created under. A component is created under a unit.
OUTLINE_PARENT_CATEGORIES = {
    SECTION_CATEGORY: COURSE_CATEGORY,
    SUBSECTION_CATEGORY: SECTION_CATEGORY,
    UNIT_CATEGORY: SUBSECTION_CATEGORY,
}

# Types Compose never creates. A course has one course block, and Open edX publishes the others the
# moment they exist, as course pages outside the outline.
NEVER_CREATED_CATEGORIES = frozenset({COURSE_CATEGORY, "about", "static_tab", "course_info"})

# How the author reads each type of block in a refusal.
BLOCK_NAMES = {
    COURSE_CATEGORY: "the course",
    SECTION_CATEGORY: "a section",
    SUBSECTION_CATEGORY: "a subsection",
    UNIT_CATEGORY: "a unit",
}

# What an agent reads, and passes on to the author, when the page a turn was sent from refuses a write.
NO_UNIT_OPEN = (
    "In Studio, Compose can only add components to a unit that is open. Open a unit in Studio, "
    "then ask again. Nothing was created or changed."
)
NO_WRITES_FROM_THIS_PAGE = (
    "From this page Compose cannot create or change course content. Open the course outline or a "
    "unit in Studio, then ask again. Nothing was created or changed."
)
OUTSIDE_OPEN_UNIT = (
    "In Studio, Compose can only add components to the unit that is open, {unit}. It cannot create "
    "sections, subsections or units, or add anything elsewhere. Nothing was created."
)
NEVER_CREATED = (
    "Compose cannot create a block of type '{category}'. It can add sections, subsections, units and "
    "components to the course that is open. Nothing was created."
)
WRONG_PARENT = "{block} can only be created inside {parent}, and {locator} is not one. Nothing was created."
NOT_CREATED_THIS_TURN = (
    "In Studio, Compose can only change blocks it created in this reply. Changing content that "
    "already existed is not available yet. Nothing was changed."
)


class CourseAction(StrEnum):
    """What a tool is about to do in a course."""

    READ = "read"
    CREATE = "create"
    UPDATE = "update"


@dataclass(frozen=True)
class CourseCall:
    """One thing a tool is about to do in a course.

    Attributes:
        course_id: The course the tool was asked to work in.
        action: Whether the tool reads, creates or updates.
        locator: The block read or updated, or the parent a block is created under.
        category: The type of the block to create; ``None`` for a read, an update, or a block
            whose type another plugin decides.
        is_activity: Whether the block to create is an activity another plugin builds.
    """

    course_id: str
    action: CourseAction
    locator: str | None = None
    category: str | None = None
    is_activity: bool = False


def _is_component(category: str | None) -> bool:
    """Say whether a block to create is a component: no part of the outline, and no type Compose never creates.

    A block whose type another plugin decides, which has no category here, is a component.
    """
    return category not in OUTLINE_PARENT_CATEGORIES and category not in NEVER_CREATED_CATEGORIES


def _get_unit_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a write is refused on a unit page, or ``None`` when it may go ahead.

    A unit page lets a turn create components inside the open unit, and update the blocks the
    same turn created.
    """
    unit = turn.context.block_key
    if unit is None or get_block_type(unit) != UNIT_CATEGORY:
        return NO_UNIT_OPEN
    if call.action is CourseAction.UPDATE:
        return None if call.locator in turn.get_created_locators() else NOT_CREATED_THIS_TURN
    if call.locator != unit or not _is_component(call.category):
        return OUTSIDE_OPEN_UNIT.format(unit=unit)
    return None


def _get_outline_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a write is refused on the outline page, or ``None`` when it may go ahead.

    The outline page lets a turn build the outline in its own shape: a section in the course, a
    subsection in a section, a unit in a subsection and a component in a unit. Any other pairing
    is refused, because Open edX would accept it and publish what it should not. A turn also
    updates the blocks it created itself.
    """
    if call.action is CourseAction.UPDATE:
        return None if call.locator in turn.get_created_locators() else NOT_CREATED_THIS_TURN
    if call.category in NEVER_CREATED_CATEGORIES:
        return NEVER_CREATED.format(category=call.category)
    parent_category = OUTLINE_PARENT_CATEGORIES.get(call.category or "", UNIT_CATEGORY)
    if call.locator is None or get_block_type(call.locator) != parent_category:
        block = BLOCK_NAMES.get(call.category or "", "a component").capitalize()
        return WRONG_PARENT.format(block=block, parent=BLOCK_NAMES[parent_category], locator=call.locator)
    return None


def get_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a tool's call is refused by the page the turn was sent from, or ``None`` when it is allowed.

    Reads are always allowed. On a unit page a turn creates components inside the open unit. On
    the outline page it creates sections, subsections, units and components anywhere in the
    course, each under the kind of parent the outline gives it. On both it updates only the blocks
    it created itself, and never creates a type outside the outline. The settings page allows no write.

    Args:
        call: What the tool is about to do.
        turn: The Studio turn in progress.

    Returns:
        The sentence the agent passes on to the author, or ``None``.
    """
    if call.action is CourseAction.READ:
        return None
    match turn.context.surface:
        case StudioSurface.UNIT:
            return _get_unit_write_refusal_or_none(call, turn)
        case StudioSurface.OUTLINE:
            return _get_outline_write_refusal_or_none(call, turn)
        case StudioSurface.SETTINGS:
            return NO_WRITES_FROM_THIS_PAGE
