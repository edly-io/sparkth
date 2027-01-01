"""Builds the changes that create a course from an outline."""

# This file was generated with LLM assistance.

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import time
from zoneinfo import ZoneInfo

from sparkth.lib.time_zone import get_time_zone_or_none
from sparkth.plugins.storyboard.answer_marks import (
    get_answer_tick_indexes,
    get_element_without_tick,
    get_elements_without_answer_marks,
    is_marked_by_bold_or_underline,
)
from sparkth.plugins.storyboard.constants import COURSE_DETAILS_NODE_KEY, GRADING_POLICY_NODE_KEY
from sparkth.plugins.storyboard.dates import END_OF_DAY, START_OF_DAY, get_zoned_date_or_none
from sparkth.plugins.storyboard.enums import ChangeAction, CourseNodeKind
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    AssessmentStep,
    CitedDate,
    CitedNumber,
    CitedText,
    CourseChange,
    CourseOutline,
    CourseSettings,
    ElementReference,
    GradingPolicy,
    NodeSchedule,
    OpenResponseSpec,
    OutlineComponent,
    OutlineNode,
    ProblemComponent,
    ProblemOption,
    ProblemSpec,
    ResolvedAnswer,
    ResolvedAssessmentStep,
    ResolvedAssignmentType,
    ResolvedCourseDetails,
    ResolvedGradeCutoff,
    ResolvedGradingPolicy,
    ResolvedItem,
    ResolvedOpenResponse,
    ResolvedOption,
    ResolvedProblem,
    ResolvedRubricCriterion,
    ResolvedRubricOption,
    ResolvedZone,
    RubricCriterion,
    RubricOption,
    Section,
    SourcedDate,
    SourcedNumber,
    SourcedText,
    StoryboardFlag,
    Subsection,
    TextComponent,
    Unit,
    VideoComponent,
)
from sparkth.plugins.storyboard.lib.types import RenderedHtml, Storyboard, StoryboardElement
from sparkth.plugins.storyboard.references import (
    get_element_or_raise,
    get_elements_by_id,
    get_reference_text,
    get_referenced_element,
)
from sparkth.plugins.storyboard.rendering import (
    get_file_element_ids,
    get_rendered_html,
    get_rendered_inline_html,
    get_video_embed_url_or_none,
)

# What ends a label that was cut to fit.
_ELLIPSIS = "…"


@dataclass(frozen=True)
class _Scope:
    """What building the changes of an outline needs.

    Attributes:
        elements: The storyboard elements by id.
        left_out: The keys of the components a flag leaves out of the course.
        time_zone: The author's time zone, or None when it is not known.
    """

    elements: Mapping[str, StoryboardElement]
    left_out: frozenset[str]
    time_zone: ZoneInfo | None

    def get_text(self, reference: ElementReference) -> str:
        """Get the plain text of a reference.

        Args:
            reference: The reference.

        Returns:
            The reference's plain text.
        """
        return get_reference_text(reference, self.elements)

    def get_html(self, references: Sequence[ElementReference]) -> RenderedHtml:
        """Get the block HTML of references.

        Args:
            references: The references.

        Returns:
            The rendered HTML and the files it needs.
        """
        return get_rendered_html(references, self.elements)

    def get_inline_html(self, references: Sequence[ElementReference]) -> str | None:
        """Get the inline HTML of references joined by `<br/>`, or None when there are none.

        Args:
            references: The references.

        Returns:
            The HTML joined by `<br/>`, or None when there are no references.
        """
        if not references:
            return None
        return "<br/>".join(get_rendered_inline_html(reference, self.elements) for reference in references)

    def get_file_ids(self, references: Sequence[ElementReference]) -> list[str]:
        """Get the ids of the images the references hold.

        Args:
            references: The references.

        Returns:
            The ids of the image elements.
        """
        views = [get_referenced_element(reference, self.elements) for reference in references]
        return list(get_file_element_ids(views))


