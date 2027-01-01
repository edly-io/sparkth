"""Checks a course outline against its storyboards before anything reaches an LMS."""

# This file was generated with LLM assistance.

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from sparkth.lib.log import get_logger
from sparkth.lib.time_zone import get_time_zone_or_none
from sparkth.plugins.storyboard.answer_marks import (
    get_answer_tick_indexes,
    get_choice_indexes_leaving_out_tick,
    get_element_without_tick,
    get_marks_singling_out_answers,
    get_stem_kind_or_none,
    is_answer_from_formatting,
)
from sparkth.plugins.storyboard.changes import create_resolved_problem
from sparkth.plugins.storyboard.dates import (
    END_OF_DAY,
    START_OF_DAY,
    count_dates_written,
    get_only_time_written_or_none,
    get_zoned_date_or_none,
    is_date_written,
    is_time_written,
)
from sparkth.plugins.storyboard.enums import ElementKind, FlagKind, FlagSeverity, ProblemKind
from sparkth.plugins.storyboard.lib.hooks import CourseWriter
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    AssessmentStep,
    CitedDate,
    CitedNumber,
    CitedPacing,
    CitedRequirement,
    CitedShowAnswer,
    CitedText,
    CourseOutline,
    ElementReference,
    Instruction,
    OpenResponseSpec,
    OutlineNode,
    ProblemComponent,
    ProblemOption,
    ProblemSpec,
    ResolvedProblem,
    Section,
    StoryboardFlag,
    Subsection,
    TextComponent,
    Unit,
    VideoComponent,
    get_nodes,
)
from sparkth.plugins.storyboard.lib.types import FidelityReport, Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.references import (
    get_elements_by_id,
    get_excerpt_span,
    get_normalised_text,
    get_reference_text,
    get_self_and_descendants,
    is_storable_run_text,
)
from sparkth.plugins.storyboard.rendering import (
    PLACEHOLDER_VIDEO_EMBED_URL,
    get_video_embed_url_or_placeholder,
    get_video_url_or_none,
    is_web_link,
)
from sparkth.plugins.storyboard.types import ChunkScope

logger = get_logger(__name__)

# The offsets of a part of an element's text, or None for the whole element.
type _Span = tuple[int, int] | None

_SELECT_KINDS = frozenset({ProblemKind.SINGLE_SELECT, ProblemKind.MULTIPLE_SELECT, ProblemKind.DROPDOWN})
_INPUT_KINDS = frozenset({ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT})
_CITED_VALUES = (CitedText, CitedNumber, CitedDate, CitedShowAnswer, CitedPacing, CitedRequirement)

# A number as a source writes it: digits with thousands separators and a decimal part, or a decimal part alone.
# The words of a line that asks for a discussion: discuss, discussion, forum, or a post with a reply or response.
_ASKS_FOR_DISCUSSION = re.compile(
    r"\bdiscuss\w*|\bforum\b|\bpost\b.*\b(?:repl(?:y|ies)|respon(?:d|se))|\b(?:repl(?:y|ies)|respon(?:d|se))\b.*\bpost\b",
    re.IGNORECASE,
)

# The words that turn a discussion down: "no discussion", "without a forum".
_REFUSES_DISCUSSION = re.compile(r"\b(?:no|not|without)\s+(?:\w+\s+){0,2}(?:discuss\w*|forum)", re.IGNORECASE)

_WRITTEN_NUMBER = re.compile(r"(?<![\d.])[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)")


@dataclass(frozen=True)
class _Placement:
    """A reference that puts storyboard text into the course.

    Attributes:
        node: The outline node that holds the reference, or None for a course setting.
        reference: The reference.
        is_ordered: Whether the reference must follow the storyboard's order; the answer key of a problem need not.
        is_plain: Whether the course holds the reference as plain text, not as HTML.
    """

    node: OutlineNode | None
    reference: ElementReference
    is_ordered: bool = True
    is_plain: bool = False


@dataclass(frozen=True)
class _Context:
    """What the rules of the check read.

    Attributes:
        outline: The outline being checked.
        storyboards: The storyboards the outline was written from, in attachment order.
        checked_elements: The top-level elements that each must be accounted for: those of every storyboard, or the
            chunk's own when the check is scoped.
        own_element_ids: The ids of the chunk's own elements and what they hold, or None when the check is not scoped.
        shared_element_ids: The ids of the shared parts' elements and what they hold, or nothing when not scoped.
        elements: Every storyboard element by id.
        positions: Each element's place in reading order, as its document's rank and its index in the document.
        placements: Every reference that puts storyboard text into the course, in outline order.
        instruction_ids: The ids of the instruction elements the outline lists.
        writer: The course writer the outline is for.
    """

    outline: CourseOutline
    storyboards: Sequence[Storyboard]
    checked_elements: tuple[StoryboardElement, ...]
    own_element_ids: frozenset[str] | None
    shared_element_ids: frozenset[str]
    elements: Mapping[str, StoryboardElement]
    positions: Mapping[str, tuple[int, int]]
    placements: tuple[_Placement, ...]
    instruction_ids: frozenset[str]
    writer: CourseWriter


def _create_flag(
    kind: FlagKind,
    message: str,
    references: Sequence[ElementReference] = (),
    node_key: str | None = None,
    kept_node_key: str | None = None,
) -> StoryboardFlag:
    """Create a flag the check raises, for the author to review later.

    Args:
        kind: The kind of change.
        message: What the author needs to know.
        references: The references.
        node_key: The node key.
        kept_node_key: The kept node key.

    Returns:
        The flag.
    """
    return StoryboardFlag(
        kind=kind,
        severity=FlagSeverity.REVIEW_LATER,
        message=message,
        references=list(references),
        node_key=node_key,
        kept_node_key=kept_node_key,
    )


def _get_models(value: object) -> Iterator[BaseModel]:
    """Get every model inside a value, however deep, in field order.

    Args:
        value: A model, or a list that may hold models.

    Yields:
        The value if it is a model, then the models in its fields, and so on down.
    """
    if isinstance(value, BaseModel):
        yield value
        for name in type(value).model_fields:
            yield from _get_models(getattr(value, name))
    elif isinstance(value, list):
        for item in value:
            yield from _get_models(item)


def _get_all_references(outline: CourseOutline) -> list[ElementReference]:
    """Get every element reference anywhere in the outline.

    Args:
        outline: The outline.

    Returns:
        Every reference, in field order.
    """
    return [model for model in _get_models(outline) if isinstance(model, ElementReference)]


def _get_instruction_element_ids(outline: CourseOutline) -> list[str]:
    """Get the ids of the instruction elements the outline lists or a node cites.

    Args:
        outline: The outline.

    Returns:
        The ids of the instruction elements.
    """
    listed = [model.element_id for model in _get_models(outline) if isinstance(model, Instruction)]
    cited = [node.instruction_id for node in get_nodes(outline.sections) if node.instruction_id is not None]
    return listed + cited


def get_referenced_element_ids(outline: CourseOutline) -> set[str]:
    """Get the id of every element an outline cites anywhere.

    Args:
        outline: The outline to read.

    Returns:
        The ids of the elements it places, cites, reads as instructions or names in a flag.
    """
    ids = {reference.element_id for reference in _get_all_references(outline)}
    return ids | set(_get_instruction_element_ids(outline))


def _get_cited_sources(outline: CourseOutline) -> list[ElementReference]:
    """Get the source of every cited value and assessment step, and of every correct option.

    Args:
        outline: The outline.

    Returns:
        The sources, in field order.
    """
    sources: list[ElementReference] = []
    for model in _get_models(outline):
        if isinstance(model, (*_CITED_VALUES, AssessmentStep)):
            sources.append(model.source)
        elif isinstance(model, ProblemOption) and model.correct_source is not None:
            sources.append(model.correct_source)
    return sources


def _get_rubric_references(problem: ProblemSpec) -> list[ElementReference]:
    """Get the references that place the text of an open response's rubric.

    Args:
        problem: The problem.

    Returns:
        The label and prompt of each criterion, each followed by the label and explanation of its options; nothing for
        a problem that is not an open response.
    """
    if problem.open_response is None:
        return []
    references: list[ElementReference] = []
    for criterion in problem.open_response.criteria:
        references.extend([criterion.label, *criterion.prompt])
        for option in criterion.options:
            references.extend([option.label, *option.explanation])
    return references


def _get_problem_references(problem: ProblemSpec) -> list[ElementReference]:
    """Get the references that place a problem's text, in reading order of its parts.

    Args:
        problem: The problem.

    Returns:
        The problem's references.
    """
    references = list(problem.stem)
    for option in problem.options:
        references.extend([option.text, *option.feedback])
    references.extend(answer.text for answer in problem.answers)
    references.extend(zone.title for zone in problem.zones)
    references.extend(item.text for item in problem.items)
    references.extend(_get_rubric_references(problem))
    references.extend([*problem.hints, *problem.explanation])
    return references


def _get_node_references(node: OutlineNode) -> list[ElementReference]:
    """Get the references that place a node's text: its title, then its content.

    Args:
        node: The outline node.

    Returns:
        The node's references.
    """
    references = [] if node.title is None else [node.title]
    if isinstance(node, TextComponent):
        references.extend(node.content)
    elif isinstance(node, VideoComponent):
        references.append(node.video)
    elif isinstance(node, ProblemComponent):
        references.extend(_get_problem_references(node.problem))
    return references


def _get_unordered_references(node: OutlineNode) -> list[ElementReference]:
    """Get the references of a problem's answer key and rubric, which may sit anywhere in the storyboard.

    Args:
        node: An outline node.

    Returns:
        The feedback, answers, rubric, hints and explanation of a problem; nothing for any other node.
    """
    if not isinstance(node, ProblemComponent):
        return []
    problem = node.problem
    feedback = [reference for option in problem.options for reference in option.feedback]
    answers = [answer.text for answer in problem.answers]
    return [*feedback, *answers, *_get_rubric_references(problem), *problem.hints, *problem.explanation]


