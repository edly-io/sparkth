"""The tools of the storyboard agent: reading attached storyboards, planning a course and building it in chunks."""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from functools import partial
from typing import cast

from pydantic import ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import current_user_id
from sparkth.lib.db import session_scope
from sparkth.lib.frontend import get_plugin_display_info
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.log import get_logger
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.time_zone import get_user_time_zone_or_none
from sparkth.plugins.storyboard.change_sets import (
    create_building_course,
    create_change_set,
    create_planned_change_set,
    create_storyboard_course,
    get_change_set_or_raise,
    get_chunks,
    get_next_chunk_index_or_none,
    get_storyboard_course_or_none,
    set_change_set_status,
    set_chunk_pending,
    set_chunk_waiting,
    set_chunk_writing_or_raise,
    set_chunk_written,
)
from sparkth.plugins.storyboard.changes import (
    get_course_details_change_or_none,
    get_create_changes,
    get_grading_change_or_none,
    get_section_changes,
)
from sparkth.plugins.storyboard.chunks import (
    create_course_chunks,
    create_module_check_outline,
    create_outline_with_module,
    create_outline_with_settings,
    create_plan_outline,
    create_settings_check_outline,
    get_chunk_ranges,
    get_plan_errors,
    get_settings_errors,
    get_shared_part_starts,
    get_unused_assignment_type_errors,
    get_used_grading_or_none,
)
from sparkth.plugins.storyboard.constants import (
    BUILD_STALE_REFUSAL,
    MISSING_COURSE_IDENTITY_REPLY,
    OUTLINE_STALE_REFUSAL,
    OUTLINE_UNUSED_STORYBOARD_REFUSAL,
    PLAN_STALE_REFUSAL,
    PLAN_UNUSED_STORYBOARD_REFUSAL,
    REPLY_REASONS_LIMIT,
)
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeSetKind,
    ChangeSetStatus,
    ChunkStatus,
    CourseNodeKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.exceptions import (
    ChangeSetNotApplicable,
    ChangeSetNotFound,
    ChunkNotWritable,
    StoryboardNotAttached,
    StoryboardReaderUnavailable,
)
from sparkth.plugins.storyboard.fidelity import get_fidelity_report, get_referenced_element_ids
from sparkth.plugins.storyboard.lib.exceptions import (
    CourseNotCreated,
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.hooks import STORYBOARD_READERS, CourseWriter, get_usable_writers
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseIdentity,
    CourseOutline,
    FailedNode,
    StoryboardFlag,
    StoryboardResult,
)
from sparkth.plugins.storyboard.lib.types import (
    CourseFile,
    CreatedCourse,
    FidelityReport,
    Storyboard,
    StoryboardElement,
)
from sparkth.plugins.storyboard.listing import (
    get_document_listing,
    get_element_listing_lines,
    get_module_list_lines,
    join_with_reasons,
)
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.reading import get_attached_storyboard_ids, get_attached_storyboards
from sparkth.plugins.storyboard.references import get_elements_by_id, get_reference_text
from sparkth.plugins.storyboard.schemas import CoursePlan, CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.types import ChunkComposition, ChunkRanges, ChunkScope, ReadStoryboard, WrittenChunk

logger = get_logger(__name__)

# The statuses of a change set whose course was created in chunks and is being built or is built.
_BUILT_STATUSES = (ChangeSetStatus.BUILDING, ChangeSetStatus.APPLIED, ChangeSetStatus.PARTLY_APPLIED)


def get_lms_name(writer_name: str) -> str:
    """Get the name of the LMS a course writer builds in.

    Args:
        writer_name: The name of the course writer, which is its plugin's name.

    Returns:
        The plugin's display name, untranslated, or the writer's name when the plugin declared none.
    """
    info = get_plugin_display_info(writer_name)
    return writer_name if info is None else info.display_name


def _get_writer_listing(writers: Sequence[CourseWriter]) -> list[str]:
    """Get the lines that name the course writers the author can use.

    Args:
        writers: The usable writers.

    Returns:
        One line per writer, or one line saying there is none.
    """
    if not writers:
        return ["Course writers: none: storyboards can't be built in any LMS this author can use."]
    return [
        f"Course writer: {writer.name} builds in {get_lms_name(writer.name)} "
        f"(problem kinds: {', '.join(sorted(kind.value for kind in writer.problem_kinds))})"
        for writer in writers
    ]


def _get_reader_label(reader_name: str) -> str:
    """Get the label the author knows a storyboard source by.

    Args:
        reader_name: The name of the reader.

    Returns:
        The reader's label, untranslated, or its name when no reader has that name.
    """
    for _plugin, reader in STORYBOARD_READERS.iter_items():
        if reader.name == reader_name:
            return reader.label
    return reader_name


def _get_read_failure(document_id: int, error: Exception) -> ToolFailure:
    """Get the failure that tells the agent why a storyboard could not be read.

    Args:
        document_id: The document that was being read.
        error: What the reading raised.

    Returns:
        The failure, with a message of its own for each cause.
    """
    if isinstance(error, StoryboardNotAttached):
        message = (
            f"Document {document_id} is not an attached storyboard. Only documents listed as storyboards can be "
            "read: end your step with a structured reply with needs_attached_storyboards."
        )
    elif isinstance(error, StoryboardReaderUnavailable):
        message = (
            f"Document {document_id} cannot be read: {_get_reader_label(error.reader_name)} is not available to "
            "the author. Tell the author to ask an administrator for access."
        )
    elif isinstance(error, StoryboardSourceNotConnected):
        message = (
            f"Document {document_id} cannot be read: the author has not connected "
            f"{_get_reader_label(error.reader_name)}. Ask them to connect it in Sparkth, then try again."
        )
    elif isinstance(error, StoryboardFormatNotSupported):
        message = (
            f"Document {document_id} is not in a format its source can read as a storyboard, such as a Word file. "
            "Ask the author to save it in a supported format and attach it again."
        )
    else:
        message = (
            f"Document {document_id} cannot be opened: the author may not have access to it, or it was removed. "
            "Ask the author to check the sharing and attach it again."
        )
    return ToolFailure(message)