def _get_sourced_text_or_none(cited: CitedText | None, scope: _Scope) -> SourcedText | None:
    """Get a cited text with the storyboard text that states it.

    Args:
        cited: The cited value, or None when there is none.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The text with its source text, or None when nothing is cited.
    """
    if cited is None:
        return None
    return SourcedText(value=cited.value, source_text=scope.get_text(cited.source))


def _get_sourced_number_or_none(cited: CitedNumber | None, scope: _Scope) -> SourcedNumber | None:
    """Get a cited number with the storyboard text that states it.

    Args:
        cited: The cited value, or None when there is none.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The number with its source text, or None when nothing is cited.
    """
    if cited is None:
        return None
    return SourcedNumber(value=cited.value, source_text=scope.get_text(cited.source))


def _get_sourced_date_or_none(cited: CitedDate | None, time_of_day: time, scope: _Scope) -> SourcedDate | None:
    """Get a cited date with a time zone and the storyboard text that states it.

    A date written without a time zone is read in the author's, and left out when that is not known.

    Args:
        cited: The cited value, or None when there is none.
        time_of_day: The time a date written without one gets.
        scope: The storyboard elements by id, the keys of the components a flag leaves out, and the author's time zone.

    Returns:
        The date with its source text, or None when nothing is cited or the date has no usable time zone.
    """
    if cited is None:
        return None
    value = get_zoned_date_or_none(cited.value, time_of_day, scope.time_zone)
    if value is None:
        return None
    return SourcedDate(value=value, source_text=scope.get_text(cited.source))


def _get_title_or_none(node: OutlineNode, scope: _Scope) -> str | None:
    """Get a node's title from the storyboard, else its placeholder title, else None.

    Args:
        node: The outline node.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The title's text, the placeholder title, or None when the node has neither.
    """
    if node.title is not None:
        return scope.get_text(node.title)
    return node.placeholder_title


def _get_kept_components(components: Sequence[OutlineComponent], scope: _Scope) -> list[OutlineComponent]:
    """Get the components no flag leaves out.

    Args:
        components: The unit's components.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The components whose key is not left out, in order.
    """
    return [component for component in components if component.key not in scope.left_out]


def _create_option(option: ProblemOption, text: ElementReference, shown: _Scope, scope: _Scope) -> ResolvedOption:
    """Create a problem's choice with its text and feedback copied from the storyboard.

    Args:
        option: The problem option.
        text: The reference to the text learners see for the choice.
        shown: The scope the choices are shown in.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The option with its text, HTML and feedback, and the storyboard text that says it is correct as written.
    """
    return ResolvedOption(
        text=shown.get_text(text),
        html=get_rendered_inline_html(text, shown.elements),
        correct=option.correct,
        correct_source_text=None if option.correct_source is None else scope.get_text(option.correct_source),
        feedback_html=scope.get_inline_html(option.feedback),
    )


def _get_option_scope(spec: ProblemSpec, scope: _Scope) -> _Scope:
    """Get the scope the choices of a problem are rendered in.

    The bold and underline that set some choices apart are taken off every choice, so learners do not see which
    choice is marked.

    Args:
        spec: The problem.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The scope, or a copy whose choice elements have no bold or underline when bold or underline marks some choices.
    """
    if not is_marked_by_bold_or_underline(spec.options, scope.elements):
        return scope
    element_ids = {option.text.element_id for option in spec.options}
    return replace(scope, elements=get_elements_without_answer_marks(scope.elements, element_ids))


