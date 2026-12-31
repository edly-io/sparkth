"""The ``openassessment`` fields built from a resolved open response problem."""

import json
from datetime import timedelta, timezone

import pytest

from sparkth.plugins.openedx.exceptions import ProblemNotBuilt
from sparkth.plugins.openedx.studio.open_response import get_open_response_metadata, get_open_response_nullout
from sparkth.plugins.openedx.tests.helpers import create_date, create_open_response_problem, create_problem
from sparkth.plugins.storyboard.lib import AssessmentStepKind, ProblemKind, ResponseRequirement
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    ResolvedAssessmentStep,
    ResolvedRubricCriterion,
    ResolvedRubricOption,
    SourcedDate,
)


def create_step(kind: AssessmentStepKind, **fields: object) -> ResolvedAssessmentStep:
    """Create an assessment step of ``kind``, with the two numbers a peer step needs."""
    numbers = {"must_grade": 3, "must_be_graded_by": 2} if kind == AssessmentStepKind.PEER else {}
    return ResolvedAssessmentStep.model_validate({"kind": kind, **numbers, **fields})


def create_criterion(
    label: str = "Clarity",
    option_label: str = "Clear",
    prompt: str = "Is it easy to follow?",
    explanation: str = "",
) -> ResolvedRubricCriterion:
    """Create a rubric criterion of one option."""
    option = ResolvedRubricOption(label=option_label, points=1, explanation=explanation)
    return ResolvedRubricCriterion(label=label, prompt=prompt, options=[option])


def test_a_staff_graded_file_upload_has_exact_metadata() -> None:
    """FC1 and FC7: the prompt and rubric are the storyboard's, and only the set values are sent."""
    problem = create_open_response_problem()

    metadata = get_open_response_metadata(problem, "Notebook")

    assert metadata == {
        "display_name": "Notebook",
        "title": "Notebook",
        "prompt": json.dumps([{"description": "<p>Submit your notebook.</p>"}]),
        "prompts_type": "html",
        "rubric_criteria": [
            {
                "order_num": 0,
                "name": "criterion-0",
                "label": "Clarity",
                "prompt": "Is it easy to follow?",
                "feedback": "disabled",
                "options": [
                    {
                        "order_num": 0,
                        "name": "option-0",
                        "label": "Unclear",
                        "points": 0,
                        "explanation": "The reader cannot follow it.",
                    },
                    {"order_num": 1, "name": "option-1", "label": "Clear", "points": 2, "explanation": ""},
                ],
            }
        ],
        "rubric_assessments": [{"name": "staff-assessment", "start": None, "due": None, "required": True}],
        "text_response_raw": "",
        "file_upload_response_raw": "required",
        "file_upload_type_raw": "custom",
        "white_listed_file_types": ["ipynb", "pdf"],
        "submission_due": "2027-01-10T09:00:00Z",
    }


def test_a_text_only_response_has_no_file_upload_fields() -> None:
    problem = create_open_response_problem(
        text_response=ResponseRequirement.OPTIONAL, file_upload_response=None, file_types=[]
    )

    metadata = get_open_response_metadata(problem, "Essay")

    assert metadata["text_response_raw"] == "optional"
    assert not {"file_upload_response_raw", "file_upload_type_raw", "white_listed_file_types"} & metadata.keys()


def test_a_submission_start_is_sent_with_its_due_date() -> None:
    problem = create_open_response_problem(submission_start=create_date(2))

    metadata = get_open_response_metadata(problem, "Essay")

    assert metadata["submission_start"] == "2027-01-02T09:00:00Z"
    assert metadata["submission_due"] == "2027-01-10T09:00:00Z"


def test_peer_then_staff_steps_keep_their_order_and_numbers() -> None:
    steps = [create_step(AssessmentStepKind.PEER), create_step(AssessmentStepKind.STAFF)]
    problem = create_open_response_problem(steps=steps)

    assessments = get_open_response_metadata(problem, "Essay")["rubric_assessments"]

    assert assessments == [
        {
            "name": "peer-assessment",
            "start": None,
            "due": None,
            "must_grade": 3,
            "must_be_graded_by": 2,
            "enable_flexible_grading": False,
            "grading_strategy": "median",
        },
        {"name": "staff-assessment", "start": None, "due": None, "required": True},
    ]


