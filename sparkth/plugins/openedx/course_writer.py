"""The Open edX course writer: creates a private course run and writes storyboard changes into it as drafts."""

# This file was generated with LLM assistance.

import json
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from typing import Any

import aiohttp

from sparkth.lib.auth import current_user_id
from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.log import get_logger
from sparkth.lib.plugins import PluginConfigInvalidError, PluginNotConfiguredError, load_plugin_config
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.enums import Component
from sparkth.plugins.openedx.exceptions import CourseFileNotUploaded, GradingPolicyNotBuilt, ProblemNotBuilt
from sparkth.plugins.openedx.studio.assets import get_portable_data, upload_course_file
from sparkth.plugins.openedx.studio.blocks import (
    BlockDraft,
    create_basic_component,
    get_block_draft,
    get_fingerprint,
    update_xblock_content,
)
from sparkth.plugins.openedx.studio.courses import (
    _course_block_locator,
    _hide_course_from_learners,
    create_course_run,
    update_course_details,
)
from sparkth.plugins.openedx.studio.dates import get_date_text
from sparkth.plugins.openedx.studio.grading import update_grading_policy
from sparkth.plugins.openedx.studio.open_response import get_open_response_metadata, get_open_response_nullout
from sparkth.plugins.openedx.studio.problems import (
    OLX_PROBLEM_KINDS,
    get_drag_and_drop_fields,
    get_problem_metadata,
    get_problem_olx,
    get_ungradable_reason_or_none,
)
from sparkth.plugins.storyboard.constants import COURSE_FILE_PLACEHOLDER_PREFIX
from sparkth.plugins.storyboard.lib import AppliedChangeStatus, ChangeAction, CourseNodeKind, CoursePacing, ProblemKind
from sparkth.plugins.storyboard.lib.exceptions import CourseNotCreated
from sparkth.plugins.storyboard.lib.hooks import CourseWriter
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseIdentity,
    ResolvedAssignmentType,
    ResolvedCourseDetails,
    ResolvedProblem,
)
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse

logger = get_logger(__name__)

# Studio's own default; the storyboard's pacing is written by the course-details change.
_COURSE_PACING = "instructor_paced"

# The Studio category each kind of outline container becomes.
_CONTAINER_CATEGORIES = {
    CourseNodeKind.SECTION: "chapter",
    CourseNodeKind.SUBSECTION: "sequential",
    CourseNodeKind.UNIT: "vertical",
}

# What keeps a new course out of the catalog and its About page, and closes enrollment to everyone but staff.
_CLOSED_COURSE_SETTINGS = {"catalog_visibility": "none", "invitation_only": True}

# The kinds of change that change the course itself, not a block, and so may update what exists.
_COURSE_SETTING_KINDS = frozenset({CourseNodeKind.COURSE_DETAILS, CourseNodeKind.GRADING_POLICY})

# What a request to Studio can fail with: a refusal, a bad reply, a lost connection, or a value Studio cannot use.
_STUDIO_ERRORS = (LMSRequestError, AuthenticationError, ValueError, aiohttp.ClientError, TimeoutError)

# Every failure a single change can end in, each reported on that change alone.
_WRITE_ERRORS = (*_STUDIO_ERRORS, ProblemNotBuilt, GradingPolicyNotBuilt, CourseFileNotUploaded)

# The kinds a node may be placed in; None is the course itself. Studio accepts any parent and hides a misplaced block.
_ALLOWED_PARENT_KINDS: dict[CourseNodeKind, CourseNodeKind | None] = {
    CourseNodeKind.SECTION: None,
    CourseNodeKind.SUBSECTION: CourseNodeKind.SECTION,
    CourseNodeKind.UNIT: CourseNodeKind.SUBSECTION,
    CourseNodeKind.TEXT: CourseNodeKind.UNIT,
    CourseNodeKind.VIDEO: CourseNodeKind.UNIT,
    CourseNodeKind.PROBLEM: CourseNodeKind.UNIT,
}

_PLACEHOLDER = re.compile(re.escape(COURSE_FILE_PLACEHOLDER_PREFIX) + r"[^\s\"'<>&]+")