def _create_options(spec: ProblemSpec, scope: _Scope) -> list[ResolvedOption]:
    """Create a problem's choices, without the formatting and the tick that mark the answer.

    Args:
        spec: The problem.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The choices in order. A choice's source text keeps the tick as the storyboard writes it.
    """
    shown = _get_option_scope(spec, scope)
    elements = dict(shown.elements)
    texts = [option.text for option in spec.options]
    for index in get_answer_tick_indexes(spec.options, scope.elements):
        tick_free = get_element_without_tick(texts[index], elements, f"{texts[index].element_id}#choice-{index}")
        elements[tick_free.id] = tick_free
        texts[index] = ElementReference(element_id=tick_free.id)
    shown = replace(shown, elements=elements)
    return [_create_option(option, text, shown, scope) for option, text in zip(spec.options, texts, strict=True)]


@dataclass(frozen=True)
class _LabelledText:
    """The label of a rubric part and the text that describes it, as the course holds them.

    Attributes:
        label: The label, within the length ORA accepts.
        text: The text that describes the part, one element to a line, starting with the full label when it was cut.
    """

    label: str
    text: str


def _get_label_within_limit(label: str) -> str:
    """Get a label cut at a word boundary so that it, with an ellipsis, is no longer than the limit.

    Args:
        label: The label as the storyboard writes it.

    Returns:
        The label itself when it fits; otherwise its first words followed by an ellipsis, or its first characters
        when it has no word boundary to cut at.
    """
    if len(label) <= MAX_RUBRIC_LABEL_LENGTH:
        return label
    room = MAX_RUBRIC_LABEL_LENGTH - len(_ELLIPSIS)
    kept = label[:room]
    if not label[room].isspace() and not kept[-1].isspace() and any(character.isspace() for character in kept):
        kept = kept.rsplit(maxsplit=1)[0]
    return kept.rstrip() + _ELLIPSIS


def _create_labelled_text(label: ElementReference, details: Sequence[ElementReference], scope: _Scope) -> _LabelledText:
    """Create the label of a rubric part and its description from the storyboard.

    A label over the limit is cut, and its full text goes before the description so nothing is lost.

    Args:
        label: The reference to the label.
        details: The references to the text that describes the part.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The label within the limit, and the description joined by new lines.
    """
    written = scope.get_text(label)
    shown = _get_label_within_limit(written)
    texts = [scope.get_text(detail) for detail in details]
    return _LabelledText(shown, "\n".join(texts if shown == written else [written, *texts]))


def _create_rubric_option(option: RubricOption, scope: _Scope) -> ResolvedRubricOption:
    """Create a rubric option with its texts copied from the storyboard.

    Args:
        option: The rubric option.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The option with its label, points and explanation.
    """
    labelled = _create_labelled_text(option.label, option.explanation, scope)
    return ResolvedRubricOption(label=labelled.label, points=int(option.points.value), explanation=labelled.text)


def _create_rubric_criterion(criterion: RubricCriterion, scope: _Scope) -> ResolvedRubricCriterion:
    """Create a rubric criterion with its texts copied from the storyboard.

    Args:
        criterion: The rubric criterion.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The criterion with its label, prompt and options; a criterion with no prompt text has its label as the prompt.
    """
    labelled = _create_labelled_text(criterion.label, criterion.prompt, scope)
    return ResolvedRubricCriterion(
        label=labelled.label,
        prompt=labelled.text if labelled.text.strip() else scope.get_text(criterion.label),
        options=[_create_rubric_option(option, scope) for option in criterion.options],
    )


def _create_assessment_step(step: AssessmentStep, scope: _Scope) -> ResolvedAssessmentStep:
    """Create an assessment step with its numbers and dates as values.

    Args:
        step: The assessment step.
        scope: The storyboard elements by id, the keys of the components a flag leaves out, and the author's time zone.

    Returns:
        The step; a date with no usable time zone is left unset.
    """
    return ResolvedAssessmentStep(
        kind=step.kind,
        must_grade=None if step.must_grade is None else int(step.must_grade.value),
        must_be_graded_by=None if step.must_be_graded_by is None else int(step.must_be_graded_by.value),
        start=_get_sourced_date_or_none(step.start, START_OF_DAY, scope),
        due=_get_sourced_date_or_none(step.due, END_OF_DAY, scope),
    )


