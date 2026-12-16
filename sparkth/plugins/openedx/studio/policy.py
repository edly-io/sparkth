"""What a turn sent from Studio may write in its course, by the page it was sent from.

This module was generated with LLM (Claude) assistance.
"""

import re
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

# Types whose children a Studio turn may put in a new order, on the outline page.
REORDERED_CATEGORIES = frozenset({COURSE_CATEGORY, SECTION_CATEGORY, SUBSECTION_CATEGORY, UNIT_CATEGORY})

# Types Compose never creates. A course has one course block, and Open edX publishes the others the
# moment they exist, as course pages outside the outline.
NEVER_CREATED_CATEGORIES = frozenset({COURSE_CATEGORY, "about", "static_tab", "course_info"})

# The fields of a block that existed before a Studio turn the turn may change, by the block's type. Each
# key was checked against edx-platform and its authoring frontend. A problem's weight is left out: Studio
# answers a weight that was never set with a default it computes, so it could not be put back as it was.
PROBLEM_SETTINGS = frozenset({"max_attempts", "showanswer", "rerandomize", "show_reset_button"})
CHANGEABLE_FIELDS = {
    UNIT_CATEGORY: frozenset({"display_name", "children"}),
    SECTION_CATEGORY: frozenset({"display_name"}),
    SUBSECTION_CATEGORY: frozenset({"display_name"}),
    "html": frozenset({"data", "display_name"}),
    "problem": frozenset({"data", "display_name"}) | PROBLEM_SETTINGS,
}

# The fields of any other component a Studio turn may change.
OTHER_COMPONENT_FIELDS = frozenset({"display_name"})

# Settings that decide when, to whom and how a block is released or graded. No Studio turn sets them, on
# any block. Taken from edx-platform's inheritance mixin, the LMS mixin and the sequence block, with
# ``xml_attributes``, which could carry any of them.
RELEASE_SETTINGS = frozenset(
    {
        "start",
        "due",
        "graded",
        "format",
        "graceperiod",
        "visible_to_staff_only",
        "group_access",
        "days_early_for_beta",
        "hide_after_due",
        "show_correctness",
        "hide_from_toc",
        "self_paced",
        "relative_weeks_due",
        "in_entrance_exam",
        "is_entrance_exam",
        "is_time_limited",
        "default_time_limit_minutes",
        "is_proctored_enabled",
        "is_practice_exam",
        "is_onboarding_exam",
        "exam_review_rules",
        "course_staff_only",
        "xml_attributes",
    }
)

# Fields that are a block's content, never one of its settings.
CONTENT_SETTING_KEYS = frozenset({"data", "children"})

# What a problem's OLX may set on its root ``<problem>`` element. Open edX turns every root attribute
# into a setting when the course is exported and imported.
PROBLEM_ROOT_ATTRIBUTES = PROBLEM_SETTINGS | {"display_name"}

