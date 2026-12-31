"""Keeping the change sets the agent proposes and the storyboard courses built from them."""

import copy
from typing import Any, cast

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.plugins.storyboard.constants import GRADING_POLICY_NODE_KEY
from sparkth.plugins.storyboard.enums import AppliedChangeStatus, ChangeSetKind, ChangeSetStatus
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable, ChangeSetNotFound
from sparkth.plugins.storyboard.lib.schemas import AppliedChange, CourseChange, CourseOutline, StoryboardFlag
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse


async def create_change_set(
    kind: ChangeSetKind,
    outline: CourseOutline,
    changes: list[CourseChange],
    flags: list[StoryboardFlag],
    element_texts: dict[str, str],
    user_id: int,
    session: AsyncSession,
) -> StoryboardChangeSet:
    """Create and save a proposed change set for the author.

    Args:
        kind: Whether the changes create a course or update one.
        outline: The proposed course outline; its storyboard revisions are kept with the change set.
        changes: The proposed course changes.
        flags: What needs the author's attention.
        element_texts: The text of each storyboard element the outline cites, by element id.
        user_id: The author.
        session: The database session; it is committed.

    Returns:
        The saved change set, with its id.
    """
    change_set = StoryboardChangeSet(
        user_id=user_id,
        kind=kind,
        outline=outline.model_dump(mode="json"),
        changes=[change.model_dump(mode="json") for change in changes],
        flags=[flag.model_dump(mode="json") for flag in flags],
        element_texts=element_texts,
        revisions=[revision.model_dump(mode="json") for revision in outline.storyboard_revisions],
    )
    session.add(change_set)
    await session.commit()
    await session.refresh(change_set)
    return change_set


async def get_change_set_or_raise(change_set_id: int, user_id: int, session: AsyncSession) -> StoryboardChangeSet:
    """Get the author's change set.

    Args:
        change_set_id: The change set's id.
        user_id: The author.
        session: The database session.

    Returns:
        The change set.

    Raises:
        ChangeSetNotFound: When no such change set exists, or it belongs to another author.
    """
    change_set = await session.get(StoryboardChangeSet, change_set_id)
    if change_set is None or change_set.user_id != user_id:
        raise ChangeSetNotFound(change_set_id)
    return change_set


async def get_storyboard_course_or_none(course_id: int | None, session: AsyncSession) -> StoryboardCourse | None:
    """Get a storyboard course.

    Args:
        course_id: The course's id, or None.
        session: The database session.

    Returns:
        The storyboard course, or None when the id is None or no such course exists.
    """
    if course_id is None:
        return None
    return await session.get(StoryboardCourse, course_id)


async def set_change_set_status(
    change_set: StoryboardChangeSet, status: ChangeSetStatus, session: AsyncSession
) -> None:
    """Set a change set's status.

    Args:
        change_set: The change set to move.
        status: The new status.
        session: The database session; it is committed.
    """
    change_set.status = status
    session.add(change_set)
    await session.commit()


def _prune_outline_nodes(nodes: list[dict[str, Any]], kept_keys: set[str], children_field: str | None) -> None:
    """Prune, in place, the nodes whose key is not kept, and the same inside each node that stays.

    Args:
        nodes: The sibling nodes' data.
        kept_keys: The keys of the nodes to keep.
        children_field: The field that holds a node's children, or None for the deepest nodes.
    """
    nodes[:] = [node for node in nodes if node["key"] in kept_keys]
    if children_field is None:
        return
    next_field = {"subsections": "units", "units": "components", "components": None}[children_field]
    for node in nodes:
        _prune_outline_nodes(node[children_field], kept_keys, next_field)


def _get_applied_outline(outline: dict[str, Any], kept_keys: set[str]) -> dict[str, Any]:
    """Get the outline without the nodes that were not created, and without everything under them.

    - The grading policy is cleared when its key is not kept.
    - The course settings are required, so they stay; a setting counts as applied only when its key is in the node map.

    Args:
        outline: The outline's data; it is not changed.
        kept_keys: The keys of the nodes that were created.

    Returns:
        A copy of the outline's data.
    """
    applied: dict[str, Any] = copy.deepcopy(outline)
    _prune_outline_nodes(applied["sections"], kept_keys, "subsections")
    if GRADING_POLICY_NODE_KEY not in kept_keys:
        applied["grading"] = None
    return applied


async def create_storyboard_course(
    change_set: StoryboardChangeSet, course_key: str, applied: list[AppliedChange], session: AsyncSession
) -> StoryboardCourse:
    """Create and save the course built from a change set, and point the change set to it.

    - A change that failed is left out of the node map and the applied outline, so a later update offers it again.
    - A change that was written but could not be verified is kept, with its status, because its block exists.
    - The change set becomes applied, or partly applied when a change failed, in the same commit.

    Args:
        change_set: The proposed change set that creates the course.
        course_key: The course's key in the LMS.
        applied: How each change stands once the writer has applied it.
        session: The database session; it is committed once.

    Returns:
        The saved storyboard course.

    Raises:
        ChangeSetNotApplicable: When the change set does not create a course, is not proposed, or already has a course.
    """
    if (
        change_set.kind != ChangeSetKind.CREATE
        or change_set.status != ChangeSetStatus.PROPOSED
        or change_set.storyboard_course_id is not None
    ):
        raise ChangeSetNotApplicable(cast(int, change_set.id))
    created = [change for change in applied if change.status != AppliedChangeStatus.FAILED]
    outline = change_set.outline
    course = StoryboardCourse(
        user_id=change_set.user_id,
        publishing_plugin=outline["writer"],
        course_key=course_key,
        document_ids=[revision["document_id"] for revision in change_set.revisions],
        applied_outline=_get_applied_outline(outline, {change.node_key for change in created}),
        revisions=change_set.revisions,
        node_map={
            change.node_key: {
                "locator": change.locator,
                "fingerprint": change.fingerprint,
                "status": change.status.value,
            }
            for change in created
        },
    )
    session.add(course)
    await session.flush()
    change_set.storyboard_course_id = course.id
    failed = len(created) < len(applied)
    change_set.status = ChangeSetStatus.PARTLY_APPLIED if failed else ChangeSetStatus.APPLIED
    session.add(change_set)
    await session.commit()
    await session.refresh(course)
    return course