def _create_open_response_or_none(spec: OpenResponseSpec | None, scope: _Scope) -> ResolvedOpenResponse | None:
    """Create an open response with every part copied from the storyboard.

    Args:
        spec: The open response, or None when the problem is not an open response.
        scope: The storyboard elements by id, the keys of the components a flag leaves out, and the author's time zone.

    Returns:
        The open response with its response parts, file types, rubric, steps and dates, or None when there is none.
    """
    if spec is None:
        return None
    return ResolvedOpenResponse(
        text_response=None if spec.text_response is None else spec.text_response.value,
        file_upload_response=None if spec.file_upload_response is None else spec.file_upload_response.value,
        file_types=[file_type.value for file_type in spec.file_types],
        criteria=[_create_rubric_criterion(criterion, scope) for criterion in spec.criteria],
        steps=[_create_assessment_step(step, scope) for step in spec.steps],
        submission_start=_get_sourced_date_or_none(spec.submission_start, START_OF_DAY, scope),
        submission_due=_get_sourced_date_or_none(spec.submission_due, END_OF_DAY, scope),
    )


def _create_resolved_problem(spec: ProblemSpec, scope: _Scope) -> ResolvedProblem:
    """Create a problem with every part rendered or copied from the storyboard.

    Args:
        spec: The problem.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The problem with its stem, options, answers, zones, items, open response, hints, explanation and settings.
    """
    explanation = scope.get_html(spec.explanation).html if spec.explanation else None
    return ResolvedProblem(
        kind=spec.kind,
        stem_html=scope.get_html(spec.stem).html,
        options=_create_options(spec, scope),
        answers=[ResolvedAnswer(text=scope.get_text(answer.text)) for answer in spec.answers],
        tolerance=None if spec.tolerance is None else spec.tolerance.value,
        tolerance_source_text=None if spec.tolerance is None else scope.get_text(spec.tolerance.source),
        zones=[ResolvedZone(key=zone.key, title=scope.get_text(zone.title)) for zone in spec.zones],
        items=[ResolvedItem(text=scope.get_text(item.text), zone_keys=item.zone_keys) for item in spec.items],
        open_response=_create_open_response_or_none(spec.open_response, scope),
        hints_html=[scope.get_html([hint]).html for hint in spec.hints],
        explanation_html=explanation,
        weight=_get_sourced_number_or_none(spec.weight, scope),
        attempts=_get_sourced_number_or_none(spec.attempts, scope),
        show_answer=None if spec.show_answer is None else spec.show_answer.value,
    )


def create_resolved_problem(spec: ProblemSpec, elements: Mapping[str, StoryboardElement]) -> ResolvedProblem:
    """Create a problem with every part rendered or copied from the storyboard elements.

    Args:
        spec: The problem.
        elements: The storyboard elements by id.

    Returns:
        The problem with its stem, options, answers, zones, items, open response, hints, explanation and settings.

    Raises:
        ValueError: A reference names no element, or an excerpt is not in its element's text.
    """
    return _create_resolved_problem(spec, _Scope(elements, frozenset(), None))


def _get_problem_file_ids(spec: ProblemSpec, scope: _Scope) -> list[str]:
    """Get the ids of the images a problem's rendered HTML holds.

    Args:
        spec: The problem.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The ids of the image elements, each once.
    """
    references = [*spec.stem, *spec.hints, *spec.explanation]
    for option in spec.options:
        references.extend([option.text, *option.feedback])
    return list(dict.fromkeys(scope.get_file_ids(references)))