_PARENT_NOT_CREATED = "Its parent was not created"
_PARENT_FAILED = "Its parent failed"
_IMAGE_NOT_FETCHED = "An image could not be fetched"

# The blocks whose content Studio cannot return, so a write to them cannot be read back.
_UNREADABLE_CATEGORIES = frozenset({Component.DRAG_AND_DROP.value, Component.OPEN_RESPONSE.value})


@dataclass(frozen=True)
class _Written:
    """What one change wrote to the course.

    Attributes:
        locator: The block the change created, or None when it changed only the course's settings.
        category: The Studio category of the block, or None when there is no block.
        data: The content that was sent, or None when none was.
        metadata: The settings that were sent, including the display name.
        differences: The course settings Studio stored differently from what was sent, for a change with no block.
        nullout: The fields the change set to None, which the metadata does not hold.
    """

    locator: str | None
    category: str | None
    data: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    differences: list[str] = field(default_factory=list)
    nullout: list[str] = field(default_factory=list)


@dataclass
class _Run:
    """The state of one call that applies changes to a course.

    Attributes:
        client: The client that sends the requests to Studio.
        course_key: The course the changes are applied to, such as ``course-v1:Org+N+R``.
        graded_counts: How many subsections the call grades as each assignment type.
        files: The files of the call by the id of the element they come from.
        static_paths: The static path of each uploaded file by the id of its element.
        upload_errors: The reason each refused file was not uploaded, by the id of its element.
        locators: The locator of each block created so far, by the key of its node.
        kinds: The kind of each block created so far, by the key of its node.
        categories: The Studio category of each block created so far, by the key of its node.
        failed: The keys of the nodes whose change failed.
    """

    client: OpenEdxClient
    course_key: str
    graded_counts: Counter[str]
    files: dict[str, CourseFile] = field(default_factory=dict)
    static_paths: dict[str, str] = field(default_factory=dict)
    upload_errors: dict[str, str] = field(default_factory=dict)
    locators: dict[str, str] = field(default_factory=dict)
    kinds: dict[str, CourseNodeKind] = field(default_factory=dict)
    categories: dict[str, str] = field(default_factory=dict)
    failed: set[str] = field(default_factory=set)


async def _open_client() -> OpenEdxClient:
    """Create a client for the calling user from their stored Open edX settings."""
    config = await load_plugin_config(OPENEDX_PLUGIN_NAME, OpenEdxConfig)
    return OpenEdxClient(config, current_user_id())


def _get_studio_message(err: Exception) -> str:
    """Get the message of a failed request as Studio gave it, or the error's own text."""
    if isinstance(err, LMSRequestError | AuthenticationError):
        return err.message
    return str(err)


async def _close_course_to_learners(course_key: str, client: OpenEdxClient) -> bool:
    """Take a course out of the catalog and its About page and close its enrollment, and report whether it is."""
    locator = _course_block_locator(course_key)
    try:
        await update_xblock_content(client, course_key, locator, None, _CLOSED_COURSE_SETTINGS)
    except _STUDIO_ERRORS as err:
        logger.error(
            "Open edX course writer: course %s was not closed to the catalog and enrollment: %s", course_key, err
        )
        return False
    return True


async def create_openedx_course(identity: CourseIdentity, title: str) -> CreatedCourse:
    """Create a new course run in Studio and make it private until the author publishes it.

    The course is staff-locked, which hides its content; it also leaves the catalog and its About page, and its
    enrollment is closed to everyone but staff. The author lifts these in Studio when publishing the course.
    The course starts instructor-paced, which is Studio's default; pacing from the storyboard is written later.

    Args:
        identity: The organization, number and run of the new course.
        title: The course's title.

    Returns:
        The course's key, its outline's address in Studio, and whether it is locked, unlisted and closed to enrollment.

    Raises:
        CourseNotCreated: When Studio refuses the run (for example one that exists), cannot be reached or replies
            without a course id; carries Studio's message.
        PluginNotConfiguredError: When the caller has stored no Open edX settings.
        PluginConfigInvalidError: When the caller's stored Open edX settings are not valid.
    """
    run_data = {
        "org": identity.org,
        "number": identity.number,
        "run": identity.run,
        "title": title,
        "pacing_type": _COURSE_PACING,
    }
    async with await _open_client() as client:
        try:
            created = await create_course_run(client, run_data)
        except _STUDIO_ERRORS as err:
            logger.error("Open edX course writer: the course run %s was not created: %s", identity, err)
            raise CourseNotCreated(_get_studio_message(err)) from err
        course_key = created.get("id")
        if not isinstance(course_key, str) or not course_key:
            logger.error("Open edX course writer: Studio's reply for %s has no course id: %r", identity, created)
            raise CourseNotCreated("Studio's reply for the new course run has no course id")
        locked = await _hide_course_from_learners(created, client)
        hidden = await _close_course_to_learners(course_key, client) and locked
        return CreatedCourse(course_key, f"{client.studio_url}/course/{course_key}", hidden)