def test_a_self_step_has_only_its_name_and_dates() -> None:
    problem = create_open_response_problem(steps=[create_step(AssessmentStepKind.SELF, due=create_date(20))])

    assessments = get_open_response_metadata(problem, "Essay")["rubric_assessments"]

    assert assessments == [{"name": "self-assessment", "start": None, "due": "2027-01-20T09:00:00Z"}]


def test_step_dates_are_sent_in_utc() -> None:
    """FC7: ORA replaces a date's offset with UTC instead of converting it, so Sparkth converts it."""
    zone = timezone(timedelta(hours=5))
    step = create_step(AssessmentStepKind.SELF, start=create_date(12, 14, zone), due=create_date(20, 14, zone))
    problem = create_open_response_problem(steps=[step], submission_due=None)

    assessment = get_open_response_metadata(problem, "Essay")["rubric_assessments"][0]

    assert (assessment["start"], assessment["due"]) == ("2027-01-12T09:00:00Z", "2027-01-20T09:00:00Z")


def test_file_types_are_normalised_for_ora() -> None:
    problem = create_open_response_problem(file_types=[".IPYNB, .pdf"])

    metadata = get_open_response_metadata(problem, "Essay")

    assert metadata["white_listed_file_types"] == ["ipynb", "pdf"]
    assert metadata["file_upload_type_raw"] == "custom"


def test_a_file_upload_without_types_uses_pdf_and_image() -> None:
    problem = create_open_response_problem(file_types=[])

    metadata = get_open_response_metadata(problem, "Essay")

    assert metadata["file_upload_type_raw"] == "pdf-and-image"
    assert "white_listed_file_types" not in metadata


@pytest.mark.parametrize("file_type", ["exe", ".HTML", "pdf, .jar"])
def test_a_blocked_file_type_is_refused(file_type: str) -> None:
    problem = create_open_response_problem(file_types=[file_type])

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert "blocks" in str(raised.value)


def test_file_types_with_nothing_in_them_are_refused() -> None:
    """Positive control of the file type tests: a type that is neither blocked nor empty is built."""
    problem = create_open_response_problem(file_types=[" , ."])

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert "no file type" in str(raised.value)


def test_file_types_without_a_file_upload_are_refused() -> None:
    problem = create_open_response_problem(file_upload_response=None, text_response=ResponseRequirement.REQUIRED)

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert "file upload" in str(raised.value)


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        (
            [
                create_step(AssessmentStepKind.PEER, start=create_date(8)),
                create_step(AssessmentStepKind.SELF, start=create_date(5)),
            ],
            "starts before",
        ),
        (
            [
                create_step(AssessmentStepKind.PEER, due=create_date(20)),
                create_step(AssessmentStepKind.SELF, due=create_date(15)),
            ],
            "due after",
        ),
        ([create_step(AssessmentStepKind.SELF, start=create_date(20), due=create_date(20))], "does not start before"),
        ([create_step(AssessmentStepKind.SELF, start=create_date(20), due=create_date(15))], "does not start before"),
    ],
)
def test_steps_with_dates_out_of_order_are_refused(steps: list[ResolvedAssessmentStep], message: str) -> None:
    """Review Focus 3: ORA fails every assessment of a block whose step dates break its order."""
    problem = create_open_response_problem(steps=steps, submission_due=None)

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert message in str(raised.value)


def test_steps_with_dates_in_order_are_built() -> None:
    """Positive control of the order tests: the same steps in order, and a gap that a later date fills."""
    steps = [
        create_step(AssessmentStepKind.PEER, start=create_date(5), due=create_date(15)),
        create_step(AssessmentStepKind.SELF, due=create_date(20)),
        create_step(AssessmentStepKind.STAFF),
    ]
    problem = create_open_response_problem(steps=steps, submission_due=None)

    assessments = get_open_response_metadata(problem, "Essay")["rubric_assessments"]

    assert [a["name"] for a in assessments] == ["peer-assessment", "self-assessment", "staff-assessment"]


