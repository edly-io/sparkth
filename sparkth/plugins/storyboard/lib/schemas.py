"""The course outline an agent writes, and the changes and results Sparkth renders from it."""

# This file was generated with LLM assistance.

import re
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    AssessmentStepKind,
    ChangeAction,
    CourseNodeKind,
    CoursePacing,
    FlagKind,
    FlagSeverity,
    ProblemKind,
    ResponseRequirement,
    ShowAnswerRule,
)

# The characters an Open edX course key part may hold.
_KEY_PART_PATTERN = r"^[A-Za-z0-9._~-]+$"

# The most characters ORA accepts in the label of a rubric criterion or option and still assesses a response.
MAX_RUBRIC_LABEL_LENGTH = 100

# A date written as year, month and day only, with no time.
_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")

_OPTION_KINDS = frozenset({ProblemKind.SINGLE_SELECT, ProblemKind.MULTIPLE_SELECT, ProblemKind.DROPDOWN})
_ANSWER_KINDS = frozenset({ProblemKind.TEXT_INPUT, ProblemKind.NUMERICAL_INPUT})
_SINGLE_ANSWER_KINDS = frozenset({ProblemKind.SINGLE_SELECT, ProblemKind.DROPDOWN})

# The parts of a problem that an open response problem does not have.
_OPEN_RESPONSE_REFUSED_PARTS = (
    "options",
    "answers",
    "tolerance",
    "zones",
    "items",
    "hints",
    "explanation",
    "weight",
    "attempts",
    "show_answer",
)

# The kinds of flag an update cannot apply without the author's decision.
_ALWAYS_CRITICAL_KINDS = frozenset({FlagKind.CONFLICT, FlagKind.DESTRUCTIVE})


def _read_date_text(value: object) -> date | str:
    """Read a date written as text, so no time zone is invented for a value that is not text.

    Args:
        value: The date as it was given.

    Returns:
        A date when the text holds only a date, else the text unchanged.

    Raises:
        ValueError: The value is not a string.
    """
    if not isinstance(value, str):
        raise ValueError("give the date as ISO 8601 text")
    if _DATE_ONLY.fullmatch(value):
        return date.fromisoformat(value)
    return value


class ElementReference(BaseModel):
    """A pointer to a storyboard element, or to a part of its text.

    Attributes:
        element_id: The id of the storyboard element, such as `12.4`.
        excerpt: The part of the element's text the reference holds, copied exactly, or None for the whole element.
    """

    model_config = ConfigDict(extra="forbid")

    element_id: str = Field(description="The id of the storyboard element to place, such as '12.4'.")
    excerpt: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "Only when the node holds part of the element: that part, copied exactly. "
            "Send null, or leave this out, to place the whole element."
        ),
    )


class CitedText(BaseModel):
    """A text value together with the storyboard element it comes from.

    Attributes:
        value: The text, appearing verbatim in the source.
        source: The element that states the value.
    """

    model_config = ConfigDict(extra="forbid")

    value: str = Field(description="The value, exactly as the source element writes it.")
    source: ElementReference = Field(description="The element that states the value.")


class CitedNumber(BaseModel):
    """A number together with the storyboard element it comes from.

    Attributes:
        value: The number.
        source: The element that states the number.
    """

    model_config = ConfigDict(extra="forbid")

    value: float = Field(allow_inf_nan=False, description="The number the source element states.")
    source: ElementReference = Field(description="The element that states the number.")


class CitedDate(BaseModel):
    """A date and time together with the storyboard element it comes from.

    Attributes:
        value: The date and time, or the date alone; one without a time zone is kept as given.
        source: The element that states the date.
    """

    model_config = ConfigDict(extra="forbid")

    value: Annotated[datetime | date, BeforeValidator(_read_date_text)] = Field(
        description=(
            "The date and time in ISO 8601, such as 2026-07-06T23:59:00. Leave out the time zone when the source "
            "gives none. When the source writes no time, give only the date, such as 2026-07-06: Sparkth sets "
            "the time. Never write a time the source does not."
        )
    )
    source: ElementReference = Field(description="The element that states the date.")


class CitedShowAnswer(BaseModel):
    """A rule for when a problem shows its answer, with the storyboard element it comes from.

    Attributes:
        value: The rule.
        source: The element that states the rule.
    """

    model_config = ConfigDict(extra="forbid")

    value: ShowAnswerRule = Field(description="When the problem shows its answer.")
    source: ElementReference = Field(description="The element that states when the answer is shown.")


class CitedPacing(BaseModel):
    """A course pacing together with the storyboard element it comes from.

    Attributes:
        value: The pacing.
        source: The element that states the pacing.
    """

    model_config = ConfigDict(extra="forbid")

    value: CoursePacing = Field(description="Whether the course is self paced or instructor paced.")
    source: ElementReference = Field(description="The element that states the pacing.")


class StoryboardRevision(BaseModel):
    """The revision of one storyboard document an outline was written from.

    Attributes:
        document_id: The id of the attached document.
        revision: The revision of the document that was read.
    """

    model_config = ConfigDict(extra="forbid")

    document_id: int = Field(description="The id of the attached storyboard document.")
    revision: str = Field(description="The revision of the document, as the reading tool returned it.")


class CourseIdentity(BaseModel):
    """The three parts that identify a course in the LMS, given by the author.

    Attributes:
        org: The organization that runs the course.
        number: The course's number.
        run: The course's run.
    """

    model_config = ConfigDict(extra="forbid")

    org: str = Field(pattern=_KEY_PART_PATTERN, description="The organization, as the author gave it.")
    number: str = Field(pattern=_KEY_PART_PATTERN, description="The course number, as the author gave it.")
    run: str = Field(pattern=_KEY_PART_PATTERN, description="The course run, as the author gave it.")