def _get_title_or_raise(change: CourseChange) -> str:
    """Get the title of a node that must have one, or raise ``ValueError``."""
    if not change.title:
        raise ValueError(f"The {change.kind.value} {change.node_key} has no title")
    return change.title


def _get_schedule_metadata(change: CourseChange) -> dict[str, Any]:
    """Get the Studio settings a section's or subsection's schedule sets.

    A section is released on its start date only; a subsection can also be due and graded. A schedule part a
    section cannot hold is refused, never left out.
    """
    schedule = change.schedule
    if schedule is None:
        return {}
    metadata: dict[str, Any] = {}
    if schedule.start is not None:
        metadata["start"] = get_date_text(schedule.start)
    if change.kind == CourseNodeKind.SUBSECTION:
        if schedule.due is not None:
            metadata["due"] = get_date_text(schedule.due)
        if schedule.graded_as is not None:
            metadata["format"] = schedule.graded_as.value
            metadata["graded"] = True
    elif schedule.due is not None or schedule.graded_as is not None:
        raise ValueError(f"The section {change.node_key} cannot have a due date or grading; only its start is written")
    return metadata


def _get_discussion_metadata(change: CourseChange) -> dict[str, Any]:
    """Get the Studio setting that opens or closes a unit's in-context discussion.

    A discussion is a setting of a unit only; asking for it on another node is refused, never left out.

    Args:
        change: The change that creates the node.

    Returns:
        The setting, or nothing when the change does not set a discussion.

    Raises:
        ValueError: The change sets a discussion on a node that is not a unit.
    """
    if change.discussion_enabled is None:
        return {}
    if change.kind != CourseNodeKind.UNIT:
        raise ValueError(f"The {change.kind.value} {change.node_key} cannot have a discussion; only a unit can")
    return {"discussion_enabled": change.discussion_enabled}


def _get_parent_locator(change: CourseChange, run: _Run) -> str:
    """Get the block the change's block is created under: the course for a node with no parent."""
    if change.parent_key is None:
        return _course_block_locator(run.course_key)
    return run.locators[change.parent_key]


async def _create_block(change: CourseChange, run: _Run, category: str, display_name: str) -> str:
    """Create an empty block of ``category`` for the change and remember its locator."""
    parent_locator = _get_parent_locator(change, run)
    locator = await create_basic_component(run.client, run.course_key, parent_locator, category, display_name)
    run.locators[change.node_key] = locator
    run.kinds[change.node_key] = change.kind
    run.categories[change.node_key] = category
    return locator


async def _write_component(
    change: CourseChange,
    run: _Run,
    component: Component,
    data: str | None,
    metadata: dict[str, Any],
    nullout: list[str] | None = None,
) -> _Written:
    """Create a component of the change's unit and write its content, settings and fields to clear in one request."""
    locator = await _create_block(change, run, component.value, metadata["display_name"])
    await update_xblock_content(run.client, run.course_key, locator, data, metadata, nullout=nullout)
    return _Written(locator, component.value, data, metadata, nullout=nullout or [])


async def _apply_container(change: CourseChange, run: _Run) -> _Written:
    """Create a section, subsection or unit under its parent, with its schedule or discussion.

    Args:
        change: The change that creates the node.
        run: The course run the node is written to.

    Returns:
        What was written: the node's block, its category and its settings.
    """
    title = _get_title_or_raise(change)
    settings = _get_schedule_metadata(change) | _get_discussion_metadata(change)
    category = _CONTAINER_CATEGORIES[change.kind]
    locator = await _create_block(change, run, category, title)
    if settings:
        await update_xblock_content(run.client, run.course_key, locator, None, settings)
    return _Written(locator, category, None, {"display_name": title} | settings)