async def _get_storyboards_or_raise(document_ids: Sequence[int], session: AsyncSession) -> list[ReadStoryboard]:
    """Get the attached storyboards, each read afresh, turning every refusal into a failure naming the document.

    Args:
        document_ids: The ids of the attached documents.
        session: The database session.

    Returns:
        The storyboards in the order of the ids.

    Raises:
        ToolFailure: When no document is given, or one cannot be read.
    """
    if not document_ids:
        raise ToolFailure(
            "No storyboard is attached. Links pasted in the message are not read: end your step with a structured "
            "reply with needs_attached_storyboards, so the author attaches them with Create from storyboard."
        )
    read: list[ReadStoryboard] = []
    for document_id in document_ids:
        try:
            read.extend(await get_attached_storyboards([document_id], session))
        except (
            StoryboardNotAttached,
            StoryboardReaderUnavailable,
            StoryboardSourceNotConnected,
            StoryboardNotReadable,
            StoryboardFormatNotSupported,
        ) as error:
            logger.warning("Storyboard document %s could not be read: %s", document_id, type(error).__name__)
            raise _get_read_failure(document_id, error) from error
    return read


async def storyboard_read_documents(document_ids: list[int]) -> str:
    """Read the attached storyboards afresh and list every element with its id, then the course writers.

    Give it the ids of every document the conversation lists as a storyboard, in the order listed. Each element is
    one line, `[<id>] <kind>: <text>`, with bold, italic, underline, highlight, text colour and links marked up and
    children indented. Place elements by id, and cite excerpts without the markup. Unaccepted suggestions are left
    out and counted.
    """
    async with session_scope() as session:
        read = await _get_storyboards_or_raise(document_ids, session)
    writers = await get_usable_writers()
    lines = [line for item in read for line in get_document_listing(item.storyboard)]
    return "\n".join([*lines, *_get_writer_listing(writers)])


async def _get_outline_writer_or_raise(writer_name: str) -> CourseWriter:
    """Get the usable course writer an outline names.

    Args:
        writer_name: The writer's name, as the outline gives it.

    Returns:
        The writer.

    Raises:
        ToolFailure: When no usable writer has the name; the failure lists the LMSs that can be used.
    """
    writers = await get_usable_writers()
    for writer in writers:
        if writer.name == writer_name:
            return writer
    supported = ", ".join(get_lms_name(writer.name) for writer in writers) or "no LMS this author can use"
    raise ToolFailure(
        f"Storyboards can't be built in {writer_name} for this author. They can be built in: {supported}. "
        "Never build the course in another LMS on your own: end your step with a structured reply with "
        "requested_lms and supported_lms."
    )


async def _raise_for_unused_storyboards(used_ids: Sequence[int], refusal: str, session: AsyncSession) -> None:
    """Refuse an outline or a plan that leaves out a storyboard the author attached.

    Args:
        used_ids: The ids of the storyboards the outline or plan names.
        refusal: The line that refuses one storyboard, with `{document_id}` where its id goes.
        session: The database session.

    Raises:
        ToolFailure: When an attached storyboard is not among the used ones; one line names each.
    """
    unused = [document_id for document_id in await get_attached_storyboard_ids(session) if document_id not in used_ids]
    if unused:
        raise ToolFailure("\n".join(refusal.format(document_id=document_id) for document_id in unused))


def _get_element_texts(outline: CourseOutline, storyboards: Sequence[Storyboard]) -> dict[str, str]:
    """Get the text of every storyboard element the outline cites.

    Args:
        outline: The outline.
        storyboards: The storyboards it cites.

    Returns:
        Each cited element's text, by element id.
    """
    elements = get_elements_by_id(storyboards)
    return {element_id: elements[element_id].text for element_id in get_referenced_element_ids(outline)}


def _get_flag_lines(flags: Sequence[StoryboardFlag]) -> list[str]:
    """Get the lines that say which flags the author will see.

    Args:
        flags: The flags of a change set.

    Returns:
        One line saying there is no flag, or a heading and one line per flag.
    """
    if not flags:
        return ["No flags."]
    flag_lines = [f"- {flag.severity.value}, {flag.kind.value}: {flag.message}" for flag in flags]
    return ["Flags the author will see:", *flag_lines]


def _get_check_reply(change_set_id: int, flags: Sequence[StoryboardFlag]) -> str:
    """Get the reply that says a change set was saved and which flags the author will see.

    Args:
        change_set_id: The saved change set's id.
        flags: The flags of the change set.

    Returns:
        The reply.
    """
    return "\n".join([f"Change set {change_set_id} saved.", *_get_flag_lines(flags)])


def _get_waiting_reply(part: str, flags: Sequence[StoryboardFlag]) -> str:
    """Get the reply that says nothing was written because a part waits for the author's answers.

    Args:
        part: The part that waits, such as "The plan" or "Module 3".
        flags: The critical flags of the part.

    Returns:
        The reply, asking the agent to end its step with the question of each flag.
    """
    lines = [
        f"Nothing was written: {part} waits for the author's answers. End your step with a structured reply that "
        "lists the question of each critical flag in critical_questions:"
    ]
    return "\n".join([*lines, *(f"- {flag.message}" for flag in flags)])


def _create_outline_in_author_time_zone(outline: CourseOutline) -> CourseOutline:
    """Create a copy of an outline that holds the time zone of the turn's author.

    The zone always comes from the turn, so one the agent wrote into the outline is replaced.

    Args:
        outline: The outline.

    Returns:
        The outline with the author's time zone, or with none when the turn named none.
    """
    time_zone = get_user_time_zone_or_none()
    return outline.model_copy(update={"author_time_zone": None if time_zone is None else time_zone.key})


async def storyboard_check_outline(outline: CourseOutline) -> str:
    """Check a course outline against the attached storyboards and save it as a change set for approval.

    Returns the change set's id and the flags the author will see. When the check finds errors, it returns
    them all, one per line: fix each one and check again. Nothing is saved until the outline has no errors.
    An outline without the course identity is not checked: the reply asks the author for it.
    """
    if outline.identity is None:
        return MISSING_COURSE_IDENTITY_REPLY
    outline = _create_outline_in_author_time_zone(outline)
    writer = await _get_outline_writer_or_raise(outline.writer)
    async with session_scope() as session:
        document_ids = [revision.document_id for revision in outline.storyboard_revisions]
        await _raise_for_unused_storyboards(document_ids, OUTLINE_UNUSED_STORYBOARD_REFUSAL, session)
        read = await _get_storyboards_or_raise(document_ids, session)
        storyboards = [item.storyboard for item in read]
        report = get_fidelity_report(outline, storyboards, writer)
        if report.errors:
            raise ToolFailure("\n".join(report.errors))
        flags = [*outline.flags, *report.flags]
        changes = get_create_changes(outline, storyboards, flags)
        texts = _get_element_texts(outline, storyboards)
        change_set = await create_change_set(
            ChangeSetKind.CREATE, outline, changes, flags, texts, current_user_id(), session
        )
    return _get_check_reply(cast(int, change_set.id), flags)