class StoryboardFlag(BaseModel):
    """Something in the storyboards that needs the author's attention.

    Attributes:
        kind: Why the flag is raised.
        severity: Whether the course waits for the author's answer or the author checks the flag later.
        message: What the author needs to know, in the agent's words.
        references: The storyboard elements the flag is about.
        node_key: The key of the component the flag leaves out of the course, or None.
        kept_node_key: The key of the outline node the flag is about while the node stays in the course, or None.
    """

    model_config = ConfigDict(extra="forbid")

    kind: FlagKind = Field(description="Why the flag is raised.")
    severity: FlagSeverity = Field(
        default=FlagSeverity.REVIEW_LATER,
        description=(
            "critical only when the author must choose between alternatives that change what learners get and no "
            "choice is reasonable; the course waits for the answer. review_later for everything else: Sparkth "
            "builds the part and lists the flag for the author to check later. A conflict or destructive flag is "
            "always critical."
        ),
    )
    message: str = Field(min_length=1, description="What the author needs to know, in your words.")
    references: list[ElementReference] = Field(default=[], description="The elements the flag is about.")
    node_key: str | None = Field(
        default=None,
        description="The key of the component this flag leaves out of the course, if any. A section, subsection or "
        "unit is never left out. Set at most one of node_key and kept_node_key.",
    )
    kept_node_key: str | None = Field(
        default=None,
        description="The key of the outline node this flag is about and keeps in the course, if any. Set at most "
        "one of node_key and kept_node_key.",
    )

    @model_validator(mode="before")
    @classmethod
    def _set_critical_default(cls, data: object) -> object:
        """Give a conflict or destructive flag that has no severity the critical severity.

        Args:
            data: The flag as it was given.

        Returns:
            A copy of the flag with the critical severity set, or the data unchanged.
        """
        if isinstance(data, dict) and data.get("kind") in _ALWAYS_CRITICAL_KINDS and "severity" not in data:
            return {**data, "severity": FlagSeverity.CRITICAL}
        return data

    @model_validator(mode="after")
    def _check_one_node_key(self) -> Self:
        """Check that the flag does not both leave a node out and keep a node.

        Returns:
            The flag, unchanged.

        Raises:
            ValueError: The flag has both a node key and a kept node key.
        """
        if self.node_key is not None and self.kept_node_key is not None:
            raise ValueError("set node_key or kept_node_key, not both")
        return self

    @model_validator(mode="after")
    def _check_always_critical(self) -> Self:
        """Check that a conflict or destructive flag is critical.

        Returns:
            The flag, unchanged.

        Raises:
            ValueError: The flag is a conflict or destructive flag that is not critical.
        """
        if self.kind in _ALWAYS_CRITICAL_KINDS and self.severity != FlagSeverity.CRITICAL:
            raise ValueError("a conflict or destructive flag is always critical")
        return self


class Instruction(BaseModel):
    """A storyboard element that tells Sparkth what to do instead of being course content.

    Attributes:
        element_id: The id of the instruction element.
        instructs: What the element tells Sparkth to do, in the agent's words.
    """

    model_config = ConfigDict(extra="forbid")

    element_id: str = Field(description="The id of the element that holds the instruction.")
    instructs: str = Field(min_length=1, description="What the element tells Sparkth to do, in your words.")


class ProblemOption(BaseModel):
    """One choice of a select or dropdown problem.

    Attributes:
        text: The element holding the choice's text.
        correct: Whether the choice is a correct answer.
        correct_source: The element that says the choice is correct, or None.
        feedback: The elements holding the feedback shown for the choice.
    """

    model_config = ConfigDict(extra="forbid")

    text: ElementReference = Field(description="The element holding the choice's text.")
    correct: bool = Field(description="Whether the storyboard marks this choice as correct.")
    correct_source: ElementReference | None = Field(
        default=None,
        description=(
            "Required when correct: the element that says this option is correct (it may be the option's own element)."
        ),
    )
    feedback: list[ElementReference] = Field(default=[], description="The elements holding this choice's feedback.")

    @model_validator(mode="after")
    def _check_correct_is_cited(self) -> Self:
        """Check that a correct option cites the element that marks it correct.

        Returns:
            The option, unchanged.

        Raises:
            ValueError: The option is correct and has no correct source.
        """
        if self.correct and self.correct_source is None:
            raise ValueError("cite the element that marks this option correct")
        return self


class ProblemAnswer(BaseModel):
    """A correct answer of a text or numerical input problem.

    Attributes:
        text: The element holding the answer, as the storyboard writes it.
    """

    model_config = ConfigDict(extra="forbid")

    text: ElementReference = Field(description="The element holding a correct answer, as the storyboard writes it.")


