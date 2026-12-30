"""Builders shared by the Open edX plugin's tests."""

from sparkth.plugins.storyboard.lib import ProblemKind
from sparkth.plugins.storyboard.lib.schemas import ResolvedAnswer, ResolvedOption, ResolvedProblem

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