async def _get_proposed_change_set_or_raise(
    change_set_id: int, user_id: int, session: AsyncSession
) -> StoryboardChangeSet:
    """Get the author's change set that is waiting to create a course.

    Args:
        change_set_id: The change set's id.
        user_id: The author.
        session: The database session.

    Returns:
        The change set.

    Raises:
        ToolFailure: When the author has no such change set, or it cannot create a course any more.
    """
    try:
        change_set = await get_change_set_or_raise(change_set_id, user_id, session)
    except ChangeSetNotFound as error:
        raise ToolFailure(f"Change set {change_set_id} does not exist.") from error
    if change_set.kind != ChangeSetKind.CREATE:
        raise ToolFailure(f"Change set {change_set_id} does not create a course.")
    if change_set.status == ChangeSetStatus.BUILDING:
        raise ToolFailure(
            f"Change set {change_set_id} already has its course, which is being built. Do not create it again and do "
            "not plan again: call storyboard_read_module with it to go on writing the course."
        )
    if change_set.status != ChangeSetStatus.PROPOSED or change_set.storyboard_course_id is not None:
        raise ToolFailure(
            f"Change set {change_set_id} was already applied or is stale, so it cannot create a course again. "
            "Check a new outline to build another."
        )
    return change_set


def _is_stale(change_set: StoryboardChangeSet, read: Sequence[ReadStoryboard]) -> bool:
    """Check whether any storyboard has a revision other than the one a change set was checked against.

    Args:
        change_set: The change set.
        read: The storyboards as they were just read.

    Returns:
        True when a revision differs, or a storyboard is missing or extra.
    """
    checked = {revision["document_id"]: revision["revision"] for revision in change_set.revisions}
    return checked != {item.storyboard.document_id: item.storyboard.revision for item in read}


async def _raise_if_stale(
    change_set: StoryboardChangeSet, read: Sequence[ReadStoryboard], refusal: str, session: AsyncSession
) -> None:
    """Mark a change set stale and refuse when a storyboard changed since the change set was checked.

    Args:
        change_set: The change set.
        read: The storyboards as they were just read.
        refusal: The message of the refusal.
        session: The database session.

    Raises:
        ToolFailure: When any storyboard has another revision than the one the change set was checked against.
    """
    if _is_stale(change_set, read):
        await set_change_set_status(change_set, ChangeSetStatus.STALE, session)
        raise ToolFailure(refusal)


def _get_applied_elsewhere_failure(change_set_id: int, course_key: str) -> ToolFailure:
    """Get the failure that says another call applied a change set while its course was being created.

    Args:
        change_set_id: The change set's id.
        course_key: The key of the course that was created and not recorded.

    Returns:
        The failure.
    """
    logger.error("Change set %s was applied by another call while course %s was built", change_set_id, course_key)
    return ToolFailure(
        f"Change set {change_set_id} was applied by another call, so course {course_key} "
        "was not recorded. Tell the author."
    )


async def _create_course_or_raise(writer: CourseWriter, identity: CourseIdentity, title: str) -> CreatedCourse:
    """Create the course in the LMS, and refuse to go on when learners could see it.

    - A course that is visible to learners exists afterwards, and nothing is written to it.

    Args:
        writer: The course writer of the LMS.
        identity: The course's organisation, number and run.
        title: The course's title.

    Returns:
        The created course.

    Raises:
        ToolFailure: When the LMS refuses the run, or the course is visible to learners.
    """
    try:
        created = await writer.create_course(identity, title)
    except CourseNotCreated as error:
        logger.warning("The %s course writer refused the course run: %s", writer.name, error.message)
        raise ToolFailure(f"{error.message} No course was created: ask the author for another run.") from error
    if not created.hidden_from_learners:
        logger.error("Course %s was created visible to learners, so nothing was written to it", created.course_key)
        raise ToolFailure(
            f"The course {created.course_key} was created but is visible to learners, so nothing was written to it. "
            f"Tell the author to hide or delete it in {created.url}, and do not try again."
        )
    return created


async def _get_course_files(changes: Sequence[CourseChange], read: Sequence[ReadStoryboard]) -> list[CourseFile]:
    """Get the files the changes carry, each fetched now through the reader of its storyboard.

    Image addresses expire, so nothing is kept from an earlier read.

    - A file that cannot be fetched is logged and left out, and the writer fails the changes that need it.

    Args:
        changes: The changes; each lists the elements of the images it carries.
        read: The storyboards as they were just read.

    Returns:
        One file per image element, in the order the changes first need them.
    """
    elements = get_elements_by_id([item.storyboard for item in read])
    readers = {element.id: item.reader for item in read for element in item.storyboard.all_elements}
    files: list[CourseFile] = []
    for element_id in dict.fromkeys(element_id for change in changes for element_id in change.files):
        try:
            files.append(await readers[element_id].get_course_file(elements[element_id]))
        except (StoryboardSourceNotConnected, StoryboardNotReadable) as error:
            logger.warning("The file of element %s could not be fetched: %s", element_id, type(error).__name__)
    return files


def _get_not_created(applied: Sequence[AppliedChange]) -> list[FailedNode]:
    """Get the changes that failed, each by node key and reason.

    Args:
        applied: How each change stands.

    Returns:
        One failed node per failed change; its reason is the writer's message, or None when it gave none.
    """
    return [
        FailedNode(key=change.node_key, reason=change.message or None)
        for change in applied
        if change.status == AppliedChangeStatus.FAILED
    ]


def _get_keys_with_status(applied: Sequence[AppliedChange], status: AppliedChangeStatus) -> list[str]:
    """Get the node keys of the changes that stand in a status.

    Args:
        applied: How each change stands.
        status: The status.

    Returns:
        The node keys, in order.
    """
    return [change.node_key for change in applied if change.status == status]


def _get_review_later_count(flags: Sequence[StoryboardFlag]) -> int:
    """Get how many flags the author reviews after the course is built.

    Args:
        flags: The flags of a change set.

    Returns:
        The number of review-later flags.
    """
    return sum(1 for flag in flags if flag.severity == FlagSeverity.REVIEW_LATER)