def _check_no_placeholder_left(content: str, change: CourseChange) -> None:
    """Raise ``ValueError`` naming the first image placeholder still in ``content``."""
    left = _PLACEHOLDER.search(content)
    if left is not None:
        raise ValueError(
            f"The {change.kind.value} {change.node_key} has an image placeholder with no uploaded file: {left[0]}"
        )


def _get_content_with_static_paths(content: str, change: CourseChange, run: _Run) -> str:
    """Get content with each image placeholder replaced by the static path of its uploaded file.

    Raises ``ValueError`` when a placeholder is left, because the change does not name its file.
    """
    paths = {run.files[element_id].placeholder: run.static_paths[element_id] for element_id in change.files}
    if paths:
        pattern = re.compile("(" + "|".join(re.escape(placeholder) for placeholder in paths) + r")(?![\w.-])")
        content = pattern.sub(lambda match: escape(paths[match[1]]), content)
    _check_no_placeholder_left(content, change)
    return content


async def _apply_text(change: CourseChange, run: _Run) -> _Written:
    """Write a text or video as a raw html component, so an iframe survives."""
    if change.html is None:
        raise ValueError(f"The {change.kind.value} {change.node_key} has no html")
    data = _get_content_with_static_paths(change.html, change, run)
    metadata = {"display_name": change.title or "Text", "editor": "raw"}
    return await _write_component(change, run, Component.HTML, data, metadata)


async def _write_olx_problem(change: CourseChange, run: _Run, problem: ResolvedProblem, title: str) -> _Written:
    """Write a problem that has OLX as a problem component."""
    data = _get_content_with_static_paths(get_problem_olx(problem), change, run)
    metadata = get_problem_metadata(problem) | {"display_name": title}
    return await _write_component(change, run, Component.PROBLEM, data, metadata)


async def _write_problem_as_text(change: CourseChange, run: _Run, problem: ResolvedProblem, title: str) -> _Written:
    """Write a problem capa cannot grade as a raw html component holding its question, hints and explanation."""
    parts = [problem.stem_html, *problem.hints_html]
    if problem.explanation_html is not None:
        parts.append(problem.explanation_html)
    data = _get_content_with_static_paths("".join(parts), change, run)
    return await _write_component(change, run, Component.HTML, data, {"display_name": title, "editor": "raw"})


async def _write_drag_and_drop(change: CourseChange, run: _Run, problem: ResolvedProblem, title: str) -> _Written:
    """Write a drag and drop problem as a drag and drop component, with every field the problem sets."""
    if change.files:
        raise ValueError(f"Images in the drag and drop problem {change.node_key} are not supported yet")
    fields = get_drag_and_drop_fields(problem)
    _check_no_placeholder_left(json.dumps([fields.question_text, fields.data]), change)
    metadata = {
        "display_name": title,
        "question_text": fields.question_text,
        "mode": fields.mode,
        "data": fields.data,
    } | get_problem_metadata(problem)
    return await _write_component(change, run, Component.DRAG_AND_DROP, None, metadata)


async def _write_open_response(change: CourseChange, run: _Run, problem: ResolvedProblem, title: str) -> _Written:
    """Write an open response problem as an open response assessment component, with every field it sets."""
    stem_html = _get_content_with_static_paths(problem.stem_html, change, run)
    metadata = get_open_response_metadata(problem.model_copy(update={"stem_html": stem_html}), title)
    nullout = get_open_response_nullout(metadata) or None
    return await _write_component(change, run, Component.OPEN_RESPONSE, None, metadata, nullout)


