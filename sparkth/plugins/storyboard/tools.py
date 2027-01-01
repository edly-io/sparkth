"""The tools of the storyboard agent: reading attached storyboards, checking an outline and creating the course."""

from collections import Counter
from collections.abc import Sequence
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
    set_change_set_status,
)
from sparkth.plugins.storyboard.changes import get_create_changes
from sparkth.plugins.storyboard.chunks import (
    create_course_chunks,
    create_plan_outline,
    get_chunk_ranges,
    get_plan_errors,
    get_shared_part_starts,
)
from sparkth.plugins.storyboard.constants import MISSING_COURSE_IDENTITY_REPLY
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeSetKind,
    ChangeSetStatus,
    CourseNodeKind,
    FlagSeverity,
)
from sparkth.plugins.storyboard.exceptions import (
    ChangeSetNotApplicable,
    ChangeSetNotFound,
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
from sparkth.plugins.storyboard.listing import get_document_listing, get_element_listing_lines, get_module_list_lines
from sparkth.plugins.storyboard.models import StoryboardChangeSet
from sparkth.plugins.storyboard.reading import get_attached_storyboard_ids, get_attached_storyboards
from sparkth.plugins.storyboard.references import get_elements_by_id, get_reference_text
from sparkth.plugins.storyboard.schemas import CoursePlan
from sparkth.plugins.storyboard.types import ChunkRanges, ChunkScope, ReadStoryboard

logger = get_logger(__name__)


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


async def _raise_for_unused_storyboards(used_ids: Sequence[int], session: AsyncSession) -> None:
    """Refuse an outline that leaves out a storyboard the author attached.

    Args:
        used_ids: The ids of the storyboards the outline names.
        session: The database session.

    Raises:
        ToolFailure: When an attached storyboard is not among the used ones; one line names each.
    """
    unused = [document_id for document_id in await get_attached_storyboard_ids(session) if document_id not in used_ids]
    if unused:
        raise ToolFailure(
            "\n".join(
                f"Document {document_id} is attached as a storyboard but the outline does not use it: read it and "
                "place, instruct or flag its elements."
                for document_id in unused
            )
        )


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
        await _raise_for_unused_storyboards(document_ids, session)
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
    change_set: StoryboardChangeSet, read: Sequence[ReadStoryboard], session: AsyncSession
) -> None:
    """Mark a change set stale and refuse when a storyboard changed since the change set was checked.

    Args:
        change_set: The change set.
        read: The storyboards as they were just read.
        session: The database session.

    Raises:
        ToolFailure: When any storyboard has another revision than the one the change set was checked against.
    """
    if _is_stale(change_set, read):
        await set_change_set_status(change_set, ChangeSetStatus.STALE, session)
        raise ToolFailure("The storyboards changed since the check: read them again and check a new outline.")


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


def _create_result(
    created: CreatedCourse,
    changes: Sequence[CourseChange],
    applied: Sequence[AppliedChange],
    flags: Sequence[StoryboardFlag],
) -> StoryboardResult:
    """Create what the agent reports about a course that was built.

    Args:
        created: The course the writer created.
        changes: The changes that were applied.
        applied: How each change stands.
        flags: The flags of the change set.

    Returns:
        The result, counting every part that exists in the LMS, whatever its status.
    """
    kinds = {change.node_key: change.kind for change in changes}
    counts = Counter(kinds[change.node_key] for change in applied if change.status != AppliedChangeStatus.FAILED)
    return StoryboardResult(
        course_key=created.course_key,
        studio_url=created.url,
        sections=counts[CourseNodeKind.SECTION],
        subsections=counts[CourseNodeKind.SUBSECTION],
        units=counts[CourseNodeKind.UNIT],
        components=counts[CourseNodeKind.TEXT] + counts[CourseNodeKind.VIDEO] + counts[CourseNodeKind.PROBLEM],
        not_created=_get_not_created(applied),
        differs=_get_keys_with_status(applied, AppliedChangeStatus.DIFFERS),
        not_verified=_get_keys_with_status(applied, AppliedChangeStatus.NOT_VERIFIED),
        open_flags=list(flags),
    )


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
        await _raise_if_stale(change_set, read, session)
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


def _create_plan_outline_or_raise(plan: CoursePlan) -> CourseOutline:
    """Create the outline of a plan in the time zone of the turn's author, refusing a plan that names a node.

    Args:
        plan: The course plan.

    Returns:
        The outline, with no section yet.

    Raises:
        ToolFailure: When a flag of the plan names a node, which a plan does not have.
    """
    try:
        outline = create_plan_outline(plan, None)
    except ValidationError as error:
        logger.warning("A course plan was refused as an outline: %s", error.error_count())
        raise ToolFailure(
            "A plan has no nodes yet, so none of its flags may name a node: leave node_key and kept_node_key out and "
            "cite the elements the flag is about in references."
        ) from error
    return _create_outline_in_author_time_zone(outline)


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


def _get_range_lines(ranges: ChunkRanges, shared_starts: Sequence[str]) -> list[str]:
    """Get the lines that say where the front matter, each module and each shared part runs.

    Args:
        ranges: The top-level elements of each chunk and of the shared parts.
        shared_starts: The ids of the top-level elements that the shared parts start at, in reading order.

    Returns:
        One line for the front matter, one for each module and one for each shared part.
    """
    front_matter, *modules = ranges.chunks
    shared_parts: list[list[StoryboardElement]] = []
    for element in ranges.shared:
        if element.id in shared_starts:
            shared_parts.append([])
        shared_parts[-1].append(element)
    return [
        f"Front matter: {_get_span(front_matter)}",
        *(f"Module {number}: {_get_span(module)}" for number, module in enumerate(modules, start=1)),
        *(f"Shared part {number}: {_get_span(part)}" for number, part in enumerate(shared_parts, start=1)),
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
        await _raise_for_unused_storyboards(document_ids, session)
        storyboards = [item.storyboard for item in await _get_storyboards_or_raise(document_ids, session)]
        outline = _create_plan_outline_or_raise(plan)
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
    range_lines = _get_range_lines(get_chunk_ranges(chunks, shared_starts, storyboards), shared_starts)
    return "\n".join([f"{saved} Call storyboard_create_course with it.", *_get_flag_lines(flags), *range_lines])


def _get_part_text(change_set: StoryboardChangeSet, index: int, ranges: ChunkRanges, head: str) -> str:
    """Get what the agent reads to write one part of a course: the front matter or one module.

    Args:
        change_set: The change set that holds the chunks.
        index: The position of the chunk; 0 is the course settings and front matter.
        ranges: The top-level elements of each chunk and of the shared parts.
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
        lines.extend(["Shared parts, to cite and never place:", *get_element_listing_lines(ranges.shared)])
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
        await _raise_if_stale(change_set, read, session)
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
