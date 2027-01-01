"""Keeping the change sets the agent proposes and the storyboard courses built from them."""

import copy
from collections.abc import Sequence
from typing import Any, cast

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.plugins.storyboard.constants import GRADING_POLICY_NODE_KEY
from sparkth.plugins.storyboard.enums import AppliedChangeStatus, ChangeSetKind, ChangeSetStatus, ChunkStatus
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable, ChangeSetNotFound, ChunkNotWritable
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseOutline,
    FailedNode,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import CreatedCourse
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CourseChunk
from sparkth.plugins.storyboard.types import WrittenChunk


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


async def get_storyboard_course_or_none(course_id: int, session: AsyncSession) -> StoryboardCourse | None:
    """Get a storyboard course.

    Args:
        course_id: The course's id.
        session: The database session.

    Returns:
        The storyboard course, or None when no such course exists.
    """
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


def _raise_unless_proposed_creation(change_set: StoryboardChangeSet) -> None:
    """Raise unless the change set is a proposed creation that has no course yet.

    Args:
        change_set: The change set to check.

    Raises:
        ChangeSetNotApplicable: When the change set does not create a course, is not proposed, or already has a course.
    """
    if (
        change_set.kind != ChangeSetKind.CREATE
        or change_set.status != ChangeSetStatus.PROPOSED
        or change_set.storyboard_course_id is not None
    ):
        raise ChangeSetNotApplicable(cast(int, change_set.id))


def _create_course_row(
    change_set: StoryboardChangeSet,
    course_key: str,
    url: str | None,
    applied_outline: dict[str, Any],
    node_map: dict[str, dict[str, str | None]],
) -> StoryboardCourse:
    """Create the unsaved course of a change set, with the storyboards the change set was proposed from.

    Args:
        change_set: The change set the course is built from.
        course_key: The course's key in the LMS.
        url: The address of the course outline in the LMS's authoring app, or None.
        applied_outline: The outline of the parts that were created.
        node_map: For each created node key, its block's locator, fingerprint and status.

    Returns:
        The course, not yet saved.
    """
    return StoryboardCourse(
        user_id=change_set.user_id,
        publishing_plugin=change_set.outline["writer"],
        course_key=course_key,
        url=url,
        document_ids=[revision["document_id"] for revision in change_set.revisions],
        applied_outline=applied_outline,
        revisions=change_set.revisions,
        node_map=node_map,
    )


def _create_node_map_entries(applied: Sequence[AppliedChange]) -> dict[str, dict[str, str | None]]:
    """Create the node map entries of the changes whose block exists.

    Args:
        applied: How each change stands once the writer has applied it.

    Returns:
        The entries by node key, leaving out each change that failed.
    """
    return {
        change.node_key: {"locator": change.locator, "fingerprint": change.fingerprint, "status": change.status.value}
        for change in applied
        if change.status != AppliedChangeStatus.FAILED
    }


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
    _raise_unless_proposed_creation(change_set)
    node_map = _create_node_map_entries(applied)
    course = _create_course_row(
        change_set, course_key, None, _get_applied_outline(change_set.outline, set(node_map)), node_map
    )
    session.add(course)
    await session.flush()
    change_set.storyboard_course_id = course.id
    failed = len(node_map) < len(applied)
    change_set.status = ChangeSetStatus.PARTLY_APPLIED if failed else ChangeSetStatus.APPLIED
    session.add(change_set)
    await session.commit()
    await session.refresh(course)
    return course


async def create_planned_change_set(
    outline: CourseOutline,
    chunks: Sequence[CourseChunk],
    shared_parts: Sequence[str],
    flags: Sequence[StoryboardFlag],
    element_texts: dict[str, str],
    user_id: int,
    session: AsyncSession,
) -> StoryboardChangeSet:
    """Create and save a proposed change set that creates a course in chunks, with no changes yet.

    Args:
        outline: The composed course outline; its storyboard revisions are kept with the change set.
        chunks: The chunks the course is written in, in storyboard order.
        shared_parts: The ids of the top-level elements each shared part starts at, in reading order.
        flags: What needs the author's attention.
        element_texts: The text of each storyboard element the outline cites, by element id.
        user_id: The author.
        session: The database session; it is committed.

    Returns:
        The saved change set, with its id.
    """
    change_set = StoryboardChangeSet(
        user_id=user_id,
        kind=ChangeSetKind.CREATE,
        outline=outline.model_dump(mode="json"),
        changes=[],
        flags=[flag.model_dump(mode="json") for flag in flags],
        element_texts=element_texts,
        revisions=[revision.model_dump(mode="json") for revision in outline.storyboard_revisions],
        chunks=[chunk.model_dump(mode="json") for chunk in chunks],
        shared_parts=list(shared_parts),
    )
    session.add(change_set)
    await session.commit()
    await session.refresh(change_set)
    return change_set