async def _apply_problem(change: CourseChange, run: _Run) -> _Written:
    """Write a problem as the component its kind needs."""
    if change.problem is None:
        raise ValueError(f"The problem {change.node_key} has no problem")
    title = change.title or "Problem"
    if change.problem.kind == ProblemKind.OPEN_RESPONSE:
        return await _write_open_response(change, run, change.problem, title)
    reason = get_ungradable_reason_or_none(change.problem)
    if reason is not None:
        logger.info(
            "Open edX course writer: problem %s of %s is written as text: %s", change.node_key, run.course_key, reason
        )
        return await _write_problem_as_text(change, run, change.problem, title)
    if change.problem.kind in OLX_PROBLEM_KINDS:
        return await _write_olx_problem(change, run, change.problem, title)
    return await _write_drag_and_drop(change, run, change.problem, title)


def _get_course_details_fields(details: ResolvedCourseDetails) -> dict[str, Any]:
    """Get the course-details fields Studio takes, holding only the details that are set."""
    dates = {
        "start_date": details.start,
        "end_date": details.end,
        "enrollment_start": details.enrollment_start,
        "enrollment_end": details.enrollment_end,
    }
    fields: dict[str, Any] = {name: get_date_text(date) for name, date in dates.items() if date is not None}
    if details.short_description is not None:
        fields["short_description"] = details.short_description
    if details.overview_html is not None:
        fields["overview"] = details.overview_html
    if details.effort is not None:
        fields["effort"] = details.effort.value
    if details.language is not None:
        fields["language"] = details.language.value.lower()
    if details.pacing is not None:
        fields["self_paced"] = details.pacing == CoursePacing.SELF_PACED
    return fields


def _get_instant_or_none(value: object) -> datetime | None:
    """Get the moment a text with a time zone names, or None for any other value."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _is_same_value(sent: object, stored: object) -> bool:
    """Report whether Studio stored what was sent; dates are the same when they name the same moment."""
    sent_instant, stored_instant = _get_instant_or_none(sent), _get_instant_or_none(stored)
    if sent_instant is not None and stored_instant is not None:
        return sent_instant == stored_instant
    return sent == stored


def _get_stored_differences(sent: dict[str, Any], stored: dict[str, Any]) -> list[str]:
    """Get the names of the fields whose stored value is not the one that was sent."""
    return [name for name, value in sent.items() if not _is_same_value(value, stored.get(name))]


async def _apply_course_details(change: CourseChange, run: _Run) -> _Written:
    """Write the course's details, sending nothing when none is set, and compare them with what Studio stored."""
    if change.course_details is None:
        raise ValueError(f"The change {change.node_key} has no course details")
    fields = _get_course_details_fields(change.course_details)
    if not fields:
        return _Written(None, None)
    stored = await update_course_details(run.client, run.course_key, fields)
    return _Written(None, None, differences=_get_stored_differences(fields, stored))


def _is_same_grader(sent: dict[str, Any], stored: list[Any]) -> bool:
    """Report whether the stored graders hold a grader with the type, counts and weight that were sent."""
    return any(
        isinstance(grader, dict)
        and grader.get("type") == sent["type"]
        and grader.get("min_count") == sent["min_count"]
        and grader.get("drop_count") == sent["drop_count"]
        and math.isclose(grader.get("weight", math.nan), sent["weight"], abs_tol=1e-6)
        for grader in stored
    )


def _get_grading_differences(
    graders: list[dict[str, Any]], cutoffs: dict[str, float], reply: dict[str, Any]
) -> list[str]:
    """Get which of the graders and the cutoffs Studio's reply holds differently from what was sent."""
    stored = reply.get("course_details", reply)
    stored_graders = stored.get("graders")
    stored_cutoffs = stored.get("grade_cutoffs")
    differences: list[str] = []
    if not isinstance(stored_graders, list) or len(stored_graders) != len(graders):
        differences.append("graders")
    elif not all(_is_same_grader(grader, stored_graders) for grader in graders):
        differences.append("graders")
    if not isinstance(stored_cutoffs, dict) or stored_cutoffs.keys() != cutoffs.keys():
        differences.append("grade_cutoffs")
    elif not all(math.isclose(stored_cutoffs[label], value, abs_tol=1e-6) for label, value in cutoffs.items()):
        differences.append("grade_cutoffs")
    return differences


def _get_whole_if_integral(number: float) -> float | int:
    """Get a number as a whole number when it has no fraction, as Studio takes percentages."""
    return int(number) if number == int(number) else number