def _create_result_with_counts(result: StoryboardResult, kinds: Iterable[CourseNodeKind]) -> StoryboardResult:
    """Create a copy of a result that counts the course parts of the given kinds.

    Args:
        result: The result.
        kinds: The kind of each part that exists in the LMS.

    Returns:
        The result with its counts of sections, subsections, units and components.
    """
    counts = Counter(kinds)
    return result.model_copy(
        update={
            "sections": counts[CourseNodeKind.SECTION],
            "subsections": counts[CourseNodeKind.SUBSECTION],
            "units": counts[CourseNodeKind.UNIT],
            "components": counts[CourseNodeKind.TEXT] + counts[CourseNodeKind.VIDEO] + counts[CourseNodeKind.PROBLEM],
        }
    )


def _create_result(
    created: CreatedCourse,
    changes: Sequence[CourseChange],
    applied: Sequence[AppliedChange],
    flags: Sequence[StoryboardFlag],
) -> StoryboardResult:
    """Create what the agent reports about a course that was built in one call.

    Args:
        created: The course the writer created.
        changes: The changes that were applied.
        applied: How each change stands.
        flags: The flags of the change set.

    Returns:
        The result, counting every part that exists in the LMS, whatever its status.
    """
    kinds = {change.node_key: change.kind for change in changes}
    result = StoryboardResult(
        course_key=created.course_key,
        studio_url=created.url,
        not_created=_get_not_created(applied),
        differs=_get_keys_with_status(applied, AppliedChangeStatus.DIFFERS),
        not_verified=_get_keys_with_status(applied, AppliedChangeStatus.NOT_VERIFIED),
        review_later_count=_get_review_later_count(flags),
    )
    built = (kinds[change.node_key] for change in applied if change.status != AppliedChangeStatus.FAILED)
    return _create_result_with_counts(result, built)


def _create_course_result(change_set: StoryboardChangeSet, course: StoryboardCourse) -> StoryboardResult:
    """Create what the agent reports about a course whose every chunk is written.

    Args:
        change_set: The change set the course was built from.
        course: The course.

    Returns:
        The result, counting every part that has a block in the course, whatever its status.
    """
    statuses = {key: entry["status"] for key, entry in course.node_map.items()}
    result = StoryboardResult(
        course_key=course.course_key,
        studio_url=course.url,
        not_created=[node for chunk in get_chunks(change_set) for node in chunk.failed_nodes],
        differs=[key for key, status in statuses.items() if status == AppliedChangeStatus.DIFFERS],
        not_verified=[key for key, status in statuses.items() if status == AppliedChangeStatus.NOT_VERIFIED],
        review_later_count=_get_review_later_count([StoryboardFlag.model_validate(f) for f in change_set.flags]),
    )
    built = (CourseNodeKind(change["kind"]) for change in change_set.changes if change["node_key"] in statuses)
    return _create_result_with_counts(result, built)


def _get_built_reply(change_set: StoryboardChangeSet, course: StoryboardCourse) -> str:
    """Get the reply that says the course is built and holds the result to end with.

    Args:
        change_set: The change set the course was built from.
        course: The course.

    Returns:
        The reply.
    """
    result = _create_course_result(change_set, course)
    return f"The course is built. End with this result:\n{result.model_dump_json()}"


async def storyboard_create_course(change_set_id: int) -> StoryboardResult:
    """Create the course of a checked change set in the author's LMS as an unpublished, staff-only draft.

    Give it the id that storyboard_check_outline returned. It reads the storyboards again and refuses when
    one changed since the check. The author approves the call before it runs.
    """
    async with session_scope() as session:
        change_set = await _get_proposed_change_set_or_raise(change_set_id, current_user_id(), session)
        outline = CourseOutline.model_validate(change_set.outline)
        changes = [CourseChange.model_validate(change) for change in change_set.changes]
        if outline.identity is None:
            raise ToolFailure("The change set has no course identity: check a new outline that has one.")
        read = await _get_storyboards_or_raise([revision["document_id"] for revision in change_set.revisions], session)
        await _raise_if_stale(change_set, read, OUTLINE_STALE_REFUSAL, session)
        writer = await _get_outline_writer_or_raise(outline.writer)
        elements = get_elements_by_id([item.storyboard for item in read])
        title = get_reference_text(outline.settings.title, elements)
        created = await _create_course_or_raise(writer, outline.identity, title)
        files = await _get_course_files(changes, read)
        applied = await writer.apply_changes(created.course_key, changes, files)
        try:
            await create_storyboard_course(change_set, created.course_key, applied, session)
        except ChangeSetNotApplicable as error:
            raise _get_applied_elsewhere_failure(change_set_id, created.course_key) from error
    return _create_result(created, changes, applied, [StoryboardFlag.model_validate(flag) for flag in change_set.flags])


def _get_plan_report_or_raise(
    plan: CoursePlan, outline: CourseOutline, storyboards: Sequence[Storyboard], writer: CourseWriter
) -> FidelityReport:
    """Get the fidelity report of a plan's outline, refusing a plan with any error.

    Args:
        plan: The course plan.
        outline: The plan's outline.
        storyboards: The storyboards as they were just read.
        writer: The course writer the plan is for.

    Returns:
        The report, with no error.

    Raises:
        ToolFailure: When the plan or the outline has an error; one line names each.
    """
    report = get_fidelity_report(outline, storyboards, writer, ChunkScope(elements=()))
    errors = [*get_plan_errors(plan, storyboards), *report.errors]
    if errors:
        raise ToolFailure("\n".join(errors))
    return report


def _get_span(elements: Sequence[StoryboardElement]) -> str:
    """Get the first and the last element of a part.

    Args:
        elements: The top-level elements of the part, in reading order.

    Returns:
        The ids of the first and the last element, or "none" when the part has no element.
    """
    if not elements:
        return "none"
    return f"[{elements[0].id}] to [{elements[-1].id}]"


def _get_range_lines(ranges: ChunkRanges) -> list[str]:
    """Get the lines that say where the front matter, each module and each shared part runs.

    Args:
        ranges: The top-level elements of each chunk and of each shared part.

    Returns:
        One line for the front matter, one for each module and one for each shared part.
    """
    front_matter, *modules = ranges.chunks
    return [
        f"Front matter: {_get_span(front_matter)}",
        *(f"Module {number}: {_get_span(module)}" for number, module in enumerate(modules, start=1)),
        *(f"Shared part {number}: {_get_span(part)}" for number, part in enumerate(ranges.shared, start=1)),
    ]


