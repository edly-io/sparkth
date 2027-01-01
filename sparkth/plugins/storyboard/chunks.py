"""Cutting storyboards into the chunks of a course plan, and composing the course outline from its parts.

A course plan names where each module and each shared part starts. A start may be any element; the part begins at the
top-level element that holds it and runs up to the next start, across documents.
"""

# This file was generated with LLM assistance.

from collections import Counter
from collections.abc import Mapping, Sequence
from itertools import pairwise

from sparkth.lib.log import get_logger
from sparkth.plugins.storyboard.enums import ChunkKind, FlagKind, FlagSeverity
from sparkth.plugins.storyboard.lib.schemas import (
    CourseOutline,
    CourseSettings,
    ElementReference,
    GradingPolicy,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import Storyboard, StoryboardElement
from sparkth.plugins.storyboard.references import get_elements_by_id, get_normalised_text, get_reference_text
from sparkth.plugins.storyboard.schemas import CourseChunk, CoursePlan, CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.types import ChunkRanges

logger = get_logger(__name__)


def _get_top_level_ids(storyboards: Sequence[Storyboard]) -> list[str]:
    """Get the ids of the top-level elements of the storyboards, in reading order.

    Args:
        storyboards: The storyboards, in attachment order.

    Returns:
        The ids of the top-level elements of each storyboard, one storyboard after the other.
    """
    return [element.id for storyboard in storyboards for element in storyboard.elements]


def _get_top_level_ids_by_element(storyboards: Sequence[Storyboard]) -> dict[str, str]:
    """Get, for every element, the id of the top-level element that holds it.

    Args:
        storyboards: The storyboards, in attachment order.

    Returns:
        The top-level element's id for each element id; a top-level element holds itself.
    """
    holders: dict[str, str] = {}
    for storyboard in storyboards:
        top_level_ids = {element.id for element in storyboard.elements}
        top_level_id = ""
        for element in storyboard.all_elements:
            if element.id in top_level_ids:
                top_level_id = element.id
            holders[element.id] = top_level_id
    return holders


def _get_repeated_start_errors(starts: Sequence[str]) -> list[str]:
    """Get an error for each element that is named as the start of more than one part.

    Args:
        starts: The ids of the starts of every module and shared part.

    Returns:
        One error for each id that appears more than once.
    """
    return [
        f"Element {element_id} starts more than one part: name it once."
        for element_id, count in Counter(starts).items()
        if count > 1
    ]


def _get_same_element_errors(starts: Sequence[str], holders: dict[str, str]) -> list[str]:
    """Get an error for each start that sits inside a top-level element another start already sits in.

    Args:
        starts: The ids of the starts of every module and shared part, each once.
        holders: The top-level element's id for each element id.

    Returns:
        One error for each start after the first in a top-level element, naming both starts.
    """
    first_starts: dict[str, str] = {}
    errors: list[str] = []
    for start in starts:
        top_level_id = holders[start]
        if top_level_id not in first_starts:
            first_starts[top_level_id] = start
            continue
        errors.append(
            f"Elements {first_starts[top_level_id]} and {start} start parts inside one element, {top_level_id}: "
            "start each part at a different top-level element."
        )
    return errors


def _get_module_order_errors(
    modules: Sequence[str], holders: dict[str, str], storyboards: Sequence[Storyboard]
) -> list[str]:
    """Get an error for each module that starts before the module above it.

    Args:
        modules: The ids of the first element of each module, in the plan's order.
        holders: The top-level element's id for each element id.
        storyboards: The storyboards, in attachment order.

    Returns:
        One error for each module that starts at an earlier top-level element than the module above it.
    """
    positions = {element_id: position for position, element_id in enumerate(_get_top_level_ids(storyboards))}
    return [
        f"Module {number} starts before module {number - 1}: list the modules in storyboard order."
        for number, (above, module) in enumerate(pairwise(modules), start=2)
        if above in holders and module in holders and positions[holders[module]] < positions[holders[above]]
    ]


def get_plan_errors(plan: CoursePlan, storyboards: Sequence[Storyboard]) -> list[str]:
    """Get what is wrong with where a plan starts its modules and shared parts.

    Args:
        plan: The course plan.
        storyboards: The storyboards the plan was written from, in attachment order.

    Returns:
        The errors, each a sentence the agent can act on; empty when every start is a known element, starts one part,
        sits in a top-level element of its own and the modules are in storyboard order.
    """
    holders = _get_top_level_ids_by_element(storyboards)
    starts = [*plan.modules, *plan.shared_parts]
    known = [start for start in starts if start in holders]
    errors = [f"Element {start} does not exist." for start in dict.fromkeys(starts) if start not in holders]
    errors.extend(_get_repeated_start_errors(known))
    errors.extend(_get_same_element_errors(list(dict.fromkeys(known)), holders))
    errors.extend(_get_module_order_errors(plan.modules, holders, storyboards))
    return errors


def create_course_chunks(plan: CoursePlan, storyboards: Sequence[Storyboard]) -> list[CourseChunk]:
    """Create the chunks of a course: the course settings, then one module for each start of the plan.

    The plan must have no error, so that every start is an element of the storyboards.

    Args:
        plan: The course plan.
        storyboards: The storyboards the plan was written from, in attachment order.

    Returns:
        The course settings chunk, then a module chunk starting at the top-level element of each module start.
    """
    holders = _get_top_level_ids_by_element(storyboards)
    return [
        CourseChunk(kind=ChunkKind.COURSE_SETTINGS, first_element_id=None),
        *(CourseChunk(kind=ChunkKind.MODULE, first_element_id=holders[start]) for start in plan.modules),
    ]


def get_shared_part_starts(plan: CoursePlan, storyboards: Sequence[Storyboard]) -> list[str]:
    """Get the top-level element that each shared part of the plan starts at.

    The plan must have no error, so that every start is an element of the storyboards.

    Args:
        plan: The course plan.
        storyboards: The storyboards the plan was written from, in attachment order.

    Returns:
        The ids of the top-level elements that hold the shared part starts, in reading order.
    """
    holders = _get_top_level_ids_by_element(storyboards)
    starts = {holders[start] for start in plan.shared_parts}
    return [element_id for element_id in _get_top_level_ids(storyboards) if element_id in starts]


def get_chunk_ranges(
    chunks: Sequence[CourseChunk], shared_parts: Sequence[str], storyboards: Sequence[Storyboard]
) -> ChunkRanges:
    """Get the top-level elements of each chunk and of the shared parts.

    Each part starts at a top-level element named by a chunk or a shared part and runs up to the next start, across
    documents. The elements before the first start belong to the course settings, the first chunk.

    Args:
        chunks: The chunks of the course, the course settings first.
        shared_parts: The ids of the top-level elements that the shared parts start at.
        storyboards: The storyboards, in attachment order.

    Returns:
        The top-level elements of every chunk, in chunk order, and the top-level elements of each shared part, with
        the shared parts in reading order.
    """
    chunk_by_start = {chunk.first_element_id: index for index, chunk in enumerate(chunks) if chunk.first_element_id}
    chunk_parts: list[list[StoryboardElement]] = [[] for _ in chunks]
    shared_elements: list[list[StoryboardElement]] = []
    part = chunk_parts[0]
    for storyboard in storyboards:
        for element in storyboard.elements:
            if element.id in shared_parts:
                part = []
                shared_elements.append(part)
            elif element.id in chunk_by_start:
                part = chunk_parts[chunk_by_start[element.id]]
            part.append(element)
    return ChunkRanges(
        chunks=tuple(tuple(part) for part in chunk_parts),
        shared=tuple(tuple(part) for part in shared_elements),
    )


def create_plan_outline(plan: CoursePlan, author_time_zone: str | None) -> CourseOutline:
    """Create the outline of a plan: its title as the course settings and no section yet.

    Args:
        plan: The course plan.
        author_time_zone: The IANA name of the author's time zone, or None when it is not known.

    Returns:
        The outline, with the plan's writer, identity, storyboard revisions and flags.
    """
    return CourseOutline(
        writer=plan.writer,
        identity=plan.identity,
        storyboard_revisions=plan.storyboard_revisions,
        settings=CourseSettings(title=plan.title),
        sections=[],
        flags=plan.flags,
        author_time_zone=author_time_zone,
    )


def _is_same_title(
    first: ElementReference, second: ElementReference, elements: Mapping[str, StoryboardElement]
) -> bool:
    """Check whether two references name the same text, whether as a whole element or as an excerpt.

    Args:
        first: The first reference.
        second: The second reference.
        elements: The elements by id.

    Returns:
        True when the references are equal, or the texts they name are equal apart from whitespace; False when they
        differ or one of them names no text in the elements.
    """
    if first == second:
        return True
    try:
        first_text = get_normalised_text(get_reference_text(first, elements))
        second_text = get_normalised_text(get_reference_text(second, elements))
    except ValueError as err:
        logger.warning("Course settings check: a title reference cannot be read to compare the titles: %s", err)
        return False
    return first_text == second_text


def get_settings_errors(
    outline: CourseOutline, settings: CourseSettingsOutline, storyboards: Sequence[Storyboard]
) -> list[str]:
    """Get what is wrong with the course settings against the outline the course was created from.

    Args:
        outline: The outline composed so far, whose title the course was created with.
        settings: The outline of the course settings chunk.
        storyboards: The storyboards the course settings were written from, in attachment order.

    Returns:
        The errors; empty when the settings title names the same text as the outline's course title.
    """
    title = outline.settings.title
    if _is_same_title(settings.settings.title, title, get_elements_by_id(storyboards)):
        return []
    kept = f"the excerpt {title.excerpt!r} of" if title.excerpt else "the whole of"
    return [f"Keep the course title as {kept} element {title.element_id}: the course was created with it."]


def _get_graded_type_names(outline: CourseOutline) -> set[str]:
    """Get the names of the assignment types that a subsection of the outline is graded as.

    Args:
        outline: The outline composed from every part of the course.

    Returns:
        The names, each once.
    """
    return {
        subsection.graded_as.value
        for section in outline.sections
        for subsection in section.subsections
        if subsection.graded_as is not None
    }


def get_unused_assignment_type_errors(outline: CourseOutline) -> list[str]:
    """Get an error for each assignment type of the grading policy that no subsection of the outline is graded as.

    Studio refuses a grading policy that asks for none of a type's subsections. A flag of either severity that cites
    the element of the type's name or weight clears the error: a critical flag holds the grading for the author's
    answer, and a review-later flag leaves the type out of the policy.

    Args:
        outline: The outline composed from every part of the course.

    Returns:
        One error for each unused assignment type that no flag cites; empty when the outline has no grading.
    """
    if outline.grading is None:
        return []
    graded = _get_graded_type_names(outline)
    asked = {reference.element_id for flag in outline.flags for reference in flag.references}
    errors: list[str] = []
    for assignment_type in outline.grading.assignment_types:
        name = assignment_type.name
        if name.value in graded or {name.source.element_id, assignment_type.weight.source.element_id} & asked:
            continue
        element_id = name.source.element_id
        errors.append(
            f"Assignment type {name.value} grades no subsection. Grade a subsection as {name.value} only when the "
            f"storyboard says that subsection is graded as {name.value}. Otherwise flag the grading line: raise a "
            f"critical flag that cites element {element_id} and asks the author which subsections {name.value} "
            f"grades, or a review-later flag that cites element {element_id} when {name.value} is not graded in the "
            "LMS, so it is left out of the policy."
        )
    return errors


def get_used_grading_or_none(outline: CourseOutline) -> GradingPolicy | None:
    """Get the outline's grading policy without the assignment types that no subsection is graded as.

    Every other assignment type and the cutoffs stay as written.

    Args:
        outline: The outline composed from every part of the course.

    Returns:
        The policy, or None when the outline has no grading.
    """
    if outline.grading is None:
        return None
    graded = _get_graded_type_names(outline)
    used = [kind for kind in outline.grading.assignment_types if kind.name.value in graded]
    return outline.grading.model_copy(update={"assignment_types": used})


def create_unused_assignment_type_flags(outline: CourseOutline) -> list[StoryboardFlag]:
    """Create a review-later flag for each assignment type that the grading policy leaves out.

    A type is left out when no subsection of the outline is graded as it. Each flag names the type, its weight and
    what the weights of the other types add up to, says that no learner can score more than that total, and cites the
    element of the type's name.

    Args:
        outline: The outline composed from every part of the course.

    Returns:
        One flag for each left-out type; empty when the outline has no grading or every type is used.
    """
    if outline.grading is None:
        return []
    graded = _get_graded_type_names(outline)
    kept = sum(kind.weight.value for kind in outline.grading.assignment_types if kind.name.value in graded)
    return [
        StoryboardFlag(
            kind=FlagKind.MISSING,
            severity=FlagSeverity.REVIEW_LATER,
            message=(
                f"{kind.name.value} ({kind.weight.value:g}%) is not in Studio's grading policy: no subsection is "
                f"graded as it. The graded types add up to {kept:g}%, so no learner can score more than {kept:g}%."
            ),
            references=[kind.name.source],
        )
        for kind in outline.grading.assignment_types
        if kind.name.value not in graded
    ]


def create_outline_with_settings(outline: CourseOutline, settings: CourseSettingsOutline) -> CourseOutline:
    """Create the outline that holds the course settings, with their instructions and flags added.

    Args:
        outline: The outline composed so far.
        settings: The outline of the course settings chunk.

    Returns:
        The outline, with the settings and grading of the chunk and its instructions and flags after the existing ones.

    Raises:
        ValidationError: The composed outline is invalid.
    """
    return CourseOutline.model_validate(
        {
            **dict(outline),
            "settings": settings.settings,
            "grading": settings.grading,
            "instructions": [*outline.instructions, *settings.instructions],
            "flags": [*outline.flags, *settings.flags],
        }
    )


def create_outline_with_module(outline: CourseOutline, module: ModuleOutline) -> CourseOutline:
    """Create the outline that holds a module as its last section, with its instructions and flags added.

    Args:
        outline: The outline composed so far.
        module: The outline of the module chunk.

    Returns:
        The outline, with the module's section after the existing ones and its instructions and flags added.

    Raises:
        ValidationError: The composed outline is invalid, such as a node key used twice or a subsection graded as an
            assignment type the grading policy does not define.
    """
    return CourseOutline.model_validate(
        {
            **dict(outline),
            "sections": [*outline.sections, module.section],
            "instructions": [*outline.instructions, *module.instructions],
            "flags": [*outline.flags, *module.flags],
        }
    )


def create_settings_check_outline(outline: CourseOutline, settings: CourseSettingsOutline) -> CourseOutline:
    """Create the outline that the course settings are checked as: no section, and only their own flags.

    Args:
        outline: The outline composed so far.
        settings: The outline of the course settings chunk.

    Returns:
        The outline with the chunk's settings and grading, the instructions composed so far and the chunk's own, and
        only the chunk's flags.

    Raises:
        ValidationError: The outline is invalid.
    """
    return CourseOutline.model_validate(
        {
            **dict(outline),
            "settings": settings.settings,
            "grading": settings.grading,
            "sections": [],
            "instructions": [*outline.instructions, *settings.instructions],
            "flags": settings.flags,
        }
    )


def create_module_check_outline(outline: CourseOutline, module: ModuleOutline) -> CourseOutline:
    """Create the outline that a module is checked as: only that module's section, and only its own flags.

    Args:
        outline: The outline composed so far.
        module: The outline of the module chunk.

    Returns:
        The outline with the composed settings and grading, the instructions composed so far and the module's own, the
        module's section and only the module's flags.

    Raises:
        ValidationError: The outline is invalid, such as a flag naming a node the module does not have.
    """
    return CourseOutline.model_validate(
        {
            **dict(outline),
            "sections": [module.section],
            "instructions": [*outline.instructions, *module.instructions],
            "flags": module.flags,
        }
    )