# The ends of what may come before a problem's root element: declarations, comments and a doctype.
_PROLOG_ENDS = (("<!--", "-->"), ("<?", "?>"), ("<!", ">"))
_ROOT_ATTRIBUTE = re.compile(r"""\s+([\w:.-]+)\s*=\s*(?:"[^"]*"|'[^']*')""")
_ROOT_END = re.compile(r"\s*/?>")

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
OUTSIDE_OPEN_UNIT_EDIT = (
    "From a unit page Compose can only change the open unit, {unit}, and the components inside it. Nothing was changed."
)
EXISTING_STRUCTURE = (
    "Compose cannot change a section or a subsection that already existed: Open edX would publish the change "
    "at once. The author can change it in Studio. Nothing was changed."
)
FIELDS_NOT_CHANGEABLE = (
    "Compose cannot change {fields} on a block of type '{category}' that existed before this reply. It can "
    "change: {allowed}. Nothing was changed."
)
RELEASE_SETTINGS_REFUSED = (
    "Compose never changes {fields}: release dates, visibility, access and grading are set by the author in "
    "Studio. Nothing was created or changed."
)
CONTENT_AS_SETTING = (
    "{fields} cannot be sent as a setting. Send content as data, put a unit's components in a new order with "
    "openedx_reorder_unit_components, and the sections, subsections or units of the outline with "
    "openedx_reorder_outline_children. Nothing was created or changed."
)
PROBLEM_ROOT_REFUSED = (
    "A problem's OLX cannot set {attributes} on its <problem> element. Keep the question in the OLX, and send "
    "max_attempts, showanswer, rerandomize or show_reset_button as settings, and weight too on a problem created "
    "in this reply. Nothing was created or changed."
)
PROBLEM_ROOT_UNREADABLE = (
    "The <problem> element of this OLX could not be read. Start the OLX with a plain <problem> element whose "
    "attributes are quoted. Nothing was created or changed."
)
OUTLINE_ORDER_FROM_UNIT_PAGE = (
    "From a unit page Compose can put only the open unit's components in a new order. The order of sections, "
    "subsections and units is changed from the course outline. Nothing was changed."
)
TYPE_NOT_CHANGEABLE = "Compose cannot change a block of type '{category}'. Nothing was changed."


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
        fields: The fields the tool sets on the block it creates or changes, such as ``data``,
            ``display_name`` or a setting's name.
        setting_keys: The names of the settings the tool sends.
        root_attributes: The attributes a problem's OLX sets on its root ``<problem>`` element, or
            ``None`` when that element could not be read.
    """

    course_id: str
    action: CourseAction
    locator: str | None = None
    category: str | None = None
    is_activity: bool = False
    fields: frozenset[str] = frozenset()
    setting_keys: frozenset[str] = frozenset()
    root_attributes: frozenset[str] | None = frozenset()


def get_problem_root_attributes(data: str | None) -> frozenset[str] | None:
    """Return the names of the attributes on a problem's root ``<problem>`` element.

    Returns ``None`` when OLX that holds a ``<problem>`` element does not start with one that can
    be read, so a root that cannot be checked is refused rather than let through.
    """
    text = (data or "").lstrip("\ufeff \t\r\n")
    while text.startswith(("<?", "<!")):
        end = next(end for start, end in _PROLOG_ENDS if text.startswith(start))
        position = text.find(end)
        if position < 0:
            return None
        text = text[position + len(end) :].lstrip()
    if not re.match(r"<problem[\s/>]", text):
        return None if "<problem" in text else frozenset()
    names = set()
    position = len("<problem")
    while attribute := _ROOT_ATTRIBUTE.match(text, position):
        names.add(attribute.group(1))
        position = attribute.end()
    return frozenset(names) if _ROOT_END.match(text, position) else None


def _is_component(category: str | None) -> bool:
    """Say whether a block to create is a component: no part of the outline, and no type Compose never creates.

    A block whose type another plugin decides, which has no category here, is a component.
    """
    return category not in OUTLINE_PARENT_CATEGORIES and category not in NEVER_CREATED_CATEGORIES


def get_changeable_fields(category: str) -> frozenset[str]:
    """Return the fields a Studio turn may set on a block of a type.

    Args:
        category: The block's type.

    Returns:
        The field names; empty for a type no turn may change.
    """
    if category in NEVER_CREATED_CATEGORIES:
        return frozenset()
    return CHANGEABLE_FIELDS.get(category, OTHER_COMPONENT_FIELDS)


def _get_field_refusal_or_none(call: CourseCall, category: str, is_new: bool) -> str | None:
    """Return why the fields a call sets are refused on a block, or ``None`` when they may be set.

    Content sent as a setting, a release setting and a setting carried on a problem's root element
    are refused on every block. A block the turn creates takes any other setting. A block that
    existed before the turn takes only the fields allowed for its type.
    """
    content = sorted(call.setting_keys & CONTENT_SETTING_KEYS)
    if content:
        return CONTENT_AS_SETTING.format(fields=", ".join(content))
    release = sorted(call.fields & RELEASE_SETTINGS)
    if release:
        return RELEASE_SETTINGS_REFUSED.format(fields=", ".join(release))
    if call.root_attributes is None:
        return PROBLEM_ROOT_UNREADABLE
    on_root = sorted(call.root_attributes - PROBLEM_ROOT_ATTRIBUTES)
    if on_root:
        return PROBLEM_ROOT_REFUSED.format(attributes=", ".join(on_root))
    if is_new:
        return None
    allowed = get_changeable_fields(category)
    if not allowed:
        return TYPE_NOT_CHANGEABLE.format(category=category)
    refused = sorted(call.fields - allowed)
    if not refused:
        return None
    return FIELDS_NOT_CHANGEABLE.format(
        fields=", ".join(refused), category=category, allowed=", ".join(sorted(allowed))
    )


def _get_unit_write_refusal_or_none(call: CourseCall, turn: StudioTurn, parent: str | None) -> str | None:
    """Return why a write is refused on a unit page, or ``None`` when it may go ahead.

    A unit page lets a turn create components inside the open unit, and change the open unit's
    title and order, and the components inside it.
    """
    unit = turn.context.block_key
    if unit is None or get_block_type(unit) != UNIT_CATEGORY:
        return NO_UNIT_OPEN
    if call.action is CourseAction.UPDATE:
        locator = call.locator or ""
        is_reorder = call.fields == {"children"} and not call.setting_keys
        if is_reorder and get_block_type(locator) in REORDERED_CATEGORIES - {UNIT_CATEGORY}:
            return OUTLINE_ORDER_FROM_UNIT_PAGE
        refusal = _get_field_refusal_or_none(call, get_block_type(locator), locator in turn.get_created_locators())
        if refusal is not None:
            return refusal
        if locator == unit or locator in turn.get_created_locators() or parent == unit:
            return None
        return OUTSIDE_OPEN_UNIT_EDIT.format(unit=unit)
    if call.locator != unit or not _is_component(call.category):
        return OUTSIDE_OPEN_UNIT.format(unit=unit)
    return _get_field_refusal_or_none(call, call.category or "", True)


def _get_outline_write_refusal_or_none(call: CourseCall, turn: StudioTurn) -> str | None:
    """Return why a write is refused on the outline page, or ``None`` when it may go ahead.

    The outline page lets a turn build the outline in its own shape: a section in the course, a
    subsection in a section, a unit in a subsection and a component in a unit. Any other pairing
    is refused, because Open edX would accept it and publish what it should not. A turn changes
    any unit or component of the course, and only the sections and subsections it created, since
    Open edX publishes a change to those at once. It also puts the children of the course, a
    section, a subsection or a unit in a new order, which Open edX publishes at once too, as it does
    when the author drags a block in Studio.
    """
    if call.action is CourseAction.UPDATE:
        locator = call.locator or ""
        category = get_block_type(locator)
        # Only the reorder tools send children, and they send no settings.
        if call.fields == {"children"} and not call.setting_keys and category in REORDERED_CATEGORIES:
            return None
        refusal = _get_field_refusal_or_none(call, category, locator in turn.get_created_locators())
        if refusal is not None:
            return refusal
        is_structure = category in (SECTION_CATEGORY, SUBSECTION_CATEGORY)
        return EXISTING_STRUCTURE if is_structure and locator not in turn.get_created_locators() else None
    if call.category in NEVER_CREATED_CATEGORIES:
        return NEVER_CREATED.format(category=call.category)
    parent_category = OUTLINE_PARENT_CATEGORIES.get(call.category or "", UNIT_CATEGORY)
    if call.locator is None or get_block_type(call.locator) != parent_category:
        block = BLOCK_NAMES.get(call.category or "", "a component").capitalize()
        return WRONG_PARENT.format(block=block, parent=BLOCK_NAMES[parent_category], locator=call.locator)
    return _get_field_refusal_or_none(call, call.category or "", True)


def get_write_refusal_or_none(call: CourseCall, turn: StudioTurn, parent: str | None = None) -> str | None:
    """Return why a tool's call is refused by the page the turn was sent from, or ``None`` when it is allowed.

    Reads are always allowed. On a unit page a turn creates components inside the open unit, and
    changes the open unit's title and order and the components inside it. On the outline page it
    creates sections, subsections, units and components, each under the kind of parent the outline
    gives it, and changes any unit or component and the sections and subsections it created. On
    both it sets only the fields allowed for the block's type, and never creates a type outside
    the outline. The settings page allows no write.

    Args:
        call: What the tool is about to do.
        turn: The Studio turn in progress.
        parent: The usage key of the parent of the block a call changes, when it was looked up.

    Returns:
        The sentence the agent passes on to the author, or ``None``.
    """
    if call.action is CourseAction.READ:
        return None
    match turn.context.surface:
        case StudioSurface.UNIT:
            return _get_unit_write_refusal_or_none(call, turn, parent)
        case StudioSurface.OUTLINE:
            return _get_outline_write_refusal_or_none(call, turn)
        case StudioSurface.SETTINGS:
            return NO_WRITES_FROM_THIS_PAGE