async def storyboard_plan_course(plan: CoursePlan) -> str:
    """Check a course plan against the attached storyboards and save it as a change set for the author to approve.

    Returns the change set's id, the flags the author will see, and the first and last element of the front matter,
    each module and each shared part. A part runs up to the next part's start. When the check finds errors, it
    returns them all, one per line: fix each one and plan again. A plan with a critical flag is not saved: the reply
    lists the questions to ask the author. A plan without the course identity is not checked: the reply asks the
    author for it. Modules are written to the course only after the author approves.
    """
    if plan.identity is None:
        return MISSING_COURSE_IDENTITY_REPLY
    writer = await _get_outline_writer_or_raise(plan.writer)
    async with session_scope() as session:
        document_ids = [revision.document_id for revision in plan.storyboard_revisions]
        await _raise_for_unused_storyboards(document_ids, PLAN_UNUSED_STORYBOARD_REFUSAL, session)
        storyboards = [item.storyboard for item in await _get_storyboards_or_raise(document_ids, session)]
        outline = _create_outline_in_author_time_zone(create_plan_outline(plan, None))
        report = _get_plan_report_or_raise(plan, outline, storyboards, writer)
        critical_flags = [flag for flag in plan.flags if flag.severity == FlagSeverity.CRITICAL]
        if critical_flags:
            return _get_waiting_reply("The plan", critical_flags)
        flags = [*plan.flags, *report.flags]
        chunks = create_course_chunks(plan, storyboards)
        shared_starts = get_shared_part_starts(plan, storyboards)
        change_set = await create_planned_change_set(
            outline,
            chunks,
            shared_starts,
            flags,
            _get_element_texts(outline, storyboards),
            current_user_id(),
            session,
        )
    saved = f"Change set {change_set.id} saved: the course settings and {len(plan.modules)} modules."
    range_lines = _get_range_lines(get_chunk_ranges(chunks, shared_starts, storyboards))
    return "\n".join([f"{saved} Call storyboard_create_course with it.", *_get_flag_lines(flags), *range_lines])


def _get_part_text(change_set: StoryboardChangeSet, index: int, ranges: ChunkRanges, head: str) -> str:
    """Get what the agent reads to write one part of a course: the front matter or one module.

    Args:
        change_set: The change set that holds the chunks.
        index: The position of the chunk; 0 is the course settings and front matter.
        ranges: The top-level elements of each chunk and of each shared part.
        head: The line that opens the text.

    Returns:
        The head, the list of modules, the elements of the part, the shared parts when there are any, and the call
        that writes the part.
    """
    module_count = len(get_chunks(change_set)) - 1
    if index == 0:
        title, call = "Front matter:", "storyboard_write_course_settings"
    else:
        title = f"Module {index} of {module_count}:"
        call = f"storyboard_write_module with module_number {index} and module_count {module_count}"
    lines = [head, *get_module_list_lines(ranges), title, *get_element_listing_lines(ranges.chunks[index])]
    if ranges.shared:
        shared_elements = [element for part in ranges.shared for element in part]
        lines.extend(["Shared parts, to cite and never place:", *get_element_listing_lines(shared_elements)])
    return "\n".join([*lines, f"Call {call} next."])


async def _create_building_course(change_set_id: int) -> str:
    """Create the course run of a planned change set, with nothing written to it, and start building it.

    The run is created staff-only and unpublished. The change set becomes building in the same commit that records
    the course.

    Args:
        change_set_id: The id of the planned change set.

    Returns:
        The front matter of the storyboards and the call that writes the course settings.

    Raises:
        ToolFailure: When the change set cannot create a course, has no chunks, is stale or its course cannot be
            created.
    """
    async with session_scope() as session:
        change_set = await _get_proposed_change_set_or_raise(change_set_id, current_user_id(), session)
        if not change_set.chunks:
            raise ToolFailure(
                f"Change set {change_set_id} was saved before courses were planned in modules: plan the course again "
                "with storyboard_plan_course."
            )
        outline = CourseOutline.model_validate(change_set.outline)
        if outline.identity is None:
            raise ToolFailure("The change set has no course identity: plan the course again with one.")
        read = await _get_storyboards_or_raise([revision["document_id"] for revision in change_set.revisions], session)
        await _raise_if_stale(change_set, read, PLAN_STALE_REFUSAL, session)
        writer = await _get_outline_writer_or_raise(outline.writer)
        storyboards = [item.storyboard for item in read]
        title = get_reference_text(outline.settings.title, get_elements_by_id(storyboards))
        created = await _create_course_or_raise(writer, outline.identity, title)
        try:
            await create_building_course(change_set, created, session)
        except ChangeSetNotApplicable as error:
            raise _get_applied_elsewhere_failure(change_set_id, created.course_key) from error
    ranges = get_chunk_ranges(get_chunks(change_set), change_set.shared_parts, storyboards)
    head = f"The course {created.course_key} was created, staff-only and unpublished: {created.url}"
    return _get_part_text(change_set, 0, ranges, head)


async def _get_building_change_set_or_raise(
    change_set_id: int,
    user_id: int,
    session: AsyncSession,
    statuses: Collection[ChangeSetStatus] = (ChangeSetStatus.BUILDING,),
) -> tuple[StoryboardChangeSet, StoryboardCourse]:
    """Get the author's change set whose course was created in chunks, and that course.

    Args:
        change_set_id: The change set's id.
        user_id: The author.
        session: The database session.
        statuses: The statuses the change set may have.

    Returns:
        The change set and the course built from it.

    Raises:
        ToolFailure: When the author has no such change set, it has no chunks or no course, or its status is not one
            of the given ones.
    """
    try:
        change_set = await get_change_set_or_raise(change_set_id, user_id, session)
    except ChangeSetNotFound as error:
        raise ToolFailure(f"Change set {change_set_id} does not exist.") from error
    course = None
    if change_set.storyboard_course_id is not None:
        course = await get_storyboard_course_or_none(change_set.storyboard_course_id, session)
    if change_set.status not in statuses or course is None or not change_set.chunks:
        raise ToolFailure(
            f"Change set {change_set_id} is not being built ({change_set.status.value}), so it has no part to "
            "write. Its course is created with storyboard_create_course."
        )
    return change_set, course