def _get_plain_references(node: OutlineNode) -> list[ElementReference]:
    """Get the references the course holds as plain text, such as a title, an answer, a zone, an item or a rubric text.

    Args:
        node: An outline node.

    Returns:
        The node's title and, for a problem, its answers, zone titles, item texts and rubric texts.
    """
    references = [] if node.title is None else [node.title]
    if isinstance(node, ProblemComponent):
        problem = node.problem
        references += [answer.text for answer in problem.answers]
        references += [zone.title for zone in problem.zones]
        references += [item.text for item in problem.items]
        references += _get_rubric_references(problem)
    return references


def _get_placements(outline: CourseOutline) -> tuple[_Placement, ...]:
    """Get every placement of the outline: the course settings, then each node.

    Args:
        outline: The outline.

    Returns:
        The placements, in outline order.
    """
    settings = outline.settings
    setting_references = [settings.title, *settings.short_description, *settings.overview]
    plain = {id(settings.title), *(id(reference) for reference in settings.short_description)}
    placements = [_Placement(None, reference, True, id(reference) in plain) for reference in setting_references]
    for node in get_nodes(outline.sections):
        unordered = {id(reference) for reference in _get_unordered_references(node)}
        plain_ids = {id(reference) for reference in _get_plain_references(node)}
        placements.extend(
            _Placement(node, reference, id(reference) not in unordered, id(reference) in plain_ids)
            for reference in _get_node_references(node)
        )
    return tuple(placements)


def _get_element_ids(elements: Sequence[StoryboardElement]) -> frozenset[str]:
    """Get the ids of some elements and of everything nested in them.

    Args:
        elements: The elements.

    Returns:
        The ids.
    """
    return frozenset(part.id for element in elements for part in get_self_and_descendants(element))


def _create_context(
    outline: CourseOutline, storyboards: Sequence[Storyboard], writer: CourseWriter, scope: ChunkScope | None
) -> _Context:
    """Create what the rules read, from an outline, its storyboards, the course writer and the chunk checked.

    Args:
        outline: The outline.
        storyboards: The storyboards, in attachment order.
        writer: The course writer the outline is for.
        scope: The chunk the check is limited to, or None to check every element of every storyboard.

    Returns:
        The context.
    """
    positions = {
        element.id: (rank, index)
        for rank, storyboard in enumerate(storyboards)
        for index, element in enumerate(storyboard.all_elements)
    }
    return _Context(
        outline,
        storyboards,
        tuple(element for storyboard in storyboards for element in storyboard.elements)
        if scope is None
        else scope.elements,
        None if scope is None else _get_element_ids(scope.elements),
        frozenset() if scope is None else _get_element_ids(scope.shared_elements),
        get_elements_by_id(storyboards),
        positions,
        _get_placements(outline),
        frozenset(instruction.element_id for instruction in outline.instructions),
        writer,
    )