def test_a_step_due_before_the_submission_due_is_refused() -> None:
    """The submission is the first range ORA orders, so a step cannot be due before it."""
    problem = create_open_response_problem(
        steps=[create_step(AssessmentStepKind.SELF, due=create_date(5))], submission_due=create_date(10)
    )

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert "due after" in str(raised.value)


def test_the_prompt_keeps_the_storyboard_html_as_written() -> None:
    """FC1: non-ASCII text and an ampersand survive the JSON the prompt is sent in."""
    stem = "<p>Café &amp; crème: explain “why”.</p>"
    problem = create_open_response_problem()
    problem = problem.model_copy(update={"stem_html": stem})

    prompt = get_open_response_metadata(problem, "Essay")["prompt"]

    assert json.loads(prompt) == [{"description": stem}]


@pytest.mark.parametrize("kind", [ProblemKind.SINGLE_SELECT, ProblemKind.DRAG_AND_DROP])
def test_a_problem_that_is_not_an_open_response_is_refused(kind: ProblemKind) -> None:
    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(create_problem(kind), "Quiz")

    assert "not an open response" in str(raised.value)


@pytest.mark.parametrize("field", ["criterion", "option"])
def test_a_label_over_the_ora_limit_is_refused(field: str) -> None:
    """FC1: Sparkth never cuts the storyboard's text, so a label ORA cannot assess is refused instead."""
    long = "a" * (MAX_RUBRIC_LABEL_LENGTH + 1)
    criterion = create_criterion(long) if field == "criterion" else create_criterion(option_label=long)
    problem = create_open_response_problem(criteria=[criterion])

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert f"{MAX_RUBRIC_LABEL_LENGTH} characters" in str(raised.value)


@pytest.mark.parametrize("field", ["criterion", "option"])
def test_a_label_at_the_ora_limit_is_built(field: str) -> None:
    """Positive control of the label limit test."""
    exact = "a" * MAX_RUBRIC_LABEL_LENGTH
    criterion = create_criterion(exact) if field == "criterion" else create_criterion(option_label=exact)
    problem = create_open_response_problem(criteria=[criterion])

    assert get_open_response_metadata(problem, "Essay")["rubric_criteria"]


@pytest.mark.parametrize(
    ("start", "due", "cleared"),
    [
        (None, None, ["submission_start", "submission_due"]),
        (None, create_date(10), ["submission_start"]),
        (create_date(2), None, ["submission_due"]),
        (create_date(2), create_date(10), []),
    ],
)
def test_the_submission_dates_a_problem_does_not_set_are_cleared(
    start: SourcedDate | None, due: SourcedDate | None, cleared: list[str]
) -> None:
    """FC7: the block's own defaults are the dates 2001-01-01 and 2029-01-01, so an unset date is set to None."""
    problem = create_open_response_problem(submission_start=start, submission_due=due)

    metadata = get_open_response_metadata(problem, "Essay")

    assert get_open_response_nullout(metadata) == cleared
    assert not set(cleared) & metadata.keys()


@pytest.mark.parametrize("prompt", ["", "  \n "])
def test_a_criterion_with_a_blank_prompt_is_refused(prompt: str) -> None:
    """R35: ORA refuses a blank criterion prompt on every assessment, so the writer never builds one."""
    problem = create_open_response_problem(criteria=[create_criterion(prompt=prompt)])

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert "no prompt" in str(raised.value)


@pytest.mark.parametrize("field", ["prompt", "explanation"])
def test_a_criterion_text_over_the_ora_limit_is_refused(field: str) -> None:
    """R35: ORA stores each of them in a field of 10,000 characters, and saves no more."""
    problem = create_open_response_problem(criteria=[create_criterion(**{field: "a" * 10_001})])

    with pytest.raises(ProblemNotBuilt) as raised:
        get_open_response_metadata(problem, "Essay")

    assert field in str(raised.value)
    assert "longer than the 10000 characters" in str(raised.value)


@pytest.mark.parametrize("field", ["prompt", "explanation"])
def test_a_criterion_text_at_the_ora_limit_is_built(field: str) -> None:
    """Positive control of the limit test."""
    problem = create_open_response_problem(criteria=[create_criterion(**{field: "a" * 10_000})])

    assert get_open_response_metadata(problem, "Essay")["rubric_criteria"]