def _get_module_index_or_raise(change_set: StoryboardChangeSet, module_number: int, module_count: int) -> int:
    """Get the position of the module to write, refusing any module that is not the next one.

    Args:
        change_set: The building change set.
        module_number: The module the agent wants to write.
        module_count: The number of modules the agent says the course has.

    Returns:
        The position of the module's chunk, which is its number.

    Raises:
        ToolFailure: When the course has another number of modules, or the module is not the next part to write.
    """
    modules = len(get_chunks(change_set)) - 1
    if module_count != modules:
        raise ToolFailure(f"The course has {modules} modules, not {module_count}.")
    next_index = get_next_chunk_index_or_none(change_set)
    if next_index is None:
        raise ToolFailure(f"Module {module_number} is not next: every part of the course is written.")
    if next_index == 0:
        raise ToolFailure(f"Module {module_number} is not next: write the course settings first.")
    if module_number != next_index:
        raise ToolFailure(f"Module {module_number} is not next: write module {next_index} of {modules}.")
    return next_index


def _get_part_name(index: int) -> str:
    """Get what the author calls a chunk: the course settings or a module.

    Args:
        index: The position of the chunk; 0 is the course settings.

    Returns:
        The name, which starts a sentence.
    """
    return "The course settings" if index == 0 else f"Module {index}"


def _get_validation_messages(error: ValidationError) -> list[str]:
    """Get the messages of a validation error, each a sentence the agent can act on.

    Args:
        error: What the validation raised.

    Returns:
        One message for each problem, without the input that caused it.
    """
    details = error.errors(include_url=False, include_context=False, include_input=False)
    return [detail["msg"].removeprefix("Value error, ") for detail in details]


def _get_composition_or_raise(
    compose: Callable[[CourseOutline, Sequence[Storyboard]], ChunkComposition],
    outline: CourseOutline,
    storyboards: Sequence[Storyboard],
) -> ChunkComposition:
    """Compose a chunk with the outline of the course so far, refusing a chunk that makes the outline invalid.

    Args:
        compose: Creates the composition from the outline so far and the storyboards.
        outline: The outline of the course so far.
        storyboards: The storyboards as they were just read.

    Returns:
        The composition.

    Raises:
        ToolFailure: When the composed outline is invalid; one line names each problem.
    """
    try:
        return compose(outline, storyboards)
    except ValidationError as error:
        logger.warning("A chunk made the course outline invalid: %s", error.error_count())
        raise ToolFailure("\n".join(_get_validation_messages(error))) from error


def _create_settings_composition(
    settings: CourseSettingsOutline, outline: CourseOutline, storyboards: Sequence[Storyboard]
) -> ChunkComposition:
    """Create the composition of the course settings with the outline of the course so far.

    Args:
        settings: The outline of the course settings chunk.
        outline: The outline of the course so far.
        storyboards: The storyboards as they were just read.

    Returns:
        The composition, with the errors of a title that is not the one the course was created with.

    Raises:
        ValidationError: The composed outline is invalid.
    """
    return ChunkComposition(
        create_settings_check_outline(outline, settings),
        create_outline_with_settings(outline, settings),
        tuple(settings.flags),
        tuple(get_settings_errors(outline, settings, storyboards)),
    )


def _create_module_composition(
    module: ModuleOutline, outline: CourseOutline, _storyboards: Sequence[Storyboard]
) -> ChunkComposition:
    """Create the composition of a module with the outline of the course so far.

    Args:
        module: The outline of the module chunk.
        outline: The outline of the course so far.
        _storyboards: The storyboards as they were just read, which a module's composition does not need.

    Returns:
        The composition.

    Raises:
        ValidationError: The composed outline is invalid, such as a node key used twice.
    """
    return ChunkComposition(
        create_module_check_outline(outline, module),
        create_outline_with_module(outline, module),
        tuple(module.flags),
        (),
    )


def _create_chunk_scope(ranges: ChunkRanges, index: int) -> ChunkScope:
    """Create the scope of a chunk: its own top-level elements, and the elements of every shared part.

    Args:
        ranges: The top-level elements of each chunk and of each shared part.
        index: The position of the chunk.

    Returns:
        The scope.
    """
    shared = tuple(element for part in ranges.shared for element in part)
    return ChunkScope(ranges.chunks[index], shared)


def _create_course_scope(ranges: ChunkRanges, storyboards: Sequence[Storyboard]) -> ChunkScope:
    """Create the scope of the whole course: every top-level element is its own, and the shared parts stay shared.

    Args:
        ranges: The top-level elements of each chunk and of each shared part.
        storyboards: The storyboards, in attachment order.

    Returns:
        The scope.
    """
    shared = tuple(element for part in ranges.shared for element in part)
    return ChunkScope(tuple(element for storyboard in storyboards for element in storyboard.elements), shared)


def _get_chunk_report_or_raise(
    composition: ChunkComposition,
    ranges: ChunkRanges,
    index: int,
    is_last: bool,
    storyboards: Sequence[Storyboard],
    writer: CourseWriter,
) -> FidelityReport:
    """Get the fidelity report of a chunk, refusing a chunk with any error.

    - The last module is also checked as part of the whole course: every storyboard element must be accounted for,
      and every assignment type of the grading policy must be used.

    Args:
        composition: The chunk composed with the course so far.
        ranges: The top-level elements of each chunk and of each shared part.
        index: The position of the chunk.
        is_last: Whether the chunk is the last module.
        storyboards: The storyboards as they were just read.
        writer: The course writer the course is built with.

    Returns:
        The report of the chunk, with the flags of the whole-course check added for the last module, and no error.

    Raises:
        ToolFailure: When the composition or a check has an error; one line names each.
    """
    report = get_fidelity_report(composition.check_outline, storyboards, writer, _create_chunk_scope(ranges, index))
    errors = [*composition.errors, *report.errors]
    flags = list(report.flags)
    if is_last:
        course = get_fidelity_report(
            composition.outline, storyboards, writer, _create_course_scope(ranges, storyboards)
        )
        errors += [*course.errors, *get_unused_assignment_type_errors(composition.outline)]
        flags += course.flags
    if errors:
        raise ToolFailure("\n".join(dict.fromkeys(errors)))
    return FidelityReport((), tuple(flags))