def get_chunks(change_set: StoryboardChangeSet) -> list[CourseChunk]:
    """Get the chunks of a change set, which a change set saved before chunks does not have.

    Args:
        change_set: The change set.

    Returns:
        The chunks in storyboard order, or an empty list.
    """
    return [CourseChunk.model_validate(chunk) for chunk in change_set.chunks or []]


def get_next_chunk_index_or_none(change_set: StoryboardChangeSet) -> int | None:
    """Get the position of the first chunk that is not written.

    Args:
        change_set: The change set.

    Returns:
        The position, or None when every chunk is written or the change set has no chunks.
    """
    for index, chunk in enumerate(get_chunks(change_set)):
        if chunk.status != ChunkStatus.WRITTEN:
            return index
    return None


async def get_building_change_set_or_none(
    user_id: int, document_ids: Sequence[int], session: AsyncSession
) -> StoryboardChangeSet | None:
    """Get the author's latest building change set that was proposed from exactly these storyboards.

    Args:
        user_id: The author.
        document_ids: The ids of the storyboard documents, in attachment order.
        session: The database session.

    Returns:
        The change set, or None when the author is building no course from these documents in this order.
    """
    statement = (
        select(StoryboardChangeSet)
        .where(StoryboardChangeSet.user_id == user_id, StoryboardChangeSet.status == ChangeSetStatus.BUILDING)
        .order_by(col(StoryboardChangeSet.id).desc())
    )
    for change_set in (await session.exec(statement)).all():
        if [revision["document_id"] for revision in change_set.revisions] == list(document_ids):
            return change_set
    return None


async def create_building_course(
    change_set: StoryboardChangeSet, created: CreatedCourse, session: AsyncSession
) -> StoryboardCourse:
    """Create and save the course run of a planned change set, with no block yet, and move the change set to building.

    The change set points to the course and becomes building in the same commit.

    Args:
        change_set: The planned change set that creates the course.
        created: The course run the writer created.
        session: The database session; it is committed once.

    Returns:
        The saved storyboard course.

    Raises:
        ChangeSetNotApplicable: When the change set does not create a course, is not proposed, already has a course,
            or has no chunks.
    """
    _raise_unless_proposed_creation(change_set)
    if not change_set.chunks:
        raise ChangeSetNotApplicable(cast(int, change_set.id))
    course = _create_course_row(
        change_set, created.course_key, created.url, _get_applied_outline(change_set.outline, set()), {}
    )
    session.add(course)
    await session.flush()
    change_set.storyboard_course_id = course.id
    change_set.status = ChangeSetStatus.BUILDING
    session.add(change_set)
    await session.commit()
    await session.refresh(course)
    return course


def _raise_unless_chunk_in_status(
    change_set: StoryboardChangeSet, chunks: Sequence[CourseChunk], index: int, status: ChunkStatus
) -> None:
    """Raise unless the chunk is in the given status.

    Args:
        change_set: The change set the chunks belong to.
        chunks: The chunks of the change set.
        index: The position of the chunk.
        status: The status the chunk must be in.

    Raises:
        ChunkNotWritable: When the change set has no chunk at the position, or the chunk is in another status.
    """
    if not 0 <= index < len(chunks) or chunks[index].status != status:
        raise ChunkNotWritable(cast(int, change_set.id), index)


def _set_chunk(change_set: StoryboardChangeSet, chunks: Sequence[CourseChunk], index: int, **fields: Any) -> None:
    """Replace the stored chunks with the given ones, with fields of one chunk changed.

    Args:
        change_set: The change set to change.
        chunks: The chunks of the change set.
        index: The position of the chunk to change.
        **fields: The chunk's new field values.
    """
    updated = [*chunks]
    updated[index] = chunks[index].model_copy(update=fields)
    change_set.chunks = [chunk.model_dump(mode="json") for chunk in updated]