def _get_min_count(assignment: ResolvedAssignmentType, run: _Run) -> int:
    """Get how many subsections an assignment type must be taken for.

    The count the assignment type carries is taken when it is set; otherwise, the subsections the call grades as it.
    """
    if assignment.graded_count is not None:
        return assignment.graded_count
    return run.graded_counts[assignment.name]


async def _apply_grading_policy(change: CourseChange, run: _Run) -> _Written:
    """Write the grading policy; each type must be taken as many times as the course grades subsections as it."""
    if change.grading is None:
        raise ValueError(f"The change {change.node_key} has no grading policy")
    graders = [
        {
            "type": assignment.name,
            "min_count": _get_min_count(assignment, run),
            "drop_count": assignment.drop_count,
            "weight": _get_whole_if_integral(assignment.weight),
        }
        for assignment in change.grading.assignment_types
    ]
    cutoffs = {cutoff.label: cutoff.minimum / 100 for cutoff in change.grading.cutoffs}
    reply = await update_grading_policy(run.client, run.course_key, graders, cutoffs)
    return _Written(None, None, differences=_get_grading_differences(graders, cutoffs, reply))


_APPLIERS: dict[CourseNodeKind, Callable[[CourseChange, _Run], Awaitable[_Written]]] = {
    CourseNodeKind.SECTION: _apply_container,
    CourseNodeKind.SUBSECTION: _apply_container,
    CourseNodeKind.UNIT: _apply_container,
    CourseNodeKind.TEXT: _apply_text,
    CourseNodeKind.VIDEO: _apply_text,
    CourseNodeKind.PROBLEM: _apply_problem,
    CourseNodeKind.COURSE_DETAILS: _apply_course_details,
    CourseNodeKind.GRADING_POLICY: _apply_grading_policy,
}


def _get_collapsed_text(text: str) -> str:
    """Collapse each run of whitespace in ``text`` to one space."""
    return " ".join(text.split())