def _get_new_flags(change_set: StoryboardChangeSet, flags: Sequence[StoryboardFlag]) -> list[StoryboardFlag]:
    """Get the flags the change set does not hold yet, each once.

    Args:
        change_set: The change set.
        flags: The flags a chunk raised, its own and the check's.

    Returns:
        The flags that equal none the change set holds, with the first of any that repeat.
    """
    known = [StoryboardFlag.model_validate(flag) for flag in change_set.flags]
    new: list[StoryboardFlag] = []
    for flag in flags:
        if flag not in known:
            known.append(flag)
            new.append(flag)
    return new


def _get_chunk_changes(
    index: int,
    is_last: bool,
    outline: CourseOutline,
    storyboards: Sequence[Storyboard],
    flags: Sequence[StoryboardFlag],
) -> list[CourseChange]:
    """Get the changes that add a chunk: the course details, or the module's section.

    Args:
        index: The position of the chunk; 0 is the course settings.
        is_last: Whether the chunk is the last module, which also writes the grading policy.
        outline: The outline of the course with the chunk added.
        storyboards: The storyboards as they were just read.
        flags: Every flag raised for the chunk, its own and the check's.

    Returns:
        The course details change when the settings set any detail; or the module's section, subsections, units and
        components, then the grading policy when the module is the last. The policy leaves out an assignment type that
        no subsection is graded as.
    """
    if index == 0:
        details = get_course_details_change_or_none(outline, storyboards)
        return [] if details is None else [details]
    changes = get_section_changes(outline, len(outline.sections) - 1, storyboards, flags)
    grading = None
    if is_last:
        used = outline.model_copy(update={"grading": get_used_grading_or_none(outline)})
        grading = get_grading_change_or_none(used, storyboards)
    return changes if grading is None else [*changes, grading]


def _get_build_stale_refusal(course: StoryboardCourse) -> str:
    """Get the refusal that says the storyboards changed while the course was built, naming the course.

    Args:
        course: The course being built.

    Returns:
        The refusal.
    """
    return BUILD_STALE_REFUSAL.format(course_key=course.course_key, url=course.url)


def _get_not_writable_failure(part: str, course: StoryboardCourse) -> ToolFailure:
    """Get the failure that says a part was being written when an earlier call stopped, naming the course.

    Args:
        part: The part, such as "Module 3".
        course: The course being built.

    Returns:
        The failure.
    """
    return ToolFailure(
        f"{part} was being written when an earlier call stopped, so parts of it may already be in Studio. It is not "
        "written again: tell the author to check it in Studio. The rest of the course cannot be built in this run. "
        f"End with problem, course_key and studio_url. The course is {course.course_key}: {course.url}"
    )


def _raise_if_a_chunk_is_writing(change_set: StoryboardChangeSet, course: StoryboardCourse) -> None:
    """Refuse when an earlier call stopped while it wrote a chunk, before any work is done.

    Args:
        change_set: The building change set.
        course: The course being built.

    Raises:
        ToolFailure: When a chunk is being written; it may hold blocks in Studio, so no later part is built.
    """
    for index, chunk in enumerate(get_chunks(change_set)):
        if chunk.status == ChunkStatus.WRITING:
            raise _get_not_writable_failure(_get_part_name(index), course)


async def _apply_chunk_changes(
    change_set: StoryboardChangeSet,
    course: StoryboardCourse,
    index: int,
    changes: Sequence[CourseChange],
    read: Sequence[ReadStoryboard],
    writer: CourseWriter,
    session: AsyncSession,
) -> list[AppliedChange]:
    """Write the changes of a chunk to the course, marking the chunk as being written first.

    - A chunk whose changes all failed and left no block goes back to pending, so it can be written again.

    Args:
        change_set: The building change set.
        course: The course being built.
        index: The position of the chunk.
        changes: The changes to write; none when the chunk sets nothing.
        read: The storyboards as they were just read.
        writer: The course writer the course is built with.
        session: The database session.

    Returns:
        How each change stands.

    Raises:
        ToolFailure: When the chunk was being written already, or the writer left no block of any change.
    """
    part = _get_part_name(index)
    try:
        await set_chunk_writing_or_raise(change_set, index, session)
    except ChunkNotWritable as error:
        logger.warning("Chunk %s of change set %s is not writable: %s", index, change_set.id, error)
        raise _get_not_writable_failure(part, course) from error
    if not changes:
        return []
    files = await _get_course_files(changes, read)
    applied = await writer.apply_changes(course.course_key, list(changes), files)
    if all(change.status == AppliedChangeStatus.FAILED and change.locator is None for change in applied):
        await set_chunk_pending(change_set, index, session)
        reasons = join_with_reasons(_get_not_created(applied), REPLY_REASONS_LIMIT)
        raise ToolFailure(f"Nothing of {part} was written: {reasons}. Try again later.")
    return applied


def _get_written_reply(
    change_set: StoryboardChangeSet,
    course: StoryboardCourse,
    index: int,
    applied: Sequence[AppliedChange],
    ranges: ChunkRanges,
) -> str:
    """Get the reply that says a part is in the course and what to write next, or the course result after the last.

    Args:
        change_set: The building change set, with the part written.
        course: The course being built.
        index: The position of the part.
        applied: How each change of the part stands.
        ranges: The top-level elements of each chunk and of each shared part.

    Returns:
        The number of parts built, the parts that failed with their reasons, and the next part; or, when every part
        is written, the course result.
    """
    next_index = get_next_chunk_index_or_none(change_set)
    if next_index is None:
        return _get_built_reply(change_set, course)
    built = sum(1 for change in applied if change.status != AppliedChangeStatus.FAILED)
    lines = [f"{_get_part_name(index)} is in the course: {built} parts built."]
    failed = _get_not_created(applied)
    if failed:
        lines.append(f"Not built: {join_with_reasons(failed, REPLY_REASONS_LIMIT)}")
    return _get_part_text(change_set, next_index, ranges, "\n".join(lines))