async def set_chunk_waiting(
    change_set: StoryboardChangeSet, index: int, critical_flags: Sequence[StoryboardFlag], session: AsyncSession
) -> None:
    """Keep the critical flags a pending chunk waits on.

    Args:
        change_set: The change set the chunk belongs to.
        index: The position of the chunk.
        critical_flags: The critical flags the author must answer before the chunk is written.
        session: The database session; it is committed.

    Raises:
        ChunkNotWritable: When the chunk is not pending.
    """
    chunks = get_chunks(change_set)
    _raise_unless_chunk_in_status(change_set, chunks, index, ChunkStatus.PENDING)
    _set_chunk(change_set, chunks, index, critical_flags=list(critical_flags))
    session.add(change_set)
    await session.commit()


async def set_chunk_writing_or_raise(change_set: StoryboardChangeSet, index: int, session: AsyncSession) -> None:
    """Mark the next chunk as being written.

    The change set is read again with its row locked, so two writers cannot both take the chunk.

    Args:
        change_set: The change set the chunk belongs to.
        index: The position of the chunk.
        session: The database session; it is committed.

    Raises:
        ChunkNotWritable: When the change set is not building, the chunk is not pending or an earlier chunk is not
            written.
    """
    await session.refresh(change_set, with_for_update=True)
    chunks = get_chunks(change_set)
    if change_set.status != ChangeSetStatus.BUILDING:
        raise ChunkNotWritable(cast(int, change_set.id), index)
    _raise_unless_chunk_in_status(change_set, chunks, index, ChunkStatus.PENDING)
    if any(earlier.status != ChunkStatus.WRITTEN for earlier in chunks[:index]):
        raise ChunkNotWritable(cast(int, change_set.id), index)
    _set_chunk(change_set, chunks, index, status=ChunkStatus.WRITING)
    session.add(change_set)
    await session.commit()


async def set_chunk_pending(change_set: StoryboardChangeSet, index: int, session: AsyncSession) -> None:
    """Put a chunk that is being written back to pending, because it left no block.

    Args:
        change_set: The change set the chunk belongs to.
        index: The position of the chunk.
        session: The database session; it is committed.

    Raises:
        ChunkNotWritable: When the chunk is not being written.
    """
    chunks = get_chunks(change_set)
    _raise_unless_chunk_in_status(change_set, chunks, index, ChunkStatus.WRITING)
    _set_chunk(change_set, chunks, index, status=ChunkStatus.PENDING)
    session.add(change_set)
    await session.commit()


def _get_finished_status(change_set: StoryboardChangeSet, course: StoryboardCourse) -> ChangeSetStatus:
    """Get the status of a change set whose chunks are all written.

    Args:
        change_set: The change set.
        course: The course built from the change set.

    Returns:
        Partly applied when a change of the change set has no block in the course, applied otherwise.
    """
    if any(change["node_key"] not in course.node_map for change in change_set.changes):
        return ChangeSetStatus.PARTLY_APPLIED
    return ChangeSetStatus.APPLIED


async def set_chunk_written(
    change_set: StoryboardChangeSet, course: StoryboardCourse, written: WrittenChunk, session: AsyncSession
) -> None:
    """Keep what a chunk wrote: its changes, flags, blocks and the outline that holds it, and mark it written.

    - The blocks of the changes that did not fail are added to the course's node map and applied outline.
    - After the last chunk, the change set is applied, or partly applied when a change has no block.

    Args:
        change_set: The building change set the chunk belongs to.
        course: The course built from the change set.
        written: The chunk as the writer wrote it.
        session: The database session; the change set and the course are committed together.

    Raises:
        ChunkNotWritable: When the chunk is not being written.
    """
    chunks = get_chunks(change_set)
    _raise_unless_chunk_in_status(change_set, chunks, written.index, ChunkStatus.WRITING)
    change_set.outline = written.outline.model_dump(mode="json")
    change_set.changes = [*change_set.changes, *(change.model_dump(mode="json") for change in written.changes)]
    change_set.flags = [*change_set.flags, *(flag.model_dump(mode="json") for flag in written.flags)]
    change_set.element_texts = {**change_set.element_texts, **written.element_texts}
    _set_chunk(
        change_set,
        chunks,
        written.index,
        status=ChunkStatus.WRITTEN,
        flags_end=len(change_set.flags),
        failed_nodes=[
            FailedNode(key=change.node_key, reason=change.message or None)
            for change in written.applied
            if change.status == AppliedChangeStatus.FAILED
        ],
        critical_flags=[],
    )
    course.node_map = {**course.node_map, **_create_node_map_entries(written.applied)}
    course.applied_outline = _get_applied_outline(change_set.outline, set(course.node_map))
    if get_next_chunk_index_or_none(change_set) is None:
        change_set.status = _get_finished_status(change_set, course)
    session.add(course)
    session.add(change_set)
    await session.commit()
