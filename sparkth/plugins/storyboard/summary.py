"""Summary of a storyboard change set: what the course card shows while a course is built and once it is built."""

# This file was generated with LLM assistance.

from collections.abc import Mapping, Sequence
from typing import Any, cast

from sparkth.plugins.storyboard.change_sets import get_chunks
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeSetStatus,
    ChunkKind,
    ChunkStatus,
    CourseNodeKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.lib.schemas import (
    CourseIdentity,
    CourseOutline,
    ElementReference,
    OutlineNode,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CourseChunk, ReviewGroup, ReviewItem, UnsettledPart

# The statuses in which a change set without chunks has written all its modules.
WRITTEN_STATUSES = (ChangeSetStatus.APPLIED, ChangeSetStatus.PARTLY_APPLIED)

# The statuses of a part that the author must look at once the course is written.
UNSETTLED_STATUSES = (AppliedChangeStatus.FAILED, AppliedChangeStatus.DIFFERS, AppliedChangeStatus.NOT_VERIFIED)


def _get_reference_text_or_none(reference: ElementReference, element_texts: Mapping[str, str]) -> str | None:
    """Get the text a reference holds: its excerpt, else the text of its element.

    Args:
        reference: The reference to a storyboard element.
        element_texts: The text of each storyboard element, by element id.

    Returns:
        The text, or None when the reference has no excerpt and the element's text is not known.
    """
    return reference.excerpt or element_texts.get(reference.element_id)


def _get_node_title_or_none(node: OutlineNode, element_texts: Mapping[str, str]) -> str | None:
    """Get the title of an outline node.

    Args:
        node: The outline node.
        element_texts: The text of each storyboard element, by element id.

    Returns:
        The node's placeholder title, else the text of its title reference, or None when it has neither.
    """
    if node.placeholder_title is not None:
        return node.placeholder_title
    return None if node.title is None else _get_reference_text_or_none(node.title, element_texts)


def _get_unit_titles(outline: CourseOutline, element_texts: Mapping[str, str]) -> dict[str, str | None]:
    """Get the title to show for each node of an outline: its own, or its unit's for a component.

    Args:
        outline: The outline to walk.
        element_texts: The text of each storyboard element, by element id.

    Returns:
        The title by node key; a title that cannot be read is None.
    """
    titles: dict[str, str | None] = {}
    for section in outline.sections:
        titles[section.key] = _get_node_title_or_none(section, element_texts)
        for subsection in section.subsections:
            titles[subsection.key] = _get_node_title_or_none(subsection, element_texts)
            for unit in subsection.units:
                unit_title = _get_node_title_or_none(unit, element_texts)
                titles[unit.key] = unit_title
                titles.update({component.key: unit_title for component in unit.components})
    return titles


def _get_module_titles(change_set: StoryboardChangeSet) -> list[str | None]:
    """Get the title of each module's section change, in module order.

    Args:
        change_set: The change set.

    Returns:
        The titles of the section changes, in the order they were written.
    """
    return [change["title"] for change in change_set.changes if change["kind"] == CourseNodeKind.SECTION]


def _get_flag_ends(chunks: Sequence[CourseChunk], flag_count: int) -> list[int]:
    """Get where the flags of each chunk end in the change set's flags.

    Args:
        chunks: The chunks of the change set.
        flag_count: The number of flags the change set holds.

    Returns:
        The end of each chunk's flags. The first chunk, when it is not written, ends at every flag, because the flags
        held are the plan's; any other chunk that is not written ends where the chunk before it does.
    """
    ends: list[int] = []
    for chunk in chunks:
        if chunk.flags_end is not None:
            ends.append(chunk.flags_end)
        else:
            ends.append(ends[-1] if ends else flag_count)
    return ends


def _get_flags(change_set: StoryboardChangeSet) -> list[StoryboardFlag]:
    """Get the flags of a change set.

    Args:
        change_set: The change set.

    Returns:
        The flags, in the order they were raised.
    """
    return [StoryboardFlag.model_validate(flag) for flag in change_set.flags]


def _create_review_items(flags: Sequence[StoryboardFlag], unit_titles: Mapping[str, str | None]) -> list[ReviewItem]:
    """Create the review items of the review-later flags among the given ones.

    Args:
        flags: The flags to list.
        unit_titles: The title to show for each node key.

    Returns:
        An item for each review-later flag, in order; a critical flag has none.
    """
    items: list[ReviewItem] = []
    for flag in flags:
        if flag.severity != FlagSeverity.REVIEW_LATER:
            continue
        key = flag.node_key or flag.kept_node_key
        items.append(ReviewItem(unit=None if key is None else unit_titles.get(key), message=flag.message))
    return items


def get_course_title_or_none(change_set: StoryboardChangeSet) -> str | None:
    """Get the title of the course.

    Args:
        change_set: The change set.

    Returns:
        The excerpt of the title reference, else the text of its element, or None when neither is known.
    """
    reference = ElementReference.model_validate(change_set.outline["settings"]["title"])
    return _get_reference_text_or_none(reference, change_set.element_texts)


def get_course_run_or_none(change_set: StoryboardChangeSet) -> str | None:
    """Get the course run the author named.

    Args:
        change_set: The change set.

    Returns:
        The run, or None when the outline holds no course identity.
    """
    identity = change_set.outline.get("identity")
    return None if identity is None else CourseIdentity.model_validate(identity).run


def get_module_count(change_set: StoryboardChangeSet) -> int:
    """Get the number of modules of the course.

    A change set without chunks counts the sections of its outline.

    Args:
        change_set: The change set.

    Returns:
        The number of module chunks, or of outline sections without chunks.
    """
    chunks = get_chunks(change_set)
    if not chunks:
        return len(change_set.outline["sections"])
    return sum(chunk.kind == ChunkKind.MODULE for chunk in chunks)


def get_modules_written(change_set: StoryboardChangeSet) -> int:
    """Get the number of modules written so far.

    A change set without chunks has written all its modules once it is applied or partly applied, and none before.

    Args:
        change_set: The change set.

    Returns:
        The number of module chunks that are written.
    """
    chunks = get_chunks(change_set)
    if not chunks:
        return get_module_count(change_set) if change_set.status in WRITTEN_STATUSES else 0
    return sum(chunk.kind == ChunkKind.MODULE and chunk.status == ChunkStatus.WRITTEN for chunk in chunks)


def get_questions(change_set: StoryboardChangeSet) -> list[StoryboardFlag]:
    """Get the critical flags the author must answer before the build goes on.

    A change set that is not building has no questions to answer.

    Args:
        change_set: The change set.

    Returns:
        The critical flags of the chunks that wait, in chunk order.
    """
    if change_set.status != ChangeSetStatus.BUILDING:
        return []
    return [
        flag for chunk in get_chunks(change_set) if chunk.status == ChunkStatus.PENDING for flag in chunk.critical_flags
    ]


def get_review_groups(change_set: StoryboardChangeSet) -> list[ReviewGroup]:
    """Get the review-later flags grouped for the author: the course first, then each module in order.

    - The flags of the plan and of the course settings chunk form the group of no module.
    - A change set without chunks has one group of no module that holds every review-later flag.
    - A group without a review-later flag is left out.

    Args:
        change_set: The change set.

    Returns:
        The groups, in order.
    """
    flags = _get_flags(change_set)
    unit_titles = _get_unit_titles(CourseOutline.model_validate(change_set.outline), change_set.element_texts)
    chunks = get_chunks(change_set)
    if not chunks:
        groups = [ReviewGroup(module=None, title=None, items=_create_review_items(flags, unit_titles))]
        return [group for group in groups if group.items]
    module_titles = _get_module_titles(change_set)
    groups = []
    start = 0
    module = 0
    for chunk, end in zip(chunks, _get_flag_ends(chunks, len(flags)), strict=True):
        number = None
        title = None
        if chunk.kind == ChunkKind.MODULE:
            module += 1
            number = module
            title = module_titles[module - 1] if module <= len(module_titles) else None
        groups.append(
            ReviewGroup(module=number, title=title, items=_create_review_items(flags[start:end], unit_titles))
        )
        start = end
    return [group for group in groups if group.items]


def _get_unit_title_or_none(change: Mapping[str, Any], changes_by_key: Mapping[str, Mapping[str, Any]]) -> str | None:
    """Get the title of the unit an untitled change is in.

    Args:
        change: The change.
        changes_by_key: Every change of the change set, by node key.

    Returns:
        The unit's title, or None when the change has a title, is not in a unit or its unit has no title.
    """
    parent = changes_by_key.get(change["parent_key"])
    if change["title"] is not None or parent is None or parent["kind"] != CourseNodeKind.UNIT:
        return None
    return cast(str | None, parent["title"])


def get_unsettled_parts(change_set: StoryboardChangeSet, course: StoryboardCourse) -> list[UnsettledPart]:
    """Get the parts of the course that were not created, were changed in the LMS or could not be verified.

    A change the course has no block for was not created. An untitled component carries its unit's title.

    Args:
        change_set: The change set.
        course: The storyboard course built from it.

    Returns:
        The parts, in change order; empty when every part is applied.
    """
    changes_by_key = {change["node_key"]: change for change in change_set.changes}
    parts: list[UnsettledPart] = []
    for change in change_set.changes:
        node = course.node_map.get(change["node_key"])
        status = AppliedChangeStatus.FAILED if node is None else AppliedChangeStatus(cast(str, node["status"]))
        if status in UNSETTLED_STATUSES:
            unit_title = _get_unit_title_or_none(change, changes_by_key)
            parts.append(
                UnsettledPart(title=change["title"], unit_title=unit_title, kind=change["kind"], status=status)
            )
    return parts