async def _write_chunk(
    change_set: StoryboardChangeSet,
    course: StoryboardCourse,
    index: int,
    compose: Callable[[CourseOutline, Sequence[Storyboard]], ChunkComposition],
    session: AsyncSession,
) -> str:
    """Check a chunk against its part of the storyboards, and write it to the course when it passes.

    - A chunk that holds a critical flag is kept waiting for the author's answers, and nothing is written.
    - A flag the change set holds already is not saved again.
    - A change whose node the course has already is not written again.

    Args:
        change_set: The building change set.
        course: The course being built.
        index: The position of the chunk; 0 is the course settings.
        compose: Creates the composition of the chunk from the outline so far and the storyboards.
        session: The database session.

    Returns:
        The reply for the agent: the questions of a waiting chunk, or the part written and the next part.

    Raises:
        ToolFailure: When the storyboards changed, the chunk has an error, or it cannot be written.
    """
    read = await _get_storyboards_or_raise([revision["document_id"] for revision in change_set.revisions], session)
    await _raise_if_stale(change_set, read, _get_build_stale_refusal(course), session)
    storyboards = [item.storyboard for item in read]
    outline = CourseOutline.model_validate(change_set.outline)
    writer = await _get_outline_writer_or_raise(outline.writer)
    composition = _get_composition_or_raise(compose, outline, storyboards)
    ranges = get_chunk_ranges(get_chunks(change_set), change_set.shared_parts, storyboards)
    is_last = index == len(ranges.chunks) - 1
    report = _get_chunk_report_or_raise(composition, ranges, index, is_last, storyboards, writer)
    critical = [flag for flag in composition.flags if flag.severity == FlagSeverity.CRITICAL]
    if critical:
        await _keep_chunk_waiting(change_set, course, index, critical, session)
        return _get_waiting_reply(_get_part_name(index), critical)
    flags = [*composition.flags, *report.flags]
    changes = _get_chunk_changes(index, is_last, composition.outline, storyboards, flags)
    changes = [change for change in changes if change.node_key not in course.node_map]
    applied = await _apply_chunk_changes(change_set, course, index, changes, read, writer, session)
    written = WrittenChunk(
        index,
        composition.outline,
        tuple(changes),
        tuple(applied),
        tuple(_get_new_flags(change_set, flags)),
        _get_element_texts(composition.check_outline, storyboards),
    )
    await set_chunk_written(change_set, course, written, session)
    return _get_written_reply(change_set, course, index, applied, ranges)


async def _keep_chunk_waiting(
    change_set: StoryboardChangeSet,
    course: StoryboardCourse,
    index: int,
    critical: Sequence[StoryboardFlag],
    session: AsyncSession,
) -> None:
    """Keep the critical flags a chunk waits on, refusing a chunk that was being written.

    Args:
        change_set: The building change set.
        course: The course being built.
        index: The position of the chunk.
        critical: The critical flags of the chunk.
        session: The database session.

    Raises:
        ToolFailure: When the chunk was being written already.
    """
    try:
        await set_chunk_waiting(change_set, index, critical, session)
    except ChunkNotWritable as error:
        logger.warning("Chunk %s of change set %s cannot wait: %s", index, change_set.id, error)
        raise _get_not_writable_failure(_get_part_name(index), course) from error


async def storyboard_write_course_settings(change_set_id: int, outline: CourseSettingsOutline) -> str:
    """Write the course settings of a course being built: the course details, and the grading policy for later.

    Give it the id of the change set whose course storyboard_create_course made. The outline holds the course's own
    details, its grading policy and the instructions and flags of the front matter, and cites only the front
    matter's elements. It is checked against them, and the details are written to the course. The grading policy is
    written with the last module. When the check finds errors it returns them all, one per line: fix each one and
    write again. A critical flag keeps the course settings waiting: end your step with the question of each
    critical flag in critical_questions.
    """
    async with session_scope() as session:
        change_set, course = await _get_building_change_set_or_raise(change_set_id, current_user_id(), session)
        _raise_if_a_chunk_is_writing(change_set, course)
        if get_next_chunk_index_or_none(change_set) != 0:
            raise ToolFailure("The course settings are already written.")
        return await _write_chunk(change_set, course, 0, partial(_create_settings_composition, outline), session)


async def storyboard_write_module(
    change_set_id: int, module_number: int, module_count: int, outline: ModuleOutline
) -> str:
    """Write one module of a course being built: the next module, as a section with everything in it.

    Give it the id of the change set, the module's number and the number of modules the course has. The outline holds
    the module's section and the instructions and flags of the module, and cites only the module's own elements and
    the shared parts. The module is checked against its own elements and written to the course when it passes. The
    last module also writes the grading policy and is checked against every storyboard element. When the check
    finds errors it returns them all, one per line: fix each one and write again. A critical flag keeps the module
    waiting: end your step with the question of each critical flag in critical_questions.
    """
    async with session_scope() as session:
        change_set, course = await _get_building_change_set_or_raise(change_set_id, current_user_id(), session)
        _raise_if_a_chunk_is_writing(change_set, course)
        index = _get_module_index_or_raise(change_set, module_number, module_count)
        return await _write_chunk(change_set, course, index, partial(_create_module_composition, outline), session)


async def storyboard_read_module(change_set_id: int) -> str:
    """Read the next part of a course being built: the first part that is not written, or the course result.

    Give it the id of the change set. The storyboards are read again, and the reply lists the modules, the elements
    of the next part and the shared parts, and names the call that writes the part. When every part is written, the
    reply holds the course result to end with. It refuses when a storyboard changed since the plan was saved.
    """
    async with session_scope() as session:
        change_set, course = await _get_building_change_set_or_raise(
            change_set_id, current_user_id(), session, _BUILT_STATUSES
        )
        _raise_if_a_chunk_is_writing(change_set, course)
        index = get_next_chunk_index_or_none(change_set)
        if index is None:
            return _get_built_reply(change_set, course)
        ids = [revision["document_id"] for revision in change_set.revisions]
        read = await _get_storyboards_or_raise(ids, session)
        await _raise_if_stale(change_set, read, _get_build_stale_refusal(course), session)
        ranges = get_chunk_ranges(get_chunks(change_set), change_set.shared_parts, [item.storyboard for item in read])
        return _get_part_text(
            change_set, index, ranges, f"The course {course.course_key} is being built: {index} parts written."
        )


STORYBOARD_TOOLS = (
    Tool(
        storyboard_read_documents,
        status=gettext_noop("Reading your storyboards…"),
        status_after=gettext_noop(
            "Planning the course from your storyboards… A long storyboard can take several minutes."
        ),
    ),
    Tool(
        storyboard_check_outline,
        status=gettext_noop("Checking the plan against your storyboards…"),
        status_after=gettext_noop("Preparing the preview…"),
        status_after_failure=gettext_noop("Fixing the plan…"),
    ),
    Tool(storyboard_create_course, approval_required=True),
)