def _get_covered(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> list[tuple[str, _Span]]:
    """Get the elements a reference covers, and the part of each.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The covered element ids with their spans: the whole element and everything nested in it, or the one span of
        an excerpt. Nothing when the element is unknown or the excerpt is not in its text.
    """
    element = elements.get(reference.element_id)
    if element is None:
        return []
    if reference.excerpt is None:
        return [(part.id, None) for part in get_self_and_descendants(element)]
    span = get_excerpt_span(element.text, reference.excerpt)
    return [] if span is None else [(element.id, span)]


def _get_text_or_none(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> str | None:
    """Get the text a reference names, or None when its element is unknown or its excerpt is not in the element.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        The text, or None when the element is unknown, the excerpt is not in it or the text cannot be stored.
    """
    element = elements.get(reference.element_id)
    if element is None:
        return None
    if reference.excerpt is not None and get_excerpt_span(element.text, reference.excerpt) is None:
        return None
    try:
        return get_reference_text(reference, elements)
    except ValueError:
        return None


def _is_overlapping(first: _Span, second: _Span) -> bool:
    """Check whether two parts of an element's text share any text; a whole element overlaps every part.

    Args:
        first: The first part, or None for a whole element.
        second: The second part, or None for a whole element.

    Returns:
        True when the two parts share any text.
    """
    if first is None or second is None:
        return True
    return first[0] < second[1] and second[0] < first[1]


def _get_revision_errors(context: _Context) -> list[str]:
    """Get an error for each storyboard read at another revision, or attached in another order.

    Args:
        context: What the rules read.

    Returns:
        One error per stale document, or one for a different order.
    """
    expected = [(storyboard.document_id, storyboard.revision) for storyboard in context.storyboards]
    actual = [(item.document_id, item.revision) for item in context.outline.storyboard_revisions]
    if expected == actual:
        return []
    read = dict(actual)
    stale = [document_id for document_id, revision in expected if read.get(document_id) != revision]
    stale += [document_id for document_id, _ in actual if document_id not in {i for i, _ in expected}]
    if not stale:
        return ["Read the storyboards again: the storyboards are now attached in another order."]
    return [f"Read the storyboards again: document {document_id} is now at another revision." for document_id in stale]


def _get_unknown_element_errors(context: _Context) -> list[str]:
    """Get an error for each element that a reference, instruction or flag names and no storyboard has.

    Args:
        context: What the rules read.

    Returns:
        The errors, one per mention.
    """
    ids = [reference.element_id for reference in _get_all_references(context.outline)]
    ids += _get_instruction_element_ids(context.outline)
    return [f"Element {element_id} does not exist." for element_id in ids if element_id not in context.elements]


def _get_excerpt_errors(context: _Context) -> list[str]:
    """Get an error for each excerpt that is not the exact text of its element, apart from whitespace and Unicode form.

    Args:
        context: What the rules read.

    Returns:
        The errors.
    """
    errors: list[str] = []
    for reference in _get_all_references(context.outline):
        element = context.elements.get(reference.element_id)
        if element is None or reference.excerpt is None:
            continue
        if get_excerpt_span(element.text, reference.excerpt) is None:
            errors.append(f"The excerpt of element {element.id} is not its exact text: copy it exactly.")
    return errors


def _get_numbers_written(text: str) -> list[float]:
    """Get the numbers a text writes, with thousands separators removed.

    Args:
        text: The text.

    Returns:
        The numbers, in order.
    """
    return [float(written.replace(",", "")) for written in _WRITTEN_NUMBER.findall(text)]


def _is_written(model: CitedText | CitedNumber | CitedDate, source: str) -> bool:
    """Check whether a cited value is written in the text it cites.

    Args:
        model: The cited value.
        source: The text of its source.

    Returns:
        For a text, whether the source holds it; for a number, whether the source writes it; for a date, whether the
        source writes its year, its month and its day of the month.
    """
    if isinstance(model, CitedText):
        return get_normalised_text(model.value) in get_normalised_text(source)
    if isinstance(model, CitedNumber):
        return model.value in _get_numbers_written(source)
    return is_date_written(model.value, source)


def _get_shown_value(model: CitedText | CitedNumber | CitedDate) -> str:
    """Get a cited value as the author reads it in an error.

    Args:
        model: The cited value.

    Returns:
        The value as text.
    """
    if isinstance(model, CitedNumber):
        return f"{model.value:g}"
    return model.value.isoformat() if isinstance(model, CitedDate) else model.value


def _get_cited_value_errors(context: _Context) -> list[str]:
    """Get an error for each cited text, number or date that its source does not write.

    A date and time is also an error when its source writes the date but not the hour and minute, and a date alone is
    an error when its source writes exactly one date and one time.
    The show-answer rule, the pacing, the requirement of a response and the kind of an assessment step are the only
    values left to the preview, because their wording in a storyboard cannot be listed.

    Args:
        context: What the rules read.

    Returns:
        An error for each cited value its source does not write.
    """
    errors: list[str] = []
    for model in _get_models(context.outline):
        if not isinstance(model, CitedText | CitedNumber | CitedDate):
            continue
        source = _get_text_or_none(model.source, context.elements)
        if source is None:
            continue
        if not _is_written(model, source):
            errors.append(f"{_get_shown_value(model)} is not written in element {model.source.element_id}.")
        elif isinstance(model, CitedDate) and not is_time_written(model.value, source):
            errors.append(
                f"The time of {_get_shown_value(model)} is not written in element {model.source.element_id}: "
                "give only the date when the storyboard writes no time."
            )
        elif (
            isinstance(model, CitedDate) and (written := get_only_time_written_or_none(model.value, source)) is not None
        ):
            errors.append(
                f"{_get_shown_value(model)} gives only the date, but element {model.source.element_id} writes the "
                f"time {written:%H:%M}: give the date and that time, or cite an excerpt that holds only this date "
                "if the time belongs to something else."
            )
    return errors


def _get_discussion_request_errors(context: _Context) -> list[str]:
    """Get an error for each unit whose discussion cites text that does not ask for a discussion.

    Args:
        context: What the rules read.

    Returns:
        An error for each such unit, which asks for the element that does ask, or for the discussion to be left out.
    """
    errors: list[str] = []
    for node in get_nodes(context.outline.sections):
        if not isinstance(node, Unit) or node.discussion is None:
            continue
        text = _get_text_or_none(node.discussion, context.elements)
        if text is None or (_ASKS_FOR_DISCUSSION.search(text) and not _REFUSES_DISCUSSION.search(text)):
            continue
        errors.append(
            f"Element {node.discussion.element_id} does not ask for a discussion: cite the element that does, or "
            "leave the unit's discussion out."
        )
    return errors


def _get_uncited_option_errors(context: _Context) -> list[str]:
    """Get an error for each option marked correct that cites no element saying so.

    Args:
        context: What the rules read.

    Returns:
        The errors.
    """
    errors: list[str] = []
    for model in _get_models(context.outline):
        if isinstance(model, ProblemOption) and model.correct and model.correct_source is None:
            text = _get_text_or_none(model.text, context.elements) or model.text.element_id
            errors.append(f"Cite the element that says option {text} is correct.")
    return errors


def _is_instructed(placement: _Placement, context: _Context) -> bool:
    """Check whether a placement's node cites an instruction the outline lists.

    Args:
        placement: The placement.
        context: What the rules read.

    Returns:
        True when the node holds an instruction id the outline lists.
    """
    node = placement.node
    return node is not None and node.instruction_id in context.instruction_ids


def _get_overlapping_placements(context: _Context) -> list[tuple[str, _Placement, _Placement]]:
    """Get each pair of node placements that hold overlapping parts of one element.

    An element of a shared part may be the answer, feedback, hint or explanation of any number of nodes, so those
    placements do not overlap.

    Args:
        context: What the rules read.

    Returns:
        The id of the element with the two placements, the earlier one first. A whole element overlaps the elements
        nested in it.
    """
    placed: dict[str, list[tuple[_Span, _Placement]]] = {}
    for placement in context.placements:
        if placement.node is None:
            continue
        for element_id, span in _get_covered(placement.reference, context.elements):
            if placement.is_ordered or element_id not in context.shared_element_ids:
                placed.setdefault(element_id, []).append((span, placement))
    return [
        (element_id, first, second)
        for element_id, parts in placed.items()
        for index, (span, first) in enumerate(parts)
        for other, second in parts[index + 1 :]
        if _is_overlapping(span, other)
    ]


def _get_duplicate_errors(context: _Context) -> list[str]:
    """Get an error for each element placed twice with overlapping parts, unless a node cites an instruction.

    Args:
        context: What the rules read.

    Returns:
        An error for each element placed twice where neither node cites a listed instruction.
    """
    return [
        f"Element {element_id} is placed twice: place it once, or cite the instruction that asks for reuse."
        for element_id, first, second in _get_overlapping_placements(context)
        if not (_is_instructed(first, context) or _is_instructed(second, context))
    ]


def _get_instruction_references(element_id: str, node: OutlineNode) -> list[ElementReference]:
    """Get the references a flag about an instructed node holds: the element and the instruction.

    Args:
        element_id: The id of the element.
        node: The outline node.

    Returns:
        The element's reference, then the instruction's when the node cites one.
    """
    references = [ElementReference(element_id=element_id)]
    if node.instruction_id is not None:
        references.append(ElementReference(element_id=node.instruction_id))
    return references


def _get_instructed_duplicate_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each element placed twice only because a node cites an instruction.

    Args:
        context: What the rules read.

    Returns:
        An `ambiguous` flag for each instructed node that repeats an element, which keeps the node in the course.
    """
    flags: dict[tuple[str, str], StoryboardFlag] = {}
    for element_id, first, second in _get_overlapping_placements(context):
        for placement in (first, second):
            node = placement.node
            if node is None or not _is_instructed(placement, context) or (element_id, node.key) in flags:
                continue
            message = f"Element {element_id} is placed twice, as instruction {node.instruction_id} asks"
            references = _get_instruction_references(element_id, node)
            flags[(element_id, node.key)] = _create_flag(FlagKind.AMBIGUOUS, message, references, None, node.key)
    return list(flags.values())


def _is_out_of_chunk(placement: _Placement, context: _Context) -> bool:
    """Check whether a node places an element that is not in the chunk being checked.

    A node's answers, feedback, hints and explanations may also come from the shared parts. The course settings may
    place any element.

    Args:
        placement: The placement.
        context: What the rules read.

    Returns:
        True when the check is scoped and the node places a known element that the chunk does not allow it to place.
    """
    element_id = placement.reference.element_id
    if context.own_element_ids is None or placement.node is None or element_id not in context.elements:
        return False
    if element_id in context.own_element_ids:
        return False
    return placement.is_ordered or element_id not in context.shared_element_ids


def _get_out_of_chunk_errors(context: _Context) -> list[str]:
    """Get an error for each element a node places outside its chunk, unless the node cites an instruction.

    Args:
        context: What the rules read.

    Returns:
        An error for each element placed outside the chunk by a node that cites no listed instruction.
    """
    return [
        f"Element {placement.reference.element_id} is not in this part of the storyboard: place only its own "
        "elements, use a shared part only for answers, feedback, hints and explanations, or cite the instruction "
        "that asks for its reuse."
        for placement in context.placements
        if _is_out_of_chunk(placement, context) and not _is_instructed(placement, context)
    ]


def _get_instructed_out_of_chunk_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each element a node places outside its chunk only because the node cites an instruction.

    Args:
        context: What the rules read.

    Returns:
        An `ambiguous` flag for each instructed node and element, which keeps the node in the course.
    """
    flags: dict[tuple[str, str], StoryboardFlag] = {}
    for placement in context.placements:
        node = placement.node
        element_id = placement.reference.element_id
        if node is None or not _is_out_of_chunk(placement, context) or not _is_instructed(placement, context):
            continue
        if (element_id, node.key) in flags:
            continue
        message = (
            f"Element {element_id} is placed outside its part of the storyboard, "
            f"as instruction {node.instruction_id} asks"
        )
        references = _get_instruction_references(element_id, node)
        flags[(element_id, node.key)] = _create_flag(FlagKind.AMBIGUOUS, message, references, None, node.key)
    return list(flags.values())


def _get_accounted_parts(context: _Context) -> tuple[set[str], dict[str, list[tuple[int, int]]]]:
    """Get what the outline places, cites, reads as instructions or names in a flag.

    Args:
        context: What the rules read.

    Returns:
        The ids of the elements accounted for whole, and for each element accounted for only through excerpts the
        offsets of those excerpts.
    """
    references = [placement.reference for placement in context.placements]
    references += _get_cited_sources(context.outline)
    references += [reference for flag in context.outline.flags for reference in flag.references]
    references += [ElementReference(element_id=i) for i in _get_instruction_element_ids(context.outline)]
    whole: set[str] = set()
    parts: dict[str, list[tuple[int, int]]] = {}
    for reference in references:
        for element_id, span in _get_covered(reference, context.elements):
            if span is None:
                whole.add(element_id)
            else:
                parts.setdefault(element_id, []).append(span)
    return whole, {element_id: spans for element_id, spans in parts.items() if element_id not in whole}


def _get_left_out_texts(text: str, spans: list[tuple[int, int]]) -> list[str]:
    """Get the stretches of a text that no span covers, leaving out those with no letter or digit, such as a comma.

    Args:
        text: The element's text.
        spans: The offsets of the parts that are accounted for.

    Returns:
        The stretches outside every span that hold a word or a number, without surrounding whitespace, in order.
    """
    left: list[str] = []
    position = 0
    for start, end in sorted(spans):
        if start > position:
            left.append(text[position:start])
        position = max(position, end)
    left.append(text[position:])
    return [stretch.strip() for stretch in left if any(character.isalnum() for character in stretch)]


def _has_content(element: StoryboardElement) -> bool:
    """Check whether an element holds text or media that the course must account for.

    Args:
        element: The element.

    Returns:
        True for an image, a video link, or an element holding text, or holding such an element.
    """
    if element.kind in {ElementKind.IMAGE, ElementKind.VIDEO_LINK} or element.text.strip():
        return True
    return any(_has_content(child) for child in element.children)


def _get_unaccounted_ids(element: StoryboardElement, accounted: set[str]) -> list[str]:
    """Get the ids of the elements, in an element and what is nested in it, that nothing accounts for.

    An element holding other elements is covered when it, or all of what it holds, is accounted for; when none of
    what it holds is, the element itself is the one reported.

    Args:
        element: The element.
        accounted: The ids of the elements something accounts for.

    Returns:
        The ids to report.
    """
    if not _has_content(element) or element.id in accounted:
        return []
    nested = get_self_and_descendants(element)[1:]
    if not any(part.id in accounted for part in nested):
        return [element.id]
    return [missing for child in element.children for missing in _get_unaccounted_ids(child, accounted)]


def _is_own_element(element_id: str, context: _Context) -> bool:
    """Check whether the check judges an element: every element when it is not scoped, else the chunk's own.

    Args:
        element_id: The id of the element.
        context: What the rules read.

    Returns:
        True when the check is not scoped, or the chunk holds the element.
    """
    return context.own_element_ids is None or element_id in context.own_element_ids


def _get_coverage_errors(context: _Context) -> list[str]:
    """Get an error for each element, or part of one, that nothing places, cites, reads as an instruction or flags.

    Text that an element's excerpts leave out must be accounted for too. A scoped check judges only the chunk's own
    elements.

    Args:
        context: What the rules read.

    Returns:
        An error for each element, or part of an element, that nothing accounts for.
    """
    whole, parts = _get_accounted_parts(context)
    accounted = whole | set(parts)
    errors: list[str] = []
    for element in context.checked_elements:
        for element_id in _get_unaccounted_ids(element, accounted):
            errors.append(f"Element {element_id} is not placed, read as an instruction, or flagged.")
    for element_id, spans in parts.items():
        if not _is_own_element(element_id, context):
            continue
        for text in _get_left_out_texts(context.elements[element_id].text, spans):
            errors.append(f"Part '{text}' of element {element_id} is not placed, read as an instruction, or flagged.")
    return errors


def _get_placed_spans(context: _Context) -> dict[str, list[_Span]]:
    """Get, for each placed element, the part of it each placement holds.

    Args:
        context: What the rules read.

    Returns:
        The spans by element id.
    """
    placed: dict[str, list[_Span]] = {}
    for placement in context.placements:
        for element_id, span in _get_covered(placement.reference, context.elements):
            placed.setdefault(element_id, []).append(span)
    return placed


def _get_run_ranges(element: StoryboardElement) -> list[tuple[TextRun, int, int]]:
    """Get each run of an element with its offsets in the element's text.

    Args:
        element: The element.

    Returns:
        Each run with its start and end offsets.
    """
    ranges: list[tuple[TextRun, int, int]] = []
    position = 0
    for run in element.runs:
        ranges.append((run, position, position + len(run.text)))
        position += len(run.text)
    return ranges


@dataclass(frozen=True)
class _LinkRange:
    """One link of an element, which may be written over several styled runs.

    Attributes:
        text: The words of the link.
        link: The address the words point to.
        start: The offset in the element's text where the link starts.
        end: The offset where the link ends.
    """

    text: str
    link: str
    start: int
    end: int


def _get_link_ranges(element: StoryboardElement) -> list[_LinkRange]:
    """Get the links of an element, joining the adjacent runs that share an address and skipping blank ones.

    Args:
        element: The element.

    Returns:
        The links in reading order.
    """
    links: list[_LinkRange] = []
    for run, start, end in _get_run_ranges(element):
        if run.link is None:
            continue
        if links and links[-1].link == run.link and links[-1].end == start:
            links[-1] = replace(links[-1], text=links[-1].text + run.text, end=end)
        else:
            links.append(_LinkRange(run.text, run.link, start, end))
    return [link for link in links if link.text.strip()]


def _get_dropped_link_errors(context: _Context) -> list[str]:
    """Get an error for each link of an element placed only through excerpts that no excerpt keeps.

    A scoped check judges only the chunk's own elements.

    Args:
        context: What the rules read.

    Returns:
        The errors.
    """
    errors: list[str] = []
    for element_id, spans in _get_placed_spans(context).items():
        if not _is_own_element(element_id, context):
            continue
        for run, start, end in _get_run_ranges(context.elements[element_id]):
            if run.link is not None and run.text.strip() and not any(_is_overlapping((start, end), s) for s in spans):
                errors.append(f"The link '{run.text}' of element {element_id} is left out.")
    return errors


def _get_unstorable_source_errors(context: _Context) -> list[str]:
    """Get an error for each cited source whose text holds a character the LMS cannot store.

    Args:
        context: What the rules read.

    Returns:
        An error for each cited source whose text holds a character an XML document cannot store.
    """
    errors: list[str] = []
    for source in _get_cited_sources(context.outline):
        for element_id, span in _get_covered(source, context.elements):
            text = context.elements[element_id].text
            part = text if span is None else text[span[0] : span[1]]
            if not is_storable_run_text(part):
                errors.append(f"Element {element_id} holds a character the LMS cannot store: cite another element.")
    return errors


def _get_container_kind_or_none(node: OutlineNode) -> str | None:
    """Get the name of a section, subsection or unit, or None for any other node.

    Args:
        node: The outline node.

    Returns:
        `section`, `subsection` or `unit`, or None for a component.
    """
    if isinstance(node, Section):
        return "section"
    if isinstance(node, Subsection):
        return "subsection"
    return "unit" if isinstance(node, Unit) else None


def _get_left_out_container_errors(context: _Context) -> list[str]:
    """Get an error for each flag that leaves a section, subsection or unit out of the course.

    Args:
        context: What the rules read.

    Returns:
        An error for each flag whose `node_key` names a section, subsection or unit.
    """
    nodes = {node.key: node for node in get_nodes(context.outline.sections)}
    errors: list[str] = []
    for flag in context.outline.flags:
        node = nodes.get(flag.node_key) if flag.node_key is not None else None
        kind = None if node is None else _get_container_kind_or_none(node)
        if node is not None and kind is not None:
            errors.append(
                f"Flag '{flag.message}' leaves out {kind} {node.key}: a section, subsection or unit is never left "
                "out. Name it in kept_node_key and build it empty or with what the storyboard gives."
            )
    return errors


def _get_order_key(placement: _Placement, context: _Context) -> tuple[int, int, int] | None:
    """Get where a placement sits in reading order.

    Args:
        placement: The placement.
        context: What the rules read.

    Returns:
        The document's rank, the element's index in the document and the offset of the excerpt (0 for a whole
        element), or None when the element does not exist, the excerpt is not in it or the chunk does not hold it.
    """
    covered = _get_covered(placement.reference, context.elements)
    if not covered or placement.reference.element_id not in context.positions or _is_out_of_chunk(placement, context):
        return None
    span = covered[0][1]
    rank, index = context.positions[placement.reference.element_id]
    return rank, index, 0 if span is None else span[0]


def _get_first_out_of_order_element_id_or_none(
    node: OutlineNode, furthest: tuple[int, int, int] | None, context: _Context
) -> str | None:
    """Get the first element a node places before the furthest point of the storyboards reached so far.

    Args:
        node: The node to check.
        furthest: The furthest point reached by the nodes ahead of it, or None for the first node.
        context: What the rules read.

    Returns:
        The id of the first element whose ordered placement goes back past the furthest point, or past an earlier
        placement of the node itself; None when the node keeps the order.
    """
    for placement in context.placements:
        key = _get_order_key(placement, context) if placement.node is node and placement.is_ordered else None
        if key is None:
            continue
        if furthest is not None and key < furthest:
            return placement.reference.element_id
        furthest = key
    return None


def _get_furthest_key(
    node: OutlineNode, furthest: tuple[int, int, int] | None, context: _Context
) -> tuple[int, int, int] | None:
    """Get the furthest point in the storyboards reached once a node's ordered placements are read.

    Args:
        node: The outline node.
        furthest: The furthest point reached so far, or None before the first node.
        context: What the rules read.

    Returns:
        The furthest key, or None when nothing has been placed.
    """
    keys = [
        key
        for placement in context.placements
        if placement.node is node and placement.is_ordered
        if (key := _get_order_key(placement, context)) is not None
    ]
    return max([*keys, *([furthest] if furthest is not None else [])], default=None)


def _get_out_of_order_nodes(context: _Context) -> list[tuple[OutlineNode, str]]:
    """Get each node that places anything earlier in the storyboards than what came before it.

    Every ordered placement is compared, inside a node and across nodes, with the furthest point reached so far.
    A problem's feedback, answers, hints and explanation are exempt, because an answer key can come later. A node
    that cites an instruction the outline lists does not move the furthest point.

    Args:
        context: What the rules read.

    Returns:
        Each node out of order with the id of the first element it places too early.
    """
    found: list[tuple[OutlineNode, str]] = []
    furthest: tuple[int, int, int] | None = None
    for node in get_nodes(context.outline.sections):
        element_id = _get_first_out_of_order_element_id_or_none(node, furthest, context)
        if element_id is not None:
            found.append((node, element_id))
        if node.instruction_id not in context.instruction_ids:
            furthest = _get_furthest_key(node, furthest, context)
    return found


def _get_out_of_order_errors(context: _Context) -> list[str]:
    """Get an error for each node that is out of storyboard order and cites no instruction the outline lists.

    Args:
        context: What the rules read.

    Returns:
        An error for each such node.
    """
    return [
        f"Node {node.key} places element {element_id} before content placed earlier: "
        "keep the storyboard's order, or cite the instruction that asks for it."
        for node, element_id in _get_out_of_order_nodes(context)
        if node.instruction_id not in context.instruction_ids
    ]


def _get_instructed_out_of_order_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each node that is out of storyboard order because an instruction asks for it.

    Args:
        context: What the rules read.

    Returns:
        An `ambiguous` flag for each such node, which keeps the node in the course.
    """
    flags: list[StoryboardFlag] = []
    for node, _ in _get_out_of_order_nodes(context):
        if node.instruction_id in context.instruction_ids:
            message = f"Placed out of storyboard order, as instruction {node.instruction_id} asks"
            references = [*_get_node_references(node)[:1], ElementReference(element_id=str(node.instruction_id))]
            flags.append(_create_flag(FlagKind.AMBIGUOUS, message, references, None, node.key))
    return flags


def _holds_image(reference: ElementReference, elements: Mapping[str, StoryboardElement]) -> bool:
    """Check whether the element a reference names is, or holds, an image.

    Args:
        reference: The reference.
        elements: The elements by id.

    Returns:
        True when the element is an image or holds one.
    """
    element = elements.get(reference.element_id)
    if element is None or reference.excerpt is not None:
        return False
    return any(part.kind == ElementKind.IMAGE for part in get_self_and_descendants(element))


def _get_problem_flags(
    component: ProblemComponent, context: _Context, left_out: frozenset[str]
) -> list[StoryboardFlag]:
    """Get the flags for what a problem lacks or what the writer cannot create for it.

    Args:
        component: The outline component.
        context: What the rules read.
        left_out: The keys of the components another flag leaves out of the course.

    Returns:
        A flag that leaves the component out for an unsupported kind and for drag and drop images. Otherwise the
        flags for a missing answer, for an open response with no file types and for a problem the writer cannot grade,
        which keep the component and are not raised for a component another flag leaves out.
    """
    problem, key = component.problem, component.key
    if problem.kind not in context.writer.problem_kinds:
        message = (
            f"The LMS '{context.outline.writer}' cannot create {problem.kind.value} problems: Sparkth leaves out {key}."
        )
        return [_create_flag(FlagKind.UNSUPPORTED, message, problem.stem, node_key=key)]
    flags: list[StoryboardFlag] = []
    if key not in left_out:
        flags.extend(_get_unanswered_select_flags(component))
        flags.extend(_get_open_response_flags(component))
        flags.extend(
            _get_ungradable_problem_flags(component, context) or _get_unanswered_input_flags(component, context)
        )
    images = [reference for reference in _get_problem_references(problem) if _holds_image(reference, context.elements)]
    if problem.kind == ProblemKind.DRAG_AND_DROP and images:
        message = f"Images in the drag and drop problem {key} are not supported yet: Sparkth leaves it out."
        flags.append(_create_flag(FlagKind.UNSUPPORTED, message, images, node_key=key))
    return flags


def _get_open_response_flags(component: ProblemComponent) -> list[StoryboardFlag]:
    """Get the flag for an open response that takes a file upload and names no file types.

    Args:
        component: The outline component.

    Returns:
        The flag, which keeps the component; nothing when the problem is not an open response, takes no file upload or
        names file types.
    """
    spec, key = component.problem.open_response, component.key
    if spec is None or spec.file_upload_response is None or spec.file_types:
        return []
    message = f"The open response {key} names no file types: Studio allows PDF and image files until you set the types."
    return [_create_flag(FlagKind.MISSING, message, component.problem.stem, kept_node_key=key)]


def _get_unanswered_select_flags(component: ProblemComponent) -> list[StoryboardFlag]:
    """Get the flag for a select problem with no correct option.

    Args:
        component: The outline component.

    Returns:
        The flag, which keeps the component; nothing when an option is correct or the problem is not a select problem.
    """
    problem, key = component.problem, component.key
    if problem.kind not in _SELECT_KINDS or any(option.correct for option in problem.options):
        return []
    message = (
        f"The problem {key} has no correct option that the storyboard makes clear: "
        "Sparkth builds it with none marked; mark the answer in Studio."
    )
    return [_create_flag(FlagKind.MISSING, message, problem.stem, kept_node_key=key)]


def _get_unanswered_input_flags(component: ProblemComponent, context: _Context) -> list[StoryboardFlag]:
    """Get the flag for an input problem with no answer, which names the settings the text build drops.

    Args:
        component: The outline component.
        context: What the rules read.

    Returns:
        The flag, which keeps the component; nothing when the problem has an answer or is not an input problem.
    """
    spec, key = component.problem, component.key
    if spec.kind not in _INPUT_KINDS or spec.answers:
        return []
    message = f"The problem {key} has no answer in the storyboard: Sparkth builds its question as text"
    problem = _get_resolved_problem_or_none(component, context)
    parts = [] if problem is None else _get_lost_parts(problem)
    if not parts:
        return [_create_flag(FlagKind.MISSING, f"{message}; add the answer in Studio.", spec.stem, kept_node_key=key)]
    lost = _get_lost_names(parts)
    shown = _get_lost_values(parts)
    message = f"{message} without its {lost}; add the answer and set them in Studio: {shown}."
    return [_create_flag(FlagKind.MISSING, message, [*spec.stem, *_get_lost_references(spec)], kept_node_key=key)]


def _get_lost_parts(problem: ResolvedProblem) -> list[tuple[str, str | None]]:
    """Get each part of a problem that a text build drops, with how the author reads its value.

    Args:
        problem: The resolved problem.

    Returns:
        The name of each part the problem sets, with its quoted value, or None for the name alone.
    """
    parts: list[tuple[str, str | None]] = []
    if problem.answers:
        parts.append(("answers", ", ".join(f"'{answer.text}'" for answer in problem.answers)))
    if problem.tolerance is not None:
        parts.append(("tolerance", f"tolerance '{problem.tolerance}'"))
    if problem.weight is not None:
        parts.append(("weight", f"weight {problem.weight.value:g}"))
    if problem.attempts is not None:
        parts.append(("attempts", f"attempts {problem.attempts.value:g}"))
    if problem.show_answer is not None:
        parts.append(("show-answer setting", f"show answer {problem.show_answer.value}"))
    return parts


def _get_lost_references(spec: ProblemSpec) -> list[ElementReference]:
    """Get the references of every part of a problem that a text build drops.

    Args:
        spec: The problem.

    Returns:
        The answers' elements, then the tolerance's, weight's, attempts' and show-answer rule's, each reference once.
    """
    references = [answer.text for answer in spec.answers]
    cited = [spec.tolerance, spec.weight, spec.attempts, spec.show_answer]
    references += [part.source for part in cited if part is not None]
    once: dict[tuple[str, str | None], ElementReference] = {}
    for reference in references:
        once.setdefault((reference.element_id, reference.excerpt), reference)
    return list(once.values())


def _get_lost_names(parts: list[tuple[str, str | None]]) -> str:
    """Get the names of the parts a text build drops, as one phrase.

    Args:
        parts: The parts, each with its name and the quoted value.

    Returns:
        The names joined with commas and a final "and".
    """
    names = [name for name, _ in parts]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _get_lost_values(parts: list[tuple[str, str | None]]) -> str:
    """Get the quoted values of the parts a text build drops, as the author reads them.

    Args:
        parts: The parts, each with its name and the quoted value.

    Returns:
        The values joined with commas, leaving out a part that has none.
    """
    return ", ".join(value for _, value in parts if value is not None)


def _get_resolved_problem_or_none(component: ProblemComponent, context: _Context) -> ResolvedProblem | None:
    """Get a problem component as the course writer reads it, with its text from the storyboard.

    Args:
        component: The outline component.
        context: What the rules read.

    Returns:
        The resolved problem, or None when it cannot be read.
    """
    try:
        return create_resolved_problem(component.problem, context.elements)
    except ValueError as err:
        # An unknown element, a bad excerpt or text the LMS cannot store has its own rule.
        logger.warning("Fidelity check: problem %s cannot be read to resolve its text: %s", component.key, err)
        return None


def _get_ungradable_problem_flags(component: ProblemComponent, context: _Context) -> list[StoryboardFlag]:
    """Get the flag for a problem the course writer cannot grade, which it builds as text without its answers.

    The course writer says why. A problem with no answer and no tolerance is flagged for its missing answer instead,
    because nothing else is lost.

    Args:
        component: The outline component.
        context: What the rules read.

    Returns:
        The flag, which quotes the reason and every part the text build drops; nothing when the writer can grade it.
    """
    problem = _get_resolved_problem_or_none(component, context)
    if problem is None:
        return []
    reason = context.writer.get_ungradable_reason_or_none(problem)
    if reason is None or not (problem.answers or problem.tolerance is not None):
        return []
    parts = _get_lost_parts(problem)
    lost = _get_lost_names(parts)
    shown = _get_lost_values(parts)
    message = (
        f"The problem {component.key} cannot be graded: {reason}. "
        f"Sparkth builds its question as text without its {lost}; add them in Studio: {shown}."
    )
    return [
        _create_flag(FlagKind.AMBIGUOUS, message, _get_lost_references(component.problem), kept_node_key=component.key)
    ]


def _get_left_out_keys_apart_from_problems(context: _Context) -> frozenset[str]:
    """Get the keys of the components that the agent's flags and the check's other flags leave out of the course.

    Args:
        context: What the rules read.

    Returns:
        The keys named by a `node_key`, apart from those of the problem flags.
    """
    flags = [*context.outline.flags, *_get_unstorable_text_flags(context)]
    return frozenset(flag.node_key for flag in flags if flag.node_key is not None)


def _get_all_problem_flags(context: _Context) -> list[StoryboardFlag]:
    """Get the flags for each problem component that needs the author.

    Args:
        context: What the rules read.

    Returns:
        The flags of every problem component.
    """
    left_out = _get_left_out_keys_apart_from_problems(context)
    flags: list[StoryboardFlag] = []
    for node in get_nodes(context.outline.sections):
        if isinstance(node, ProblemComponent):
            flags.extend(_get_problem_flags(node, context, left_out))
    return flags


def _get_select_components(context: _Context) -> list[ProblemComponent]:
    """Get each select problem component that the course keeps.

    Args:
        context: What the rules read.

    Returns:
        The select problem components no flag leaves out, in outline order.
    """
    left_out = _get_left_out_keys(context)
    return [
        node
        for node in get_nodes(context.outline.sections)
        if isinstance(node, ProblemComponent) and node.key not in left_out and node.problem.kind in _SELECT_KINDS
    ]


def _is_answer_marked_by_tick(options: Sequence[ProblemOption], context: _Context) -> bool:
    """Check whether a tick on some of the choices, read on each whole choice, marks the answer.

    Args:
        options: The choices of a select problem.
        context: What the rules read.

    Returns:
        True when some choices are ticked and not all; a tick that every choice has marks nothing.

    Raises:
        ValueError: A choice's element is unknown.
    """
    whole = [
        option.model_copy(update={"text": ElementReference(element_id=option.text.element_id)}) for option in options
    ]
    return bool(get_answer_tick_indexes(whole, context.elements))


def _get_formatting_answer_error_or_none(component: ProblemComponent, context: _Context) -> str | None:
    """Get the error for a select problem whose correct choices its formatting does not single out.

    - A ticked choice placed as an excerpt that leaves out its tick must be placed whole, whoever the answer is cited
      from.
    - The correct choices are checked when one of them cites its own text as the source.
    - They must share a mark that no other choice has.
    - Formatting that singles out one choice gives a single select problem, unless the stem asks for every correct
      choice.
    - A stem that asks for one choice with several singled out is a contradiction.

    Args:
        component: The select problem component.
        context: What the rules read.

    Returns:
        The error; None when the problem takes no answer from formatting, its choices cannot be read, or it is fine.
    """
    options, key = component.problem.options, component.key
    try:
        leaving_out_tick = get_choice_indexes_leaving_out_tick(options, context.elements)
        if leaving_out_tick:
            removed = ", and Sparkth removes the tick" if _is_answer_marked_by_tick(options, context) else ""
            return (
                f"Choice {leaving_out_tick[0] + 1} of problem {key} leaves out its tick: place the ticked choice "
                f"whole, with its tick{removed}."
            )
        formatted = [option for option in options if is_answer_from_formatting(option, context.elements)]
        if not formatted:
            return None
        if len(formatted) < sum(option.correct for option in options):
            return (
                f"The correct choices of problem {key} are cited from their own formatting and from other text: "
                "cite the formatting of every correct choice, or the text that says which are correct."
            )
        if not get_marks_singling_out_answers(options, context.elements):
            return (
                f"The formatting of problem {key} does not single out the choices marked correct: "
                "mark no choice correct, and Sparkth flags it. If text says which choice is correct, cite that text "
                "instead."
            )
        stated_kind = get_stem_kind_or_none(component.problem.stem, context.elements)
    except ValueError as err:
        # An unknown element or a bad excerpt has its own rule.
        logger.warning("Fidelity check: problem %s cannot be read for answer marks: %s", key, err)
        return None
    if stated_kind == ProblemKind.SINGLE_SELECT and len(formatted) > 1:
        return (
            f"The stem of problem {key} asks for one choice but the formatting singles out several: build it as a "
            "single select problem with no choice marked correct, and Sparkth flags it."
        )
    if component.problem.kind == ProblemKind.MULTIPLE_SELECT and len(formatted) == 1 and stated_kind is None:
        return f"Formatting singles out one choice of problem {key}: build it as a single select problem."
    return None


def _get_formatting_answer_errors(context: _Context) -> list[str]:
    """Get an error for each select problem whose correct choices its formatting does not single out.

    Args:
        context: What the rules read.

    Returns:
        The errors, which ask the agent to mark no choice correct or to cite text.
    """
    errors = (_get_formatting_answer_error_or_none(component, context) for component in _get_select_components(context))
    return [error for error in errors if error is not None]


def _get_stem_kind_error_or_none(component: ProblemComponent, context: _Context) -> str | None:
    """Get the error for a select problem whose kind is not the one its stem asks for.

    Args:
        component: The select problem component.
        context: What the rules read.

    Returns:
        The error; None when the stem says nothing about how many choices to pick, its text cannot be read, or the
        problem is of the kind it asks for.
    """
    key, kind = component.key, component.problem.kind
    try:
        stated_kind = get_stem_kind_or_none(component.problem.stem, context.elements)
    except ValueError as err:
        # An unknown element or a bad excerpt has its own rule.
        logger.warning("Fidelity check: the stem of problem %s cannot be read for its kind: %s", key, err)
        return None
    if stated_kind == ProblemKind.MULTIPLE_SELECT and kind != ProblemKind.MULTIPLE_SELECT:
        return f"The stem of problem {key} asks for all the correct choices: build it as a multiple select problem."
    if stated_kind == ProblemKind.SINGLE_SELECT and kind == ProblemKind.MULTIPLE_SELECT:
        return f"The stem of problem {key} asks for one choice: build it as a single select problem."
    return None


def _get_stem_kind_errors(context: _Context) -> list[str]:
    """Get an error for each select problem whose kind is not the one its stem asks for.

    Args:
        context: What the rules read.

    Returns:
        The errors, which ask the agent to build the problem as the kind the stem names.
    """
    errors = (_get_stem_kind_error_or_none(component, context) for component in _get_select_components(context))
    return [error for error in errors if error is not None]


def _get_choice_names(component: ProblemComponent, indexes: Sequence[int], context: _Context) -> list[str]:
    """Get the text of some choices as learners see it, quoted.

    Args:
        component: The select problem component.
        indexes: The positions of the choices.
        context: What the rules read.

    Returns:
        The quoted text of each choice, without its tick.
    """
    names = []
    for index in indexes:
        text = get_element_without_tick(component.problem.options[index].text, context.elements, "choice")
        names.append(f'"{get_normalised_text(text.text)}"')
    return names


def _get_answer_tick_flag_or_none(component: ProblemComponent, context: _Context) -> StoryboardFlag | None:
    """Get the flag for a select problem whose choices lose the tick that marks the answer.

    Args:
        component: The select problem component.
        context: What the rules read.

    Returns:
        The flag, which keeps the component; None when no tick marks an answer or the choices cannot be read.
    """
    options, key = component.problem.options, component.key
    try:
        indexes = get_answer_tick_indexes(options, context.elements)
        names = _get_choice_names(component, indexes, context)
    except ValueError as err:
        # An unknown element or a bad excerpt has its own rule.
        logger.warning("Fidelity check: problem %s cannot be read for answer ticks: %s", key, err)
        return None
    if not indexes:
        return None
    many = len(indexes) > 1
    shown = f"{', '.join(names[:-1])} and {names[-1]}" if many else names[0]
    message = (
        f"Sparkth removed the tick that marks the {'choices' if many else 'choice'} {shown} as correct in the "
        f"storyboard from problem {key}: the {'choices are' if many else 'choice is'} built without it."
    )
    references = [options[index].text for index in indexes]
    return _create_flag(FlagKind.UNSUPPORTED, message, references, kept_node_key=key)


def _get_answer_tick_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each select problem whose choices lose the tick that marks the answer.

    Args:
        context: What the rules read.

    Returns:
        The flags, one for each kept select problem whose answer a tick marks.
    """
    flags = (_get_answer_tick_flag_or_none(component, context) for component in _get_select_components(context))
    return [flag for flag in flags if flag is not None]


def _get_open_response_dated_values(spec: OpenResponseSpec) -> list[tuple[CitedDate | None, time]]:
    """Get each date of an open response with the time Sparkth sets when it is written without one.

    Args:
        spec: The open response.

    Returns:
        The submission dates, then the start and due date of each assessment step, each with its time of day.
    """
    dated = [(spec.submission_start, START_OF_DAY), (spec.submission_due, END_OF_DAY)]
    for step in spec.steps:
        dated.extend([(step.start, START_OF_DAY), (step.due, END_OF_DAY)])
    return dated


@dataclass(frozen=True)
class _LongLabel:
    """The label of a rubric criterion or option that is longer than ORA accepts.

    Attributes:
        name: Where the label is, such as `criterion 1` or `option 2 of criterion 1`.
        reference: The reference to the label.
        text: The label's text.
        detail: What the course holds the full text as once the label is cut: `prompt` or `explanation`.
    """

    name: str
    reference: ElementReference
    text: str
    detail: str


def _get_long_labels(component: ProblemComponent, context: _Context) -> list[_LongLabel]:
    """Get the labels of an open response's criteria and options that are longer than ORA accepts.

    Args:
        component: The open response component.
        context: What the rules read.

    Returns:
        The labels, criteria and their options in order; nothing for a label that cannot be read.
    """
    spec = component.problem.open_response
    parts: list[tuple[str, ElementReference, str]] = []
    for number, criterion in enumerate([] if spec is None else spec.criteria, start=1):
        parts.append((f"criterion {number}", criterion.label, "prompt"))
        parts.extend(
            (f"option {index} of criterion {number}", option.label, "explanation")
            for index, option in enumerate(criterion.options, start=1)
        )
    texts = [
        (name, reference, _get_text_or_none(reference, context.elements), detail) for name, reference, detail in parts
    ]
    return [
        _LongLabel(name, reference, text, detail)
        for name, reference, text, detail in texts
        if text is not None and len(text) > MAX_RUBRIC_LABEL_LENGTH
    ]


def _get_open_response_components(context: _Context) -> list[ProblemComponent]:
    """Get each open response component that the course keeps.

    Args:
        context: What the rules read.

    Returns:
        The open response components no flag leaves out, in outline order.
    """
    left_out = _get_left_out_keys(context)
    return [
        node
        for node in get_nodes(context.outline.sections)
        if isinstance(node, ProblemComponent)
        and node.key not in left_out
        and node.problem.kind == ProblemKind.OPEN_RESPONSE
    ]


def _is_flagged_by_agent(label: _LongLabel, component: ProblemComponent, context: _Context) -> bool:
    """Check whether the agent flagged a label as having no short form in the storyboard.

    Args:
        label: The label.
        component: The open response component.
        context: What the rules read.

    Returns:
        True when a `missing` flag keeps the component and names the label's element.
    """
    return any(
        flag.kind == FlagKind.MISSING
        and flag.kept_node_key == component.key
        and any(r.element_id == label.reference.element_id for r in flag.references)
        for flag in context.outline.flags
    )


def _get_long_label_errors(context: _Context) -> list[str]:
    """Get an error for each rubric label over the length ORA accepts that the agent did not flag.

    Args:
        context: What the rules read.

    Returns:
        The errors, which ask for a short label from the storyboard, or a missing flag when it has none.
    """
    errors: list[str] = []
    for component in _get_open_response_components(context):
        key = component.key
        for label in _get_long_labels(component, context):
            if _is_flagged_by_agent(label, component, context):
                continue
            errors.append(
                f"The label of {label.name} of the open response {key} has {len(label.text)} characters, but ORA "
                f"allows {MAX_RUBRIC_LABEL_LENGTH}: cite a short label the storyboard writes for it, such as a "
                f"heading or a name, and place the long text as its {label.detail}. When the storyboard has no short "
                f"form, flag it as missing with kept_node_key {key} and the label's element in references: Sparkth "
                f"cuts the label and keeps the long text as its {label.detail}."
            )
    return errors


def _get_blank_prompt_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each rubric criterion whose storyboard gives no prompt, which Sparkth fills with its label.

    A criterion whose label is over the length ORA accepts is left to the flag for the cut label, because the full
    label is already its prompt.

    Args:
        context: What the rules read.

    Returns:
        The flags, which keep the component and reference the label's element.
    """
    flags: list[StoryboardFlag] = []
    for component in _get_open_response_components(context):
        spec = component.problem.open_response
        for number, criterion in enumerate([] if spec is None else spec.criteria, start=1):
            label = _get_text_or_none(criterion.label, context.elements)
            prompts = [_get_text_or_none(reference, context.elements) for reference in criterion.prompt]
            if label is None or len(label) > MAX_RUBRIC_LABEL_LENGTH or None in prompts:
                continue
            if any(prompt and prompt.strip() for prompt in prompts):
                continue
            message = (
                f"Criterion {number} of the open response {component.key} has no prompt in the storyboard, and ORA "
                f"needs one: Sparkth uses its label {label!r} as the prompt."
            )
            flags.append(_create_flag(FlagKind.UNSUPPORTED, message, [criterion.label], kept_node_key=component.key))
    return flags


def _get_cited_dates(spec: OpenResponseSpec) -> list[CitedDate]:
    """Get the dates an open response cites: its submission dates, then the start and due of each step.

    Args:
        spec: The open response.

    Returns:
        The dates that are set.
    """
    dates = [spec.submission_start, spec.submission_due]
    for step in spec.steps:
        dates.extend([step.start, step.due])
    return [date for date in dates if date is not None]


def _is_element_flagged(element_id: str, context: _Context) -> bool:
    """Check whether a flag of the outline names an element in its references.

    Args:
        element_id: The element's id.
        context: What the rules read.

    Returns:
        True when some flag references the element, whole or in part.
    """
    return any(reference.element_id == element_id for flag in context.outline.flags for reference in flag.references)


def _get_unset_step_date_errors(context: _Context) -> list[str]:
    """Get an error for each assessment step whose source writes a date that nothing carries or flags.

    A date is carried when the open response cites it as a start or due from the step's source element. A staff step
    has no dates, so a deadline its source writes must be flagged.

    Args:
        context: What the rules read.

    Returns:
        The errors, which ask for the date to be cited or flagged as review later.
    """
    errors: list[str] = []
    for component in _get_open_response_components(context):
        spec = component.problem.open_response
        if spec is None:
            continue
        cited_from = [date.source.element_id for date in _get_cited_dates(spec)]
        for step in spec.steps:
            element_id = step.source.element_id
            text = _get_text_or_none(step.source, context.elements)
            if text is None or count_dates_written(text) <= cited_from.count(element_id):
                continue
            if _is_element_flagged(element_id, context):
                continue
            errors.append(
                f"Element {element_id} writes a date for the {step.kind.value} step of {component.key}: cite it as "
                "the step's start or due, or flag it as review later when ORA has no such date (a staff step)."
            )
    return errors


def _get_long_label_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each rubric label over the length ORA accepts, which Sparkth cuts.

    Args:
        context: What the rules read.

    Returns:
        The flags, which keep the component and quote the full label; none for a label the agent flagged as missing.
    """
    flags: list[StoryboardFlag] = []
    for component in _get_open_response_components(context):
        for label in _get_long_labels(component, context):
            if _is_flagged_by_agent(label, component, context):
                continue
            message = (
                f"Sparkth cut the label of {label.name} of the open response {component.key} to "
                f"{MAX_RUBRIC_LABEL_LENGTH} characters, as ORA allows no more: the full label is its {label.detail}: "
                f"{label.text!r}."
            )
            flags.append(_create_flag(FlagKind.UNSUPPORTED, message, [label.reference], kept_node_key=component.key))
    return flags


def _get_dated_values(outline: CourseOutline, left_out: frozenset[str]) -> list[tuple[CitedDate, time]]:
    """Get each cited date of an outline with the time Sparkth sets when it is written without one.

    Args:
        outline: The outline.
        left_out: The keys of the components the course leaves out, whose dates are never written.

    Returns:
        The dates of the course settings, then of the sections, subsections and kept open responses, each with its
        time of day.
    """
    settings = outline.settings
    dated = [
        (settings.start, START_OF_DAY),
        (settings.end, END_OF_DAY),
        (settings.enrollment_start, START_OF_DAY),
        (settings.enrollment_end, END_OF_DAY),
    ]
    for node in get_nodes(outline.sections):
        if isinstance(node, Section | Subsection):
            dated.append((node.start, START_OF_DAY))
        if isinstance(node, Subsection):
            dated.append((node.due, END_OF_DAY))
        if isinstance(node, ProblemComponent) and node.key not in left_out and node.problem.open_response is not None:
            dated.extend(_get_open_response_dated_values(node.problem.open_response))
    return [(cited, time_of_day) for cited, time_of_day in dated if cited is not None]


def _get_shown_moment(moment: datetime, time_zone: ZoneInfo) -> str:
    """Get a moment as the author reads it in their time zone, such as `6 Jul 2026 23:59`.

    Args:
        moment: The moment.
        time_zone: The author's time zone.

    Returns:
        The day, month, year, hour and minute in the author's zone.
    """
    # Through UTC, so a time in the hour a clock skips shows the time it is set at.
    local = moment.astimezone(timezone.utc).astimezone(time_zone)
    return f"{local.day} {local:%b %Y %H:%M}"


def _get_naive_date_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each date written without a time zone, or without a time.

    The flag shows the value Sparkth sets, in the author's time zone, when the outline has a known one.

    Args:
        context: What the rules read.

    Returns:
        An `ambiguous` flag for each such date, which leaves nothing out.
    """
    time_zone = get_time_zone_or_none(context.outline.author_time_zone)
    flags: list[StoryboardFlag] = []
    for cited, time_of_day in _get_dated_values(context.outline, _get_left_out_keys(context)):
        has_time = isinstance(cited.value, datetime)
        if isinstance(cited.value, datetime) and cited.value.tzinfo is not None:
            continue
        missing = "a time zone" if has_time else "a time or a time zone"
        moment = get_zoned_date_or_none(cited.value, time_of_day, time_zone)
        setting = "" if moment is None or time_zone is None else f", set as {_get_shown_moment(moment, time_zone)}"
        zone = "" if time_zone is None else f", {time_zone.key} time"
        text = _get_text_or_none(cited.source, context.elements) or cited.source.element_id
        flags.append(_create_flag(FlagKind.AMBIGUOUS, f"Date without {missing}{setting}{zone}: {text}", [cited.source]))
    return flags


def _get_placeholder_title_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each node that has a made-up title.

    A node the agent already leaves out, or already flags as missing its title, is not flagged again.

    Args:
        context: What the rules read.

    Returns:
        A `missing` flag for each node with a placeholder title, which keeps the node in the course.
    """
    flags = context.outline.flags
    left_out = {flag.node_key for flag in flags}
    already_flagged = {flag.kept_node_key for flag in flags if flag.kind == FlagKind.MISSING}
    return [
        _create_flag(
            FlagKind.MISSING,
            f"No title in the storyboard for {node.key}: Sparkth uses '{node.placeholder_title}'",
            kept_node_key=node.key,
        )
        for node in get_nodes(context.outline.sections)
        if node.placeholder_title is not None and node.key not in left_out | already_flagged
    ]


def _get_suggestion_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each storyboard that still has unaccepted suggestions.

    Args:
        context: What the rules read.

    Returns:
        An `ambiguous` flag for each such storyboard.
    """
    return [
        _create_flag(
            FlagKind.AMBIGUOUS,
            f"{storyboard.title} has {storyboard.unaccepted_suggestions} unaccepted suggestions: "
            "Sparkth left them out.",
        )
        for storyboard in context.storyboards
        if storyboard.unaccepted_suggestions > 0
    ]


def _get_placed_links(context: _Context) -> list[tuple[str, str, str]]:
    """Get the links of the placed text: each as its element id, its text and its address.

    Args:
        context: What the rules read.

    Returns:
        The links of the placed runs, and the address of each placed video link element.
    """
    links: list[tuple[str, str, str]] = []
    for element_id, spans in _get_placed_spans(context).items():
        element = context.elements[element_id]
        for link in _get_link_ranges(element):
            if any(_is_overlapping((link.start, link.end), s) for s in spans):
                links.append((element_id, link.text, link.link))
        url = get_video_url_or_none(element) if element.kind == ElementKind.VIDEO_LINK else None
        if url is not None and element.url is not None:
            links.append((element_id, element.text or url, url))
    return list(dict.fromkeys(links))


def _get_link_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each placed link that is not a web link, whose text Sparkth keeps alone.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag for each such link, including the address of a placed video link element.
    """
    return [
        _create_flag(
            FlagKind.UNSUPPORTED,
            f"The link '{text}' of element {element_id} is not a web link: Sparkth keeps its text only",
            [ElementReference(element_id=element_id)],
        )
        for element_id, text, link in _get_placed_links(context)
        if not is_web_link(link)
    ]


def _get_plain_link_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each web link in text the course holds as plain text, which keeps the words and drops the address.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag for each such link, which keeps the node that holds it; one for each link and node.
    """
    flags: dict[tuple[str | None, str], StoryboardFlag] = {}
    for placement in context.placements:
        if not placement.is_plain:
            continue
        key = None if placement.node is None else placement.node.key
        for element_id, span in _get_covered(placement.reference, context.elements):
            for link in _get_link_ranges(context.elements[element_id]):
                if not is_web_link(link.link) or not _is_overlapping((link.start, link.end), span):
                    continue
                message = f"The link '{link.text}' of element {element_id} is kept as text only: {link.link}"
                reference = ElementReference(element_id=element_id)
                flags.setdefault((key, message), _create_flag(FlagKind.UNSUPPORTED, message, [reference], None, key))
    return list(flags.values())


def _get_unembeddable_video_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each video component whose element is not a YouTube video: it gets a placeholder, or its text.

    A video component that another flag leaves out of the course gets no flag here.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag, keeping the component, for each video component that is not a YouTube video.
    """
    left_out = _get_left_out_keys_apart_from_problems(context)
    flags: list[StoryboardFlag] = []
    for node in get_nodes(context.outline.sections):
        element = context.elements.get(node.video.element_id) if isinstance(node, VideoComponent) else None
        if not isinstance(node, VideoComponent) or element is None or node.key in left_out:
            continue
        if get_video_embed_url_or_placeholder(element) in (None, PLACEHOLDER_VIDEO_EMBED_URL):
            url = get_video_url_or_none(element)
            message = f"The video {element.text} is not a YouTube video"
            if url is not None and is_web_link(url):
                message += (
                    f": Sparkth embeds a placeholder YouTube video in its place. Replace it in Studio with {url}."
                )
            else:
                message += " and has no web link: Sparkth inserts its text, as written."
            flags.append(_create_flag(FlagKind.UNSUPPORTED, message, [node.video], kept_node_key=node.key))
    return flags


def _get_unread_part_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each part of a storyboard that the reader could not represent.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag for each unread part.
    """
    return [
        _create_flag(FlagKind.UNSUPPORTED, f"Sparkth could not read a part of {storyboard.title}: {part}.")
        for storyboard in context.storyboards
        for part in storyboard.unread_parts
    ]


def _is_storable_placement(placement: _Placement, element: StoryboardElement, span: _Span) -> bool:
    """Check whether the text a placement holds of an element can be stored in the LMS.

    Args:
        placement: The placement.
        element: A covered element.
        span: The part of the element's text the placement holds, or None for all of it.

    Returns:
        False when the text, or an image description, holds a character an XML document cannot store; a soft line
        break is stored, as a line break in content and as a space in plain text.
    """
    text = element.text if span is None else element.text[span[0] : span[1]]
    return is_storable_run_text(text) and is_storable_run_text(element.alt_text or "")


def _get_unstorable_elements(context: _Context) -> list[tuple[OutlineNode | None, str]]:
    """Get each placed element whose text holds a character the LMS cannot store, with the node that places it.

    Args:
        context: What the rules read.

    Returns:
        The node, or None for a course setting, and the element's id, once for each pair.
    """
    found: dict[tuple[str | None, str], tuple[OutlineNode | None, str]] = {}
    for placement in context.placements:
        key = None if placement.node is None else placement.node.key
        for element_id, span in _get_covered(placement.reference, context.elements):
            if not _is_storable_placement(placement, context.elements[element_id], span):
                found.setdefault((key, element_id), (placement.node, element_id))
    return list(found.values())


def _get_unstorable_title_errors(context: _Context) -> list[str]:
    """Get an error for each section, subsection or unit title that holds a character the LMS cannot store.

    Args:
        context: What the rules read.

    Returns:
        An error for each such title, asking for a placeholder title and a flag on the element.
    """
    errors: list[str] = []
    for node, element_id in _get_unstorable_elements(context):
        kind = None if node is None else _get_container_kind_or_none(node)
        if node is not None and kind is not None:
            errors.append(
                f"Element {element_id} holds a character the LMS cannot store: "
                f"give {kind} {node.key} a placeholder title, "
                f"and flag element {element_id} with kept_node_key {node.key}."
            )
    return errors


def _get_unstorable_text_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each placed element of a component or setting that holds a character the LMS cannot store.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag for each such element; a component's flag leaves the component out, a course setting's
        flag leaves nothing out.
    """
    return [
        _create_flag(
            FlagKind.UNSUPPORTED,
            f"Element {element_id} holds a character the LMS cannot store",
            [ElementReference(element_id=element_id)],
            None if node is None else node.key,
        )
        for node, element_id in _get_unstorable_elements(context)
        if node is None or _get_container_kind_or_none(node) is None
    ]


def _get_left_out_keys(context: _Context) -> frozenset[str]:
    """Get the keys of the components that the agent's flags and the check's flags leave out of the course.

    Args:
        context: What the rules read.

    Returns:
        The keys named by a `node_key`.
    """
    problem_keys = frozenset(flag.node_key for flag in _get_all_problem_flags(context) if flag.node_key is not None)
    return _get_left_out_keys_apart_from_problems(context) | problem_keys


_DISCUSSION_CAVEAT = (
    "Unit {key} asks for a discussion, which Open edX shows only when the course uses the new discussion provider "
    "(the `discussions.enable_new_structure_discussions` flag): Sparkth turns the unit's discussion on."
)
_GRADED_DISCUSSION_CAVEAT = (
    " The unit is in a graded subsection, so `enable_graded_units` must also be on in the course's discussion settings."
)


def _get_discussion_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each unit that asks for a discussion, saying what the course needs to show it.

    The course does not exist yet, so the discussion provider and its settings cannot be read, and the author reviews
    them later.

    Args:
        context: What the rules read.

    Returns:
        An `unsupported` flag for each such unit, which keeps the unit and references the element that asks.
    """
    flags: list[StoryboardFlag] = []
    for subsection in (node for node in get_nodes(context.outline.sections) if isinstance(node, Subsection)):
        for unit in subsection.units:
            if unit.discussion is None:
                continue
            message = _DISCUSSION_CAVEAT.format(key=unit.key)
            if subsection.graded_as is not None:
                message += _GRADED_DISCUSSION_CAVEAT
            flags.append(_create_flag(FlagKind.UNSUPPORTED, message, [unit.discussion], kept_node_key=unit.key))
    return flags


def _get_empty_unit_flags(context: _Context) -> list[StoryboardFlag]:
    """Get a flag for each unit that is built with no component, unless the agent already flagged it.

    A unit is empty when it has no component, or every component is left out of the course. The agent's `missing` or
    `ambiguous` flag that keeps the unit accounts for it.

    Args:
        context: What the rules read.

    Returns:
        A `missing` flag for each such unit, which keeps the unit in the course.
    """
    left_out = _get_left_out_keys(context)
    flagged = {
        flag.kept_node_key for flag in context.outline.flags if flag.kind in {FlagKind.MISSING, FlagKind.AMBIGUOUS}
    }
    return [
        _create_flag(
            FlagKind.MISSING, f"Unit {node.key} is empty: Sparkth builds it without content.", [], None, node.key
        )
        for node in get_nodes(context.outline.sections)
        if isinstance(node, Unit)
        and node.key not in flagged
        and all(component.key in left_out for component in node.components)
    ]


_ERROR_RULES = (
    _get_unstorable_source_errors,
    _get_revision_errors,
    _get_unknown_element_errors,
    _get_excerpt_errors,
    _get_left_out_container_errors,
    _get_out_of_order_errors,
    _get_unstorable_title_errors,
    _get_cited_value_errors,
    _get_discussion_request_errors,
    _get_uncited_option_errors,
    _get_long_label_errors,
    _get_unset_step_date_errors,
    _get_formatting_answer_errors,
    _get_stem_kind_errors,
    _get_duplicate_errors,
    _get_out_of_chunk_errors,
    _get_coverage_errors,
    _get_dropped_link_errors,
)


_FLAG_RULES = (
    _get_instructed_duplicate_flags,
    _get_instructed_out_of_chunk_flags,
    _get_unembeddable_video_flags,
    _get_unstorable_text_flags,
    _get_instructed_out_of_order_flags,
    _get_all_problem_flags,
    _get_answer_tick_flags,
    _get_long_label_flags,
    _get_blank_prompt_flags,
    _get_naive_date_flags,
    _get_placeholder_title_flags,
    _get_suggestion_flags,
    _get_link_flags,
    _get_plain_link_flags,
    _get_unread_part_flags,
    _get_empty_unit_flags,
    _get_discussion_flags,
)


def get_fidelity_report(
    outline: CourseOutline, storyboards: Sequence[Storyboard], writer: CourseWriter, scope: ChunkScope | None = None
) -> FidelityReport:
    """Get the errors and flags found by checking a course outline against its storyboards.

    The check never changes the outline. With a scope, only the chunk's own elements must be accounted for, and
    a node may place only those, apart from the answers, feedback, hints and explanations that a shared part holds,
    which any number of nodes may use. The text and the links an excerpt leaves out of any other element are left to
    the check of the whole course.

    - Errors are what the agent must fix: stale revisions, unknown elements, text that is not verbatim, values
      their source does not write, duplicates, content that nothing accounts for, dropped links, flags that leave a
      section, subsection or unit out, nodes out of order that cite no instruction, section, subsection or unit
      titles the LMS cannot store, select problems whose formatting does not single out the choices marked
      correct, select problems of another kind than their stem asks for, open response rubric labels that are too
      long for ORA when the agent did not flag them, open response steps whose source writes a date that no cited
      date carries and no flag names, unit discussions whose source does not ask for a discussion, and elements a
      node places outside its chunk that cite no instruction.
    - Flags are what the author reviews later: placements out of order by instruction,
      problems that lack an answer or that the writer cannot grade, open responses that name no file types,
      rubric labels Sparkth cuts, rubric criteria that use their label as the prompt, unit discussions that need
      course settings, choices that lose the tick that marks the answer, empty units, dates without a time zone,
      placeholder titles, unaccepted suggestions, links that are not web links, links in text kept as plain text,
      parts the reader could not read, and elements placed outside the chunk by instruction.
      A flag that names a component with `node_key` leaves that component out: a problem kind the writer cannot
      create, a drag and drop problem with images, or text the LMS cannot store. A video that is not on YouTube is
      kept as a link, or as its text when it has no web link.

    Args:
        outline: The outline to check.
        storyboards: The storyboards as read now, in the order they were attached.
        writer: The course writer the outline is for.
        scope: The chunk the check is limited to, or None to check every element of every storyboard.

    Returns:
        The errors and the flags the check found.
    """
    context = _create_context(outline, storyboards, writer, scope)
    errors = [error for rule in _ERROR_RULES for error in rule(context)]
    flags = [flag for rule in _FLAG_RULES for flag in rule(context)]
    return FidelityReport(tuple(dict.fromkeys(errors)), tuple(flags))