def _create_node_change(
    node: OutlineNode, kind: CourseNodeKind, parent_key: str | None, position: int, scope: _Scope
) -> CourseChange:
    """Create the change that adds a node, holding its place and title.

    Args:
        node: The outline node.
        kind: The kind of change.
        parent_key: The key of the node's parent.
        position: The index among the kept siblings.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The change, without the fields only its kind sets.
    """
    return CourseChange(
        action=ChangeAction.ADD,
        node_key=node.key,
        kind=kind,
        parent_key=parent_key,
        position=position,
        title=_get_title_or_none(node, scope),
    )


def _create_component_change(
    component: OutlineComponent, parent_key: str, position: int, scope: _Scope
) -> CourseChange:
    """Create the change that adds a text, video or problem component.

    Args:
        component: The outline component.
        parent_key: The key of the node's parent.
        position: The index among the kept siblings.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The change holding the component's HTML, video address or problem.
    """
    fields: dict[str, object]
    if isinstance(component, TextComponent):
        rendered = scope.get_html(component.content)
        fields = {"html": rendered.html, "files": list(rendered.file_element_ids)}
        kind = CourseNodeKind.TEXT
    elif isinstance(component, VideoComponent):
        rendered = scope.get_html([component.video])
        element = get_element_or_raise(component.video, scope.elements)
        fields = {
            "html": rendered.html,
            "video_url": get_video_embed_url_or_none(element),
            "files": list(rendered.file_element_ids),
        }
        kind = CourseNodeKind.VIDEO
    else:
        fields = _get_problem_fields(component, scope)
        kind = CourseNodeKind.PROBLEM
    change = _create_node_change(component, kind, parent_key, position, scope)
    return change.model_copy(update=fields)


def _get_problem_fields(component: ProblemComponent, scope: _Scope) -> dict[str, object]:
    """Get the change fields a problem component sets.

    Args:
        component: The outline component.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The `problem` and `files` fields of the change.
    """
    return {
        "problem": _create_resolved_problem(component.problem, scope),
        "files": _get_problem_file_ids(component.problem, scope),
    }


def _create_unit_changes(units: Sequence[Unit], parent_key: str, scope: _Scope) -> list[CourseChange]:
    """Create the changes that add units, each followed by its components.

    Args:
        units: The units.
        parent_key: The key of the node's parent.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The unit changes, each followed by its component changes.
    """
    changes: list[CourseChange] = []
    for position, unit in enumerate(units):
        change = _create_node_change(unit, CourseNodeKind.UNIT, parent_key, position, scope)
        source_text = None if unit.discussion is None else scope.get_text(unit.discussion)
        discussion = {"discussion_enabled": source_text is not None, "discussion_source_text": source_text}
        changes.append(change.model_copy(update=discussion))
        for index, component in enumerate(_get_kept_components(unit.components, scope)):
            changes.append(_create_component_change(component, unit.key, index, scope))
    return changes


def _get_schedule_or_none(
    start: CitedDate | None, due: CitedDate | None, graded_as: CitedText | None, scope: _Scope
) -> NodeSchedule | None:
    """Get the schedule of a section or subsection, or None when it sets nothing usable.

    Args:
        start: When the node is released, or None.
        due: When the node is due, or None.
        graded_as: The assignment type the node counts as, or None.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The schedule, or None when no part of it is usable.
    """
    schedule = NodeSchedule(
        start=_get_sourced_date_or_none(start, START_OF_DAY, scope),
        due=_get_sourced_date_or_none(due, END_OF_DAY, scope),
        graded_as=_get_sourced_text_or_none(graded_as, scope),
    )
    return schedule if schedule != NodeSchedule() else None


def _create_subsection_changes(subsections: Sequence[Subsection], parent_key: str, scope: _Scope) -> list[CourseChange]:
    """Create the changes that add subsections, each followed by its units.

    Args:
        subsections: The subsections.
        parent_key: The key of the node's parent.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The subsection changes, each followed by its unit and component changes.
    """
    changes: list[CourseChange] = []
    for position, subsection in enumerate(subsections):
        change = _create_node_change(subsection, CourseNodeKind.SUBSECTION, parent_key, position, scope)
        schedule = _get_schedule_or_none(subsection.start, subsection.due, subsection.graded_as, scope)
        changes.append(change.model_copy(update={"schedule": schedule}))
        changes.extend(_create_unit_changes(subsection.units, subsection.key, scope))
    return changes