# A `style` attribute with its quotes, in html Studio stores.
_STYLE_ATTRIBUTE = re.compile(r"""style\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def _get_canonical_style(match: re.Match[str]) -> str:
    """Get a `style` attribute with one form for its declarations: lowercase names, `name: value`, joined by `; `."""
    declarations = (declaration.partition(":") for declaration in (match.group(1) or match.group(2)).split(";"))
    canonical = "; ".join(f"{name.strip().lower()}: {value.strip()}" for name, _, value in declarations if name.strip())
    return f'style="{canonical}"'


def _get_canonical_html(html: str) -> str:
    """Get html with whitespace collapsed and each `style` attribute in one form, whichever way Studio writes it."""
    return _get_collapsed_text(_STYLE_ATTRIBUTE.sub(_get_canonical_style, html))


def _is_same_html(sent: str, stored: str, course_key: str) -> bool:
    """Report whether Studio holds the html that was sent, apart from whitespace, style formatting and file urls."""
    return _get_canonical_html(sent) == _get_canonical_html(get_portable_data(stored, course_key))


def _is_same_problem(sent: str, stored: str, course_key: str) -> bool:
    """Report whether Studio holds the problem that was sent, apart from whitespace between elements."""
    try:
        portable = get_portable_data(stored, course_key)
        return ET.canonicalize(sent, strip_text=True) == ET.canonicalize(portable, strip_text=True)
    except ET.ParseError:
        return False


# For the categories whose content is read back: the words naming it in a difference, and how to compare it.
_CONTENT_CHECKS: dict[str, tuple[str, Callable[[str, str, str], bool]]] = {
    Component.HTML.value: ("the html", _is_same_html),
    Component.PROBLEM.value: ("the problem", _is_same_problem),
}


def _get_differences(written: _Written, draft: BlockDraft, course_key: str) -> list[str]:
    """Get what Studio holds differently from what was sent: the content, then each setting by name."""
    differences: list[str] = []
    check = _CONTENT_CHECKS.get(written.category or "")
    if check is not None and not check[1](written.data or "", draft.data or "", course_key):
        differences.append(check[0])
    differences.extend(key for key, value in written.metadata.items() if draft.metadata.get(key) != value)
    return differences


def _create_unverified_change(written: _Written, node_key: str, run: _Run) -> AppliedChange:
    """Create the result for a block that was written but cannot be read back, fingerprinted from what was sent."""
    draft = BlockDraft(written.locator or "", None, written.metadata | dict.fromkeys(written.nullout))
    return AppliedChange(
        node_key=node_key,
        status=AppliedChangeStatus.NOT_VERIFIED,
        locator=written.locator,
        fingerprint=get_fingerprint(draft, run.course_key),
        message="Written, not verified: Studio cannot read this kind of block back",
    )


async def _create_applied_change(written: _Written, node_key: str, run: _Run) -> AppliedChange:
    """Read the block back and report whether Studio holds what was sent."""
    if written.locator is None:
        return AppliedChange(
            node_key=node_key,
            status=AppliedChangeStatus.DIFFERS if written.differences else AppliedChangeStatus.APPLIED,
            message=f"Studio changed {' and '.join(written.differences)}" if written.differences else None,
        )
    if written.category in _UNREADABLE_CATEGORIES:
        return _create_unverified_change(written, node_key, run)
    draft = await get_block_draft(run.client, run.course_key, written.locator)
    differences = _get_differences(written, draft, run.course_key)
    return AppliedChange(
        node_key=node_key,
        status=AppliedChangeStatus.DIFFERS if differences else AppliedChangeStatus.APPLIED,
        locator=written.locator,
        fingerprint=get_fingerprint(draft, run.course_key),
        message=f"Studio changed {' and '.join(differences)}" if differences else None,
    )


def _get_file_refusal_or_none(change: CourseChange, run: _Run) -> str | None:
    """Get why a file the change names is missing, or None when each has a static path."""
    for element_id in change.files:
        if element_id in run.static_paths:
            continue
        return run.upload_errors.get(element_id, _IMAGE_NOT_FETCHED)
    return None


def _get_parent_refusal_or_none(change: CourseChange, run: _Run) -> str | None:
    """Get why the change's parent cannot hold it: not created, failed, or of a kind that cannot hold its kind."""
    if change.parent_key is not None:
        if change.parent_key not in run.locators:
            return _PARENT_NOT_CREATED
        if change.parent_key in run.failed:
            return _PARENT_FAILED
    if change.kind not in _ALLOWED_PARENT_KINDS:
        return None
    parent_kind = run.kinds[change.parent_key] if change.parent_key is not None else None
    if parent_kind != _ALLOWED_PARENT_KINDS[change.kind]:
        parent_name = parent_kind.value if parent_kind is not None else "course"
        return f"A {change.kind.value} cannot be placed in {'the' if parent_kind is None else 'a'} {parent_name}"
    return None


def _get_refusal_or_none(change: CourseChange, run: _Run) -> str | None:
    """Get why the change cannot be tried, or None when it can."""
    if change.action != ChangeAction.ADD and not (
        change.action == ChangeAction.UPDATE and change.kind in _COURSE_SETTING_KINDS
    ):
        return f"The Open edX writer cannot {change.action.value} a {change.kind.value}; it only adds"
    return _get_parent_refusal_or_none(change, run) or _get_file_refusal_or_none(change, run)


def _create_failed_change(node_key: str, message: str, locator: str | None = None) -> AppliedChange:
    """Create the result for a change that failed."""
    return AppliedChange(node_key=node_key, status=AppliedChangeStatus.FAILED, locator=locator, message=message)


def _get_failure_message(change: CourseChange, err: Exception, run: _Run) -> str:
    """Get the message for a failed write: the reason, and the incomplete block it left in the course, if any.

    A problem that cannot be built names its block and the reason.
    """
    reason = (
        f"The problem {change.node_key} was not built: {err.message}" if isinstance(err, ProblemNotBuilt) else str(err)
    )
    category = run.categories.get(change.node_key)
    if category is None:
        return reason
    return f"{reason}; an incomplete {category} block was left in the course"


async def _try_apply_change(change: CourseChange, run: _Run) -> AppliedChange:
    """Apply one change and read its block back, reporting a failure on the change instead of raising it."""
    refusal = _get_refusal_or_none(change, run)
    if refusal is not None:
        return _create_failed_change(change.node_key, refusal)
    try:
        written = await _APPLIERS[change.kind](change, run)
    except _WRITE_ERRORS as err:
        logger.error("Open edX course writer: change %s of %s failed: %s", change.node_key, run.course_key, err)
        message = _get_failure_message(change, err, run)
        return _create_failed_change(change.node_key, message, run.locators.get(change.node_key))
    try:
        return await _create_applied_change(written, change.node_key, run)
    except _WRITE_ERRORS as err:
        logger.error(
            "Open edX course writer: change %s of %s was not read back: %s", change.node_key, run.course_key, err
        )
        message = f"Written, but Studio could not read it back: {err}"
        return _create_failed_change(change.node_key, message, written.locator)


async def _upload_files(run: _Run, files: list[CourseFile]) -> None:
    """Upload every file to the course; a refused file is recorded with its reason, and the rest go on."""
    for file in files:
        run.files[file.element_id] = file
        try:
            run.static_paths[file.element_id] = await upload_course_file(run.client, run.course_key, file)
        except _WRITE_ERRORS as err:
            logger.error("Open edX course writer: %s was not uploaded to %s: %s", file.file_name, run.course_key, err)
            run.upload_errors[file.element_id] = str(err)


def _get_graded_counts(changes: list[CourseChange]) -> Counter[str]:
    """Count the subsections the changes grade, by assignment type."""
    return Counter(
        change.schedule.graded_as.value
        for change in changes
        if change.kind == CourseNodeKind.SUBSECTION and change.schedule and change.schedule.graded_as
    )


async def apply_openedx_changes(
    course_key: str, changes: list[CourseChange], files: list[CourseFile]
) -> list[AppliedChange]:
    """Write changes into a course as drafts, in order, and read each block back.

    Files are uploaded first. A change that fails is reported on its own, with its descendants, and the rest
    go on; nothing is published. The files hold image bytes the caller fetched for this call; none is kept.

    - A text or video becomes a raw html component, with each image placeholder replaced by its static path.
    - A problem capa cannot grade becomes a raw html component holding its question, hints and explanation; its
      answers and grading settings are not written.
    - An open response becomes an open response assessment component; a submission date it does not set is cleared.
    - A drag and drop problem or an open response cannot be read back, so it is reported not verified, with the
      fingerprint of what was sent.
    - A block Studio changed is reported as differing, with the fingerprint of what Studio holds.
    - A grading policy takes each assignment type's count of graded subsections from the count the type carries;
      a type that carries none takes the subsections the call grades as it.

    Args:
        course_key: The course to write to, such as ``course-v1:Org+N+R``.
        changes: The changes to apply, parents before their children.
        files: The images the changes carry, with their bytes.

    Returns:
        How each change stands, in the order of ``changes``.
    """
    try:
        client = await _open_client()
    except (PluginNotConfiguredError, PluginConfigInvalidError) as err:
        logger.error("Open edX course writer: the settings of %s could not be loaded: %s", course_key, err)
        return [_create_failed_change(change.node_key, str(err)) for change in changes]
    async with client:
        run = _Run(client, course_key, _get_graded_counts(changes))
        await _upload_files(run, files)
        applied: list[AppliedChange] = []
        for change in changes:
            result = await _try_apply_change(change, run)
            if result.status == AppliedChangeStatus.FAILED:
                run.failed.add(change.node_key)
            applied.append(result)
        return applied


# The problem kinds the Open edX writer can build.
OPENEDX_PROBLEM_KINDS = frozenset(
    {
        ProblemKind.SINGLE_SELECT,
        ProblemKind.MULTIPLE_SELECT,
        ProblemKind.DROPDOWN,
        ProblemKind.TEXT_INPUT,
        ProblemKind.NUMERICAL_INPUT,
        ProblemKind.DRAG_AND_DROP,
        ProblemKind.OPEN_RESPONSE,
    }
)

OPENEDX_COURSE_WRITER = CourseWriter(
    OPENEDX_PLUGIN_NAME,
    OPENEDX_PROBLEM_KINDS,
    get_ungradable_reason_or_none,
    create_openedx_course,
    apply_openedx_changes,
)
