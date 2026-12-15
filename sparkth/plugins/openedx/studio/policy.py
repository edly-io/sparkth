"""What a turn sent from Studio may write in its course, by the page it was sent from.

This module was generated with LLM (Claude) assistance.
"""

from dataclasses import dataclass
from enum import StrEnum

from sparkth.plugins.compose.lib.enums import StudioSurface
from sparkth.plugins.compose.lib.studio import StudioTurn, get_block_type

# The block types that hold a course's outline. A component is any other type.
CONTAINER_CATEGORIES = frozenset({"course", "chapter", "sequential", "vertical"})

# The type of a unit's block.
UNIT_CATEGORY = "vertical"

# The type of the block a whole course hangs from. A course has exactly one.
COURSE_CATEGORY = "course"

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
NO_SECOND_COURSE_BLOCK = (
    "A course cannot be created inside a course. Compose can add sections, subsections, units and "
    "components to the course that is open. Nothing was created."
)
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
    if call.locator != unit or call.category in CONTAINER_CATEGORIES:
        return OUTSIDE_OPEN_UNIT.format(unit=unit)
    return None


def _get_outline_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a write is refused on the outline page, or ``None`` when it may go ahead.

    The outline page lets a turn create sections, subsections, units and components anywhere in
    the course, and update the blocks the same turn created.
    """
    if call.action is CourseAction.UPDATE:
        return None if call.locator in turn.get_created_locators() else NOT_CREATED_THIS_TURN
    return NO_SECOND_COURSE_BLOCK if call.category == COURSE_CATEGORY else None


def get_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a tool's call is refused by the page the turn was sent from, or ``None`` when it is allowed.

    Reads are always allowed. On a unit page a turn creates components inside the open unit. On
    the outline page it creates sections, subsections, units and components anywhere in the
    course. On both it updates only the blocks it created itself. The settings page allows no write.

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