def _create_section_change_list(section: Section, position: int, scope: _Scope) -> list[CourseChange]:
    """Create the changes that add a section, followed by its subsections.

    Args:
        section: The section.
        position: The section's index among the course's sections.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The section change, followed by its subsection, unit and component changes.
    """
    change = _create_node_change(section, CourseNodeKind.SECTION, None, position, scope)
    schedule = _get_schedule_or_none(section.start, None, None, scope)
    return [
        change.model_copy(update={"schedule": schedule}),
        *_create_subsection_changes(section.subsections, section.key, scope),
    ]


def _create_course_details_change_or_none(settings: CourseSettings, scope: _Scope) -> CourseChange | None:
    """Create the change that sets the course's details, or None when the outline sets none besides the title.

    Args:
        settings: The course settings.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The change, or None when no detail besides the title resolves to a value.
    """
    overview = scope.get_html(settings.overview) if settings.overview else None
    details = ResolvedCourseDetails(
        start=_get_sourced_date_or_none(settings.start, START_OF_DAY, scope),
        end=_get_sourced_date_or_none(settings.end, END_OF_DAY, scope),
        enrollment_start=_get_sourced_date_or_none(settings.enrollment_start, START_OF_DAY, scope),
        enrollment_end=_get_sourced_date_or_none(settings.enrollment_end, END_OF_DAY, scope),
        short_description="\n".join(scope.get_text(part) for part in settings.short_description) or None,
        overview_html=None if overview is None else overview.html,
        effort=_get_sourced_text_or_none(settings.effort, scope),
        language=_get_sourced_text_or_none(settings.language, scope),
        pacing=None if settings.pacing is None else settings.pacing.value,
        pacing_source_text=None if settings.pacing is None else scope.get_text(settings.pacing.source),
    )
    if details == ResolvedCourseDetails():
        return None
    return CourseChange(
        action=ChangeAction.ADD,
        node_key=COURSE_DETAILS_NODE_KEY,
        kind=CourseNodeKind.COURSE_DETAILS,
        course_details=details,
        files=[] if overview is None else list(overview.file_element_ids),
    )


def _create_grading_change(grading: GradingPolicy, graded_counts: Counter[str], scope: _Scope) -> CourseChange:
    """Create the change that sets the course's grading policy.

    Args:
        grading: The course's grading policy.
        graded_counts: How many subsections the course grades as each assignment type.
        scope: The storyboard elements by id, and the keys of the components a flag leaves out.

    Returns:
        The change.
    """
    policy = ResolvedGradingPolicy(
        assignment_types=[
            ResolvedAssignmentType(
                name=kind.name.value,
                weight=kind.weight.value,
                weight_source_text=scope.get_text(kind.weight.source),
                drop_count=0 if kind.drop_count is None else int(kind.drop_count.value),
                graded_count=graded_counts[kind.name.value],
            )
            for kind in grading.assignment_types
        ],
        cutoffs=[
            ResolvedGradeCutoff(
                label=cutoff.label.value,
                minimum=cutoff.minimum.value,
                minimum_source_text=scope.get_text(cutoff.minimum.source),
            )
            for cutoff in grading.cutoffs
        ],
    )
    return CourseChange(
        action=ChangeAction.ADD, node_key=GRADING_POLICY_NODE_KEY, kind=CourseNodeKind.GRADING_POLICY, grading=policy
    )


