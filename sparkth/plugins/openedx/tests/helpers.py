"""Builders shared by the Open edX plugin's tests."""

from datetime import UTC, datetime, tzinfo

from sparkth.plugins.storyboard.lib import AssessmentStepKind, ProblemKind, ResponseRequirement
from sparkth.plugins.storyboard.lib.schemas import (
    ResolvedAnswer,
    ResolvedAssessmentStep,
    ResolvedOpenResponse,
    ResolvedOption,
    ResolvedProblem,
    ResolvedRubricCriterion,
    ResolvedRubricOption,
    SourcedDate,
)

# (text, correct, feedback)
OptionSpec = tuple[str, bool, str | None]


def create_problem(
    kind: ProblemKind,
    options: list[OptionSpec] | None = None,
    answers: list[str] | None = None,
    **fields: object,
) -> ResolvedProblem:
    """Create a resolved problem of ``kind`` whose option html equals its text."""
    resolved_options = [ResolvedOption(text=t, html=t, correct=c, feedback_html=f) for t, c, f in options or []]
    resolved_answers = [ResolvedAnswer(text=a) for a in answers or []]
    return ResolvedProblem.model_validate(
        {
            "kind": kind,
            "stem_html": "<p>What do plants make?</p>",
            "options": resolved_options,
            "answers": resolved_answers,
            **fields,
        }
    )


def create_date(day: int, hour: int = 9, zone: tzinfo = UTC) -> SourcedDate:
    """Create a sourced date, at ``hour`` o'clock in ``zone`` on ``day`` January 2027."""
    return SourcedDate(value=datetime(2027, 1, day, hour, 0, tzinfo=zone), source_text=f"{day} Jan")


def create_open_response_problem(**open_response_fields: object) -> ResolvedProblem:
    """Create an open response problem, staff graded, with a required upload of ipynb and pdf files.

    The rubric holds one criterion of two options, and submissions are due on 10 January 2027.

    Args:
        **open_response_fields: Any field of the open response to set or replace.

    Returns:
        The open response problem.
    """
    unclear = ResolvedRubricOption(label="Unclear", points=0, explanation="The reader cannot follow it.")
    clear = ResolvedRubricOption(label="Clear", points=2, explanation="")
    open_response = ResolvedOpenResponse.model_validate(
        {
            "text_response": None,
            "file_upload_response": ResponseRequirement.REQUIRED,
            "file_types": [".ipynb", ".pdf"],
            "criteria": [
                ResolvedRubricCriterion(label="Clarity", prompt="Is it easy to follow?", options=[unclear, clear])
            ],
            "steps": [ResolvedAssessmentStep(kind=AssessmentStepKind.STAFF)],
            "submission_due": create_date(10),
            **open_response_fields,
        }
    )
    return create_problem(
        ProblemKind.OPEN_RESPONSE, stem_html="<p>Submit your notebook.</p>", open_response=open_response
    )