class DragAndDropZone(BaseModel):
    """A place a drag and drop problem lets a learner drop items on.

    Attributes:
        key: The zone's key, unique in the problem.
        title: The element holding the zone's title.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, description="A key for the zone, unique in the problem.")
    title: ElementReference = Field(description="The element holding the zone's title.")


class DragAndDropItem(BaseModel):
    """An item a learner drags in a drag and drop problem.

    Attributes:
        text: The element holding the item's text.
        zone_keys: The keys of the zones the item belongs in.
    """

    model_config = ConfigDict(extra="forbid")

    text: ElementReference = Field(description="The element holding the item's text.")
    zone_keys: list[str] = Field(min_length=1, description="The keys of the zones this item belongs in.")


class CitedRequirement(BaseModel):
    """Whether a response is required, together with the storyboard element it comes from.

    Attributes:
        value: Whether the learner must give the response or may.
        source: The element that states the requirement.
    """

    model_config = ConfigDict(extra="forbid")

    value: ResponseRequirement = Field(description="Whether the learner must give this response or may.")
    source: ElementReference = Field(description="The element that states the requirement.")


class RubricOption(BaseModel):
    """One level of a rubric criterion, with the points it earns.

    Attributes:
        label: The element holding the option's name.
        points: The points the option earns, a whole number of at least 0.
        explanation: The elements holding what the option means.
    """

    model_config = ConfigDict(extra="forbid")

    label: ElementReference = Field(description="The element holding the option's name.")
    points: CitedNumber = Field(description="The points the option earns, a whole number of at least 0.")
    explanation: list[ElementReference] = Field(default=[], description="The elements holding what the option means.")

    @model_validator(mode="after")
    def _check_points(self) -> Self:
        """Check that the points are a whole number of at least 0.

        Returns:
            The option, unchanged.

        Raises:
            ValueError: The points are fractional or negative.
        """
        _check_whole_number(self.points, "points", 0)
        return self


class RubricCriterion(BaseModel):
    """One thing a response is assessed on, with the levels it can earn.

    Attributes:
        label: The element holding the criterion's name.
        prompt: The elements holding what the criterion asks about.
        options: The levels a response can earn, at least one.
    """

    model_config = ConfigDict(extra="forbid")

    label: ElementReference = Field(description="The element holding the criterion's name.")
    prompt: list[ElementReference] = Field(default=[], description="The elements holding what the criterion asks.")
    options: list[RubricOption] = Field(min_length=1, description="The levels a response can earn, at least one.")


class AssessmentStep(BaseModel):
    """One way an open response is assessed.

    - A peer step needs both numbers, whole and at least 1, with must_grade at least must_be_graded_by.
    - A self or staff step has neither number.
    - A staff step has no start or due, because staff grade at any time.

    Attributes:
        kind: Who assesses the response.
        source: The element that says who assesses the response.
        must_grade: How many responses of others a learner assesses, for a peer step.
        must_be_graded_by: How many peers assess a learner's response, for a peer step.
        start: When the step opens.
        due: When the step is due.
    """

    model_config = ConfigDict(extra="forbid")

    kind: AssessmentStepKind = Field(description="Who assesses the response: peer, self or staff.")
    source: ElementReference = Field(description="The element that says who assesses the response.")
    must_grade: CitedNumber | None = Field(
        default=None,
        description="Only for peer: how many responses of others a learner assesses, a whole number of at least 1. "
        "At least must_be_graded_by.",
    )
    must_be_graded_by: CitedNumber | None = Field(
        default=None,
        description="Only for peer: how many peers assess a learner's response, a whole number of at least 1.",
    )
    start: CitedDate | None = Field(
        default=None, description="Only for peer and self: when the step opens, when the storyboard says so."
    )
    due: CitedDate | None = Field(
        default=None, description="Only for peer and self: when the step is due, when the storyboard says so."
    )

    @model_validator(mode="after")
    def _check_fits_kind(self) -> Self:
        """Check that a peer step has both numbers in range, any other step has none, and a staff step has no dates.

        Returns:
            The step, unchanged.

        Raises:
            ValueError: The numbers or dates do not fit the kind, or the numbers are fractional, below 1 or reversed.
        """
        if self.kind == AssessmentStepKind.STAFF and (self.start is not None or self.due is not None):
            raise ValueError("a staff step has no start or due")
        must_grade, must_be_graded_by = self.must_grade, self.must_be_graded_by
        if self.kind != AssessmentStepKind.PEER:
            if must_grade is not None or must_be_graded_by is not None:
                raise ValueError(f"a {self.kind} step has no must_grade or must_be_graded_by")
            return self
        if must_grade is None or must_be_graded_by is None:
            raise ValueError("a peer step needs must_grade and must_be_graded_by")
        _check_whole_number(must_grade, "must_grade", 1)
        _check_whole_number(must_be_graded_by, "must_be_graded_by", 1)
        if must_grade.value < must_be_graded_by.value:
            raise ValueError("must_grade cannot be below must_be_graded_by")
        return self


class OpenResponseSpec(BaseModel):
    """An open response assignment: what learners submit, how it is scored and who assesses it.

    - At least one of the text response and the file upload response is given.
    - With no text response the file upload is required, and with no file upload the text response is required.
    - File types belong only to a file upload response.
    - Each step kind is used once, and a staff step is last.

    Attributes:
        text_response: Whether learners write a text response.
        file_upload_response: Whether learners upload a file.
        file_types: The file types a learner may upload, as the storyboard writes them.
        criteria: What a response is assessed on, at least one.
        steps: How the response is assessed, in order, at least one.
        submission_start: When submissions open.
        submission_due: When submissions close.
    """

    model_config = ConfigDict(extra="forbid")

    text_response: CitedRequirement | None = Field(
        default=None, description="Whether learners write a text response. Leave out when they do not."
    )
    file_upload_response: CitedRequirement | None = Field(
        default=None, description="Whether learners upload a file. Leave out when they do not."
    )
    file_types: list[CitedText] = Field(
        default=[], description="Only with a file upload response: the file types a learner may upload."
    )
    criteria: list[RubricCriterion] = Field(min_length=1, description="What a response is assessed on, at least one.")
    steps: list[AssessmentStep] = Field(
        min_length=1,
        description="How the response is assessed, in order. One step of each kind, and a staff step last.",
    )
    submission_start: CitedDate | None = Field(default=None, description="When submissions open, if stated.")
    submission_due: CitedDate | None = Field(default=None, description="When submissions close, if stated.")

    @model_validator(mode="after")
    def _check_open_response(self) -> Self:
        """Check that the response parts and the steps follow the rules of an open response.

        Returns:
            The open response, unchanged.

        Raises:
            ValueError: A response part, the file types or the steps break a rule.
        """
        _check_response_parts(self)
        _check_steps(self)
        return self


def _check_response_parts(spec: OpenResponseSpec) -> None:
    """Check that an open response takes at least one response, and that a lone response is required.

    Args:
        spec: The open response to check.

    Raises:
        ValueError: No response part is given, a lone response is optional, or file types lack a file upload.
    """
    text, upload = spec.text_response, spec.file_upload_response
    if text is None:
        if upload is None:
            raise ValueError("give a text response or a file upload response")
        if upload.value != ResponseRequirement.REQUIRED:
            raise ValueError("with no text response the file upload response must be required")
    elif upload is None and text.value != ResponseRequirement.REQUIRED:
        raise ValueError("with no file upload response the text response must be required")
    if spec.file_types and upload is None:
        raise ValueError("file types belong only to a file upload response")


def _check_steps(spec: OpenResponseSpec) -> None:
    """Check that each step kind is used once and a staff step is last.

    Args:
        spec: The open response to check.

    Raises:
        ValueError: A step kind is used twice, or a staff step is followed by another step.
    """
    kinds: set[AssessmentStepKind] = set()
    for step in spec.steps:
        if step.kind in kinds:
            raise ValueError(f"step kind '{step.kind}' is used twice")
        kinds.add(step.kind)
    if AssessmentStepKind.STAFF in kinds and spec.steps[-1].kind != AssessmentStepKind.STAFF:
        raise ValueError("the staff step must be last")


class ProblemSpec(BaseModel):
    """A problem described by references to the storyboard elements that hold its parts.

    - Options belong only to select and dropdown problems.
    - Answers belong only to text and numerical input problems; a tolerance only to numerical ones.
    - Zones and items belong only to drag and drop problems, and each item names zones of the problem.
    - An open response belongs only to open response problems, which have none of the other parts.

    Attributes:
        kind: The kind of problem.
        stem: The elements holding the question.
        options: The choices of a select or dropdown problem.
        answers: The correct answers of a text or numerical input problem.
        tolerance: How far a numerical answer may be from a correct one.
        zones: The zones of a drag and drop problem.
        items: The items of a drag and drop problem.
        open_response: The assessment of an open response problem.
        hints: The elements holding the hints.
        explanation: The elements holding the explanation shown with the answer.
        weight: The problem's weight.
        attempts: How many attempts a learner has.
        show_answer: When the problem shows its answer.
    """

    model_config = ConfigDict(extra="forbid")

    kind: ProblemKind = Field(description="The kind of problem.")
    stem: list[ElementReference] = Field(min_length=1, description="The elements holding the question.")
    options: list[ProblemOption] = Field(
        default=[], description="Only for single_select, multiple_select and dropdown: the choices."
    )
    answers: list[ProblemAnswer] = Field(
        default=[], description="Only for text_input and numerical_input: the correct answers."
    )
    tolerance: CitedText | None = Field(
        default=None, description="Only for numerical_input: how far an answer may be from a correct one."
    )
    zones: list[DragAndDropZone] = Field(default=[], description="Only for drag_and_drop: the zones.")
    items: list[DragAndDropItem] = Field(default=[], description="Only for drag_and_drop: the items.")
    open_response: OpenResponseSpec | None = Field(
        default=None,
        description="Required for open_response and only for it: what learners submit, the rubric and who assesses. "
        "An open_response problem has no options, answers, tolerance, zones, items, hints, explanation, weight, "
        "attempts or show_answer.",
    )
    hints: list[ElementReference] = Field(default=[], description="The elements holding the hints.")
    explanation: list[ElementReference] = Field(
        default=[], description="The elements holding the explanation shown with the answer."
    )
    weight: CitedNumber | None = Field(default=None, description="The problem's weight, when the storyboard gives it.")
    attempts: CitedNumber | None = Field(
        default=None, description="How many attempts a learner has, when the storyboard gives it."
    )
    show_answer: CitedShowAnswer | None = Field(
        default=None, description="When the problem shows its answer, when the storyboard says so."
    )

    @model_validator(mode="after")
    def _check_problem(self) -> Self:
        """Check that every part fits the problem's kind and that the problem's numbers are in range.

        Returns:
            The problem, unchanged.

        Raises:
            ValueError: A part belongs to another kind, a rule of the kind is broken, or a number is out of range.
        """
        _check_open_response_has_no_other_parts(self)
        _check_parts_fit_kind(self)
        _check_options(self)
        _check_zones(self)
        _check_whole_number(self.attempts, "attempts", 1)
        _check_at_least(self.weight, "weight", 0)
        return self


def _check_parts_fit_kind(problem: ProblemSpec) -> None:
    """Check that each part of a problem belongs to the problem's kind.

    Args:
        problem: The problem to check.

    Raises:
        ValueError: A part belongs to another kind of problem.
    """
    if problem.options and problem.kind not in _OPTION_KINDS:
        raise ValueError("options belong only to single_select, multiple_select and dropdown problems")
    if problem.answers and problem.kind not in _ANSWER_KINDS:
        raise ValueError("answers belong only to text_input and numerical_input problems")
    if problem.tolerance is not None and problem.kind != ProblemKind.NUMERICAL_INPUT:
        raise ValueError("a tolerance belongs only to numerical_input problems")
    if (problem.zones or problem.items) and problem.kind != ProblemKind.DRAG_AND_DROP:
        raise ValueError("zones and items belong only to drag_and_drop problems")
    if problem.open_response is not None and problem.kind != ProblemKind.OPEN_RESPONSE:
        raise ValueError("open_response belongs only to open_response problems")
    if problem.open_response is None and problem.kind == ProblemKind.OPEN_RESPONSE:
        raise ValueError("an open_response problem needs its open_response")


def _check_open_response_has_no_other_parts(problem: ProblemSpec) -> None:
    """Check that an open response problem has none of the parts of the other kinds.

    Args:
        problem: The problem to check.

    Raises:
        ValueError: An open response problem has a part that belongs to another kind of problem.
    """
    if problem.kind != ProblemKind.OPEN_RESPONSE:
        return
    for part in _OPEN_RESPONSE_REFUSED_PARTS:
        if getattr(problem, part):
            raise ValueError(f"an open_response problem has no {part}")


def _check_options(problem: ProblemSpec) -> None:
    """Check that a single answer problem has at most one correct option.

    Args:
        problem: The problem to check.

    Raises:
        ValueError: A single_select or dropdown problem has more than one correct option.
    """
    correct = [option for option in problem.options if option.correct]
    if problem.kind in _SINGLE_ANSWER_KINDS and len(correct) > 1:
        raise ValueError("a single_select or dropdown problem has one correct option")


def _check_zones(problem: ProblemSpec) -> None:
    """Check that zone keys are unique and every item names zones of the problem.

    Args:
        problem: The problem to check.

    Raises:
        ValueError: A zone key is used twice, or an item names a zone the problem does not have.
    """
    zone_keys: set[str] = set()
    for zone in problem.zones:
        if zone.key in zone_keys:
            raise ValueError(f"zone key '{zone.key}' is used twice")
        zone_keys.add(zone.key)
    for item in problem.items:
        for key in item.zone_keys:
            if key not in zone_keys:
                raise ValueError(f"item names zone key '{key}', which the problem does not have")


def _check_whole_number(number: CitedNumber | None, field: str, minimum: int) -> None:
    """Check that a cited number is a whole number of at least a minimum.

    Args:
        number: The cited number, or None when there is none to check.
        field: The field's name, for the error message.
        minimum: The smallest value allowed.

    Raises:
        ValueError: The number is fractional or below the minimum.
    """
    if number is not None and (number.value != int(number.value) or number.value < minimum):
        raise ValueError(f"{field} must be a whole number of at least {minimum}")


def _check_at_least(number: CitedNumber | None, field: str, minimum: float) -> None:
    """Check that a cited number is at least a minimum.

    Args:
        number: The cited number, or None when there is none to check.
        field: The field's name, for the error message.
        minimum: The smallest value allowed.

    Raises:
        ValueError: The number is below the minimum.
    """
    if number is not None and number.value < minimum:
        raise ValueError(f"{field} must be at least {minimum}")


def _check_percentage(number: CitedNumber, field: str) -> None:
    """Check that a cited number is a percentage between 0 and 100.

    Args:
        number: The cited number.
        field: The field's name, for the error message.

    Raises:
        ValueError: The number is below 0 or above 100.
    """
    if not 0 <= number.value <= 100:
        raise ValueError(f"{field} must be between 0 and 100")


class OutlineNode(BaseModel):
    """A part of the course outline.

    Attributes:
        key: The node's key, unique in the outline.
        title: The element holding the node's title, or None.
        placeholder_title: A title the agent makes up, only when the storyboard gives none.
        instruction_id: The id of the instruction element that asks for this node's reuse or order, or None.
    """

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, description="A key for this node, unique in the whole outline.")
    title: ElementReference | None = Field(default=None, description="The element holding this node's title.")
    placeholder_title: str | None = Field(
        default=None,
        min_length=1,
        description="Only when the storyboard gives no title: a short title. The check flags it.",
    )
    instruction_id: str | None = Field(
        default=None, description="The id of the instruction element that asks for this node's reuse or order."
    )

    @model_validator(mode="after")
    def _check_not_both_titles(self) -> Self:
        """Check that the node does not hold a title and a placeholder title together.

        Returns:
            The node, unchanged.

        Raises:
            ValueError: The node has both a title and a placeholder title.
        """
        if self.title is not None and self.placeholder_title is not None:
            raise ValueError("give a title from the storyboard or a placeholder title, not both")
        return self


class TitledNode(OutlineNode):
    """An outline node that must have a title: a section, a subsection or a unit."""

    @model_validator(mode="after")
    def _check_has_title(self) -> Self:
        """Check that the node holds a title or a placeholder title.

        Returns:
            The node, unchanged.

        Raises:
            ValueError: The node has neither a title nor a placeholder title.
        """
        if self.title is None and self.placeholder_title is None:
            raise ValueError("give a title from the storyboard or a placeholder title")
        return self


class TextComponent(OutlineNode):
    """A text component.

    Attributes:
        type: Always `text`.
        content: The elements whose text the component holds, in order.
    """

    type: Literal["text"] = Field(description="Always 'text'.")
    content: list[ElementReference] = Field(description="The elements whose text the component holds, in order.")


class VideoComponent(OutlineNode):
    """A video component.

    Attributes:
        type: Always `video`.
        video: The video link element.
    """

    type: Literal["video"] = Field(description="Always 'video'.")
    video: ElementReference = Field(description="The video link element.")


class ProblemComponent(OutlineNode):
    """A problem component.

    Attributes:
        type: Always `problem`.
        problem: The problem's parts.
    """

    type: Literal["problem"] = Field(description="Always 'problem'.")
    problem: ProblemSpec = Field(description="The problem's parts.")


OutlineComponent = Annotated[TextComponent | VideoComponent | ProblemComponent, Field(discriminator="type")]


class Unit(TitledNode):
    """A unit of a subsection.

    Attributes:
        components: The unit's components, in order.
        discussion: The element that asks for a discussion in this unit, when the storyboard asks for one.
    """

    components: list[OutlineComponent] = Field(description="The unit's components, in order.")
    discussion: ElementReference | None = Field(
        default=None,
        description="The element that asks for a discussion in this unit, when the storyboard asks for one.",
    )


class Subsection(TitledNode):
    """A subsection of a section.

    Attributes:
        units: The subsection's units, in order.
        graded_as: The assignment type the subsection counts as, or None when it is not graded.
        start: When the subsection is released.
        due: When the subsection is due.
    """

    units: list[Unit] = Field(description="The subsection's units, in order.")
    graded_as: CitedText | None = Field(default=None, description="The name of the assignment type it counts as.")
    start: CitedDate | None = Field(default=None, description="When the subsection is released.")
    due: CitedDate | None = Field(default=None, description="When the subsection is due.")


class Section(TitledNode):
    """A section of the course.

    Attributes:
        subsections: The section's subsections, in order.
        start: When the section is released.
    """

    subsections: list[Subsection] = Field(description="The section's subsections, in order.")
    start: CitedDate | None = Field(default=None, description="When the section is released.")


class CourseSettings(BaseModel):
    """The course's own details.

    Attributes:
        title: The element holding the course title.
        start: When the course starts.
        end: When the course ends.
        enrollment_start: When enrollment opens.
        enrollment_end: When enrollment closes.
        short_description: The elements holding the short description.
        overview: The elements holding the overview.
        effort: The effort the course asks of a learner.
        language: The language of the course.
        pacing: How learners pace the course.
    """

    model_config = ConfigDict(extra="forbid")

    title: ElementReference = Field(description="The element holding the course title.")
    start: CitedDate | None = Field(default=None, description="When the course starts.")
    end: CitedDate | None = Field(default=None, description="When the course ends.")
    enrollment_start: CitedDate | None = Field(default=None, description="When enrollment opens.")
    enrollment_end: CitedDate | None = Field(default=None, description="When enrollment closes.")
    short_description: list[ElementReference] = Field(default=[], description="The elements of the short description.")
    overview: list[ElementReference] = Field(default=[], description="The elements of the course overview.")
    effort: CitedText | None = Field(default=None, description="The effort the course asks, as the source writes it.")
    language: CitedText | None = Field(default=None, description="The course language, as the source writes it.")
    pacing: CitedPacing | None = Field(default=None, description="Whether the course is self or instructor paced.")


class AssignmentType(BaseModel):
    """A kind of graded work and its share of the grade.

    Attributes:
        name: The assignment type's name.
        weight: The share of the final grade, as a percentage.
        drop_count: How many of the lowest scores are dropped.
    """

    model_config = ConfigDict(extra="forbid")

    name: CitedText = Field(description="The assignment type's name, such as 'Homework'.")
    weight: CitedNumber = Field(description="Its share of the final grade, as a percentage.")
    drop_count: CitedNumber | None = Field(default=None, description="How many lowest scores are dropped.")

    @model_validator(mode="after")
    def _check_numbers(self) -> Self:
        """Check that the weight is a percentage and the drop count a whole number.

        Returns:
            The assignment type, unchanged.

        Raises:
            ValueError: The weight is outside 0-100, or the drop count is fractional or negative.
        """
        _check_percentage(self.weight, "weight")
        _check_whole_number(self.drop_count, "drop_count", 0)
        return self


class GradeCutoff(BaseModel):
    """The lowest grade that earns a label.

    Attributes:
        label: The grade's label, such as 'Pass'.
        minimum: The lowest percentage that earns the label.
    """

    model_config = ConfigDict(extra="forbid")

    label: CitedText = Field(description="The grade's label, such as 'Pass'.")
    minimum: CitedNumber = Field(description="The lowest percentage that earns the label.")

    @model_validator(mode="after")
    def _check_minimum(self) -> Self:
        """Check that the minimum is a percentage.

        Returns:
            The cutoff, unchanged.

        Raises:
            ValueError: The minimum is outside 0-100.
        """
        _check_percentage(self.minimum, "minimum")
        return self


class GradingPolicy(BaseModel):
    """How the course is graded.

    Attributes:
        assignment_types: The kinds of graded work.
        cutoffs: The grade cutoffs.
    """

    model_config = ConfigDict(extra="forbid")

    assignment_types: list[AssignmentType] = Field(description="The kinds of graded work.")
    cutoffs: list[GradeCutoff] = Field(description="The grade cutoffs.")


def get_nodes(sections: list[Section]) -> list[OutlineNode]:
    """Get every node of the sections, in outline order.

    Args:
        sections: The sections to walk.

    Returns:
        The sections, subsections, units and components.
    """
    nodes: list[OutlineNode] = []
    for section in sections:
        nodes.append(section)
        for subsection in section.subsections:
            nodes.append(subsection)
            for unit in subsection.units:
                nodes.append(unit)
                nodes.extend(unit.components)
    return nodes


def _get_subsections(sections: list[Section]) -> list[Subsection]:
    """Get every subsection of the sections, in outline order.

    Args:
        sections: The sections to walk.

    Returns:
        The subsections of every section.
    """
    return [subsection for section in sections for subsection in section.subsections]


class CourseOutline(BaseModel):
    """The course an agent proposes to build, written as references to the storyboards.

    Attributes:
        writer: The name of the publishing plugin, such as `openedx`.
        identity: The course's identity, when the author gave it.
        storyboard_revisions: The storyboard revisions the outline was written from, in attachment order.
        settings: The course's own details.
        grading: The grading policy, when the storyboards give one.
        sections: The course's sections, in order.
        instructions: The storyboard elements that instruct Sparkth.
        flags: What needs the author's attention.
        author_time_zone: The IANA name of the author's time zone, set from the author's request and never by the agent.
    """

    model_config = ConfigDict(extra="forbid")

    writer: str = Field(description="The name of the plugin that publishes the course, such as 'openedx'.")
    identity: CourseIdentity | None = Field(
        default=None, description="The course identity, only as the author gave it."
    )
    storyboard_revisions: list[StoryboardRevision] = Field(
        description="The revision of each storyboard read, in the order the storyboards were attached."
    )
    settings: CourseSettings = Field(description="The course's own details.")
    grading: GradingPolicy | None = Field(
        default=None, description="The grading policy, when the storyboards give one."
    )
    sections: list[Section] = Field(description="The course's sections, in order.")
    instructions: list[Instruction] = Field(default=[], description="The elements that instruct Sparkth.")
    flags: list[StoryboardFlag] = Field(default=[], description="What needs the author's attention.")
    # Set from the author's request, never by the agent, so it stays out of the schema the agent is shown.
    author_time_zone: SkipJsonSchema[str | None] = None

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        """Check that the outline's keys are unique and every reference inside it resolves.

        Returns:
            The outline, unchanged.

        Raises:
            ValueError: A key is used twice, or a flag, instruction or grade names something the outline lacks.
        """
        _check_node_keys_unique(self)
        _check_flags_name_nodes(self)
        _check_instructions_listed(self)
        _check_graded_as_defined(self)
        return self


def _check_node_keys_unique(outline: CourseOutline) -> None:
    """Check that no node key is used twice in the outline.

    Args:
        outline: The outline to check.

    Raises:
        ValueError: A node key is used twice.
    """
    seen: set[str] = set()
    for node in get_nodes(outline.sections):
        if node.key in seen:
            raise ValueError(f"node key '{node.key}' is used twice")
        seen.add(node.key)


def _check_flags_name_nodes(outline: CourseOutline) -> None:
    """Check that every flag that names a node names one of the outline.

    Args:
        outline: The outline to check.

    Raises:
        ValueError: A flag names a node key or a kept node key the outline does not have.
    """
    keys = {node.key for node in get_nodes(outline.sections)}
    for flag in outline.flags:
        if flag.node_key is not None and flag.node_key not in keys:
            raise ValueError(f"flag names node key '{flag.node_key}', which the outline does not have")
        if flag.kept_node_key is not None and flag.kept_node_key not in keys:
            raise ValueError(f"flag names kept node key '{flag.kept_node_key}', which the outline does not have")


def _check_instructions_listed(outline: CourseOutline) -> None:
    """Check that every instruction a node cites is listed in the outline.

    Args:
        outline: The outline to check.

    Raises:
        ValueError: A node cites an instruction the outline does not list.
    """
    listed = {instruction.element_id for instruction in outline.instructions}
    for node in get_nodes(outline.sections):
        if node.instruction_id is not None and node.instruction_id not in listed:
            raise ValueError(
                f"node '{node.key}' cites instruction '{node.instruction_id}', which the outline does not list"
            )


def _check_graded_as_defined(outline: CourseOutline) -> None:
    """Check that every subsection is graded as an assignment type the grading policy defines.

    Args:
        outline: The outline to check.

    Raises:
        ValueError: A subsection is graded as an assignment type the outline's grading does not define.
    """
    grading = outline.grading
    defined = {kind.name.value for kind in grading.assignment_types} if grading is not None else set()
    for subsection in _get_subsections(outline.sections):
        if subsection.graded_as is not None and subsection.graded_as.value not in defined:
            names = ", ".join(f"'{name}'" for name in sorted(defined))
            choice = f": grade it as one of {names}, exactly as written" if names else ""
            raise ValueError(
                f"subsection '{subsection.key}' is graded as '{subsection.graded_as.value}', "
                f"which the grading policy does not define{choice}"
            )


class SourcedText(BaseModel):
    """A text value with the storyboard text it was taken from.

    Attributes:
        value: The text value.
        source_text: The storyboard text that states the value.
    """

    value: str
    source_text: str


class SourcedNumber(BaseModel):
    """A number with the storyboard text it was taken from.

    Attributes:
        value: The number.
        source_text: The storyboard text that states the number.
    """

    value: float
    source_text: str


class SourcedDate(BaseModel):
    """A date and time with the storyboard text it was taken from.

    Attributes:
        value: The date and time, always with a time zone.
        source_text: The storyboard text that states the date.
    """

    value: datetime
    source_text: str


class ResolvedOption(BaseModel):
    """A choice of a select or dropdown problem, with its text copied from the storyboard.

    Attributes:
        text: The choice's plain text.
        html: The choice's HTML.
        correct: Whether the choice is correct.
        correct_source_text: The storyboard text that says the choice is correct, or None.
        feedback_html: The HTML of the choice's feedback, or None.
    """

    text: str
    html: str
    correct: bool
    correct_source_text: str | None = None
    feedback_html: str | None = None


class ResolvedAnswer(BaseModel):
    """A correct answer of an input problem, copied from the storyboard.

    Attributes:
        text: The answer as the storyboard writes it.
    """

    text: str


class ResolvedZone(BaseModel):
    """A drag and drop zone, with its title copied from the storyboard.

    Attributes:
        key: The zone's key.
        title: The zone's title.
    """

    key: str
    title: str


class ResolvedItem(BaseModel):
    """A drag and drop item, with its text copied from the storyboard.

    Attributes:
        text: The item's text.
        zone_keys: The keys of the zones the item belongs in.
    """

    text: str
    zone_keys: list[str]


class ResolvedRubricOption(BaseModel):
    """A level of a rubric criterion, with its texts copied from the storyboard.

    Attributes:
        label: The option's name.
        points: The points the option earns.
        explanation: The option's explanation, or an empty string when the storyboard gives none.
    """

    label: str
    points: int
    explanation: str


class ResolvedRubricCriterion(BaseModel):
    """A rubric criterion, with its texts copied from the storyboard.

    Attributes:
        label: The criterion's name.
        prompt: What the criterion asks about, or an empty string when the storyboard gives none.
        options: The levels a response can earn.
    """

    label: str
    prompt: str
    options: list[ResolvedRubricOption]


class ResolvedAssessmentStep(BaseModel):
    """One way an open response is assessed.

    Attributes:
        kind: Who assesses the response.
        must_grade: How many responses of others a learner assesses, for a peer step.
        must_be_graded_by: How many peers assess a learner's response, for a peer step.
        start: When the step opens.
        due: When the step is due.
    """

    kind: AssessmentStepKind
    must_grade: int | None = None
    must_be_graded_by: int | None = None
    start: SourcedDate | None = None
    due: SourcedDate | None = None


class ResolvedOpenResponse(BaseModel):
    """An open response with every part copied from the storyboard.

    Attributes:
        text_response: Whether learners write a text response, or None when they do not.
        file_upload_response: Whether learners upload a file, or None when they do not.
        file_types: The file types a learner may upload.
        criteria: What a response is assessed on.
        steps: How the response is assessed, in order.
        submission_start: When submissions open.
        submission_due: When submissions close.
    """

    text_response: ResponseRequirement | None
    file_upload_response: ResponseRequirement | None
    file_types: list[str]
    criteria: list[ResolvedRubricCriterion]
    steps: list[ResolvedAssessmentStep]
    submission_start: SourcedDate | None = None
    submission_due: SourcedDate | None = None


class ResolvedProblem(BaseModel):
    """A problem with every part copied from the storyboard.

    Attributes:
        kind: The kind of problem.
        stem_html: The question's HTML.
        options: The choices of a select or dropdown problem.
        answers: The correct answers of an input problem.
        tolerance: How far a numerical answer may be from a correct one.
        tolerance_source_text: The storyboard text that states the tolerance, or None.
        zones: The zones of a drag and drop problem.
        items: The items of a drag and drop problem.
        open_response: The assessment of an open response problem.
        hints_html: The HTML of each hint.
        explanation_html: The HTML of the explanation, or None.
        weight: The problem's weight.
        attempts: How many attempts a learner has.
        show_answer: When the problem shows its answer.
    """

    kind: ProblemKind
    stem_html: str
    options: list[ResolvedOption] = []
    answers: list[ResolvedAnswer] = []
    tolerance: str | None = None
    tolerance_source_text: str | None = None
    zones: list[ResolvedZone] = []
    items: list[ResolvedItem] = []
    open_response: ResolvedOpenResponse | None = None
    hints_html: list[str] = []
    explanation_html: str | None = None
    weight: SourcedNumber | None = None
    attempts: SourcedNumber | None = None
    show_answer: ShowAnswerRule | None = None


class NodeSchedule(BaseModel):
    """The release, due date and grading of a section or subsection.

    Attributes:
        start: When the node is released.
        due: When the node is due.
        graded_as: The assignment type the node counts as.
    """

    start: SourcedDate | None = None
    due: SourcedDate | None = None
    graded_as: SourcedText | None = None


class ResolvedCourseDetails(BaseModel):
    """The course's own details with their texts copied from the storyboard.

    Attributes:
        start: When the course starts.
        end: When the course ends.
        enrollment_start: When enrollment opens.
        enrollment_end: When enrollment closes.
        short_description: The short description's text.
        overview_html: The overview's HTML.
        effort: The effort the course asks of a learner.
        language: The language of the course.
        pacing: How learners pace the course.
        pacing_source_text: The storyboard text that states the pacing, or None.
    """

    start: SourcedDate | None = None
    end: SourcedDate | None = None
    enrollment_start: SourcedDate | None = None
    enrollment_end: SourcedDate | None = None
    short_description: str | None = None
    overview_html: str | None = None
    effort: SourcedText | None = None
    language: SourcedText | None = None
    pacing: CoursePacing | None = None
    pacing_source_text: str | None = None


class ResolvedAssignmentType(BaseModel):
    """A kind of graded work and its share of the grade.

    Attributes:
        name: The assignment type's name.
        weight: The share of the final grade, in percent.
        weight_source_text: The storyboard text that states the weight, or None.
        drop_count: How many of the lowest scores are dropped.
        graded_count: How many subsections the course grades as this type, or None when the writer counts the
            subsections it is given.
    """

    name: str
    weight: float
    weight_source_text: str | None = None
    drop_count: int = 0
    graded_count: int | None = None


class ResolvedGradeCutoff(BaseModel):
    """The lowest grade that earns a label.

    Attributes:
        label: The grade's label.
        minimum: The lowest percentage that earns the label.
        minimum_source_text: The storyboard text that states the minimum, or None.
    """

    label: str
    minimum: float
    minimum_source_text: str | None = None


class ResolvedGradingPolicy(BaseModel):
    """How the course is graded, with its texts copied from the storyboard.

    Attributes:
        assignment_types: The kinds of graded work.
        cutoffs: The grade cutoffs.
    """

    assignment_types: list[ResolvedAssignmentType]
    cutoffs: list[ResolvedGradeCutoff]


class CourseChange(BaseModel):
    """One change a writer applies to a course.

    Attributes:
        action: What the change does.
        node_key: The key of the outline node the change is for.
        kind: The kind of course part the change touches.
        parent_key: The key of the parent node; None for a section and for course settings.
        position: The index among the parent's children.
        title: The node's title.
        html: The HTML of a text or video component.
        video_url: The embed URL of a video component, inside the HTML.
        problem: The problem of a problem component.
        schedule: The release, due date and grading of a section or subsection.
        discussion_enabled: Whether a unit opens its in-context discussion; true only when the storyboard asks for one.
        discussion_source_text: The storyboard text that asks for the unit's discussion, or None.
        course_details: The course's own details.
        grading: The course's grading policy.
        files: The element ids of the images the HTML carries as placeholders.
        locator: The block an update, move or delete targets; None for an add.
        parent_locator: An existing parent block; None when the parent is added in the same batch.
        fingerprint: The fingerprint saved when Sparkth last wrote the block.
    """

    action: ChangeAction
    node_key: str
    kind: CourseNodeKind
    parent_key: str | None = None
    position: int | None = None
    title: str | None = None
    html: str | None = None
    video_url: str | None = None
    problem: ResolvedProblem | None = None
    schedule: NodeSchedule | None = None
    discussion_enabled: bool | None = None
    discussion_source_text: str | None = None
    course_details: ResolvedCourseDetails | None = None
    grading: ResolvedGradingPolicy | None = None
    files: list[str] = []
    locator: str | None = None
    parent_locator: str | None = None
    fingerprint: str | None = None


class AppliedChange(BaseModel):
    """How one change stands once a writer has applied it.

    Attributes:
        node_key: The key of the outline node the change was for.
        status: Whether the change was applied, differs from the draft, could not be verified or failed.
        locator: The block the change created or touched, or None.
        fingerprint: The fingerprint of the block as written, or None.
        message: Why the change differs, is not verified or failed, or None.
    """

    node_key: str
    status: AppliedChangeStatus
    locator: str | None = None
    fingerprint: str | None = None
    message: str | None = None


class FailedNode(BaseModel):
    """A part of the course whose change failed.

    Attributes:
        key: The key of the outline node.
        reason: Why the writer could not build it, or None when it gave no reason.
    """

    key: str = Field(min_length=1, description="The key of the outline node whose change failed.")
    reason: str | None = Field(default=None, description="Why the writer could not build it, when it said.")


class StoryboardResult(BaseModel):
    """What a storyboard tool reports back to the agent.

    Attributes:
        course_key: The created course's key, or None.
        studio_url: The address of the course outline in the authoring app, or None.
        sections: How many sections were created.
        subsections: How many subsections were created.
        units: How many units were created.
        components: How many components were created.
        not_created: The nodes whose change failed, each with its reason when the writer gave one.
        differs: The node keys created, but whose draft was changed in the authoring app.
        not_verified: The node keys written, but whose block could not be read back to be checked.
        review_later_count: How many review-later flags the course card lists.
        critical_questions: The question of each critical flag, for the author to answer before the course goes on.
        missing_course_identity: The identity parts the author has not given.
        requested_lms: The LMS the author named, when no usable course writer builds in it.
        supported_lms: The LMSs storyboards can be built in for this author, when the agent must choose one.
        needs_attached_storyboards: Whether no storyboard is attached.
        update_requested: Whether the author asked to update a course from a storyboard, which is not available yet.
        problem: Why no course was built, in a sentence, when no other field says it.
    """

    course_key: str | None = None
    studio_url: str | None = None
    sections: int = 0
    subsections: int = 0
    units: int = 0
    components: int = 0
    not_created: list[FailedNode] = []
    differs: list[str] = []
    not_verified: list[str] = []
    review_later_count: int = 0
    critical_questions: list[str] = []
    missing_course_identity: list[Literal["org", "number", "run"]] = []
    requested_lms: str | None = None
    supported_lms: list[str] = []
    needs_attached_storyboards: bool = False
    update_requested: bool = False
    problem: str | None = None