def _create_scope(outline: CourseOutline, storyboards: Sequence[Storyboard], flags: Sequence[StoryboardFlag]) -> _Scope:
    """Create what building the changes of an outline needs.

    Args:
        outline: The outline.
        storyboards: The storyboards the outline cites.
        flags: Every flag raised for the outline, the agent's and the check's.

    Returns:
        The storyboard elements by id, the keys of the components a flag leaves out, and the author's time zone.
    """
    return _Scope(
        get_elements_by_id(storyboards),
        frozenset(flag.node_key for flag in flags if flag.node_key),
        get_time_zone_or_none(outline.author_time_zone),
    )


def get_course_details_change_or_none(outline: CourseOutline, storyboards: Sequence[Storyboard]) -> CourseChange | None:
    """Get the change that sets the course's details, or None when the outline sets none besides the title.

    Args:
        outline: The outline that passed the fidelity check.
        storyboards: The storyboards the outline cites.

    Returns:
        The change, or None when no detail besides the title resolves to a value.

    Raises:
        ValueError: A reference names no element, or an excerpt is not in its element's text.
    """
    return _create_course_details_change_or_none(outline.settings, _create_scope(outline, storyboards, ()))


def get_section_changes(
    outline: CourseOutline, section_index: int, storyboards: Sequence[Storyboard], flags: Sequence[StoryboardFlag]
) -> list[CourseChange]:
    """Get the changes that add one section of an outline, parents before their children.

    - A component a flag names with `node_key` is left out; subsections and units are always built.
    - A date with no time zone is read in the outline's author time zone, and left out of its change when there is none.

    Args:
        outline: The outline that passed the fidelity check.
        section_index: The index of the section in the outline, which is the section's position in the course.
        storyboards: The storyboards the outline cites.
        flags: Every flag raised for the outline, the agent's and the check's.

    Returns:
        The section change, then each of its subsections and units, each followed by its kept components, depth first.

    Raises:
        IndexError: The outline has no section at that index.
        ValueError: A reference names no element, or an excerpt is not in its element's text.
    """
    scope = _create_scope(outline, storyboards, flags)
    return _create_section_change_list(outline.sections[section_index], section_index, scope)


def get_grading_change_or_none(outline: CourseOutline, storyboards: Sequence[Storyboard]) -> CourseChange | None:
    """Get the change that sets the course's grading policy, or None when the outline sets none.

    Each assignment type carries how many subsections of every section are graded as it.

    Args:
        outline: The outline that passed the fidelity check.
        storyboards: The storyboards the outline cites.

    Returns:
        The change, or None when the outline has no grading policy.

    Raises:
        ValueError: A reference names no element, or an excerpt is not in its element's text.
    """
    if outline.grading is None:
        return None
    graded_counts = Counter(
        subsection.graded_as.value
        for section in outline.sections
        for subsection in section.subsections
        if subsection.graded_as is not None
    )
    return _create_grading_change(outline.grading, graded_counts, _create_scope(outline, storyboards, ()))


def get_create_changes(
    outline: CourseOutline, storyboards: Sequence[Storyboard], flags: Sequence[StoryboardFlag]
) -> list[CourseChange]:
    """Get the changes that create a course from an outline, parents before their children.

    - A component a flag names with `node_key` is left out; sections, subsections and units are always built.
    - A date with no time zone is read in the outline's author time zone, and left out of its change when there is none.

    Args:
        outline: The outline that passed the fidelity check.
        storyboards: The storyboards the outline cites.
        flags: Every flag raised for the outline, the agent's and the check's.

    Returns:
        The course details and grading changes where the outline sets them, then each section, subsection and unit,
        each followed by its kept components, depth first.

    Raises:
        ValueError: A reference names no element, or an excerpt is not in its element's text.
    """
    changes = [
        change
        for change in (
            get_course_details_change_or_none(outline, storyboards),
            get_grading_change_or_none(outline, storyboards),
        )
        if change is not None
    ]
    for section_index in range(len(outline.sections)):
        changes.extend(get_section_changes(outline, section_index, storyboards, flags))
    return changes
