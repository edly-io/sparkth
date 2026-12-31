"""The fields of an Open edX open response assessment block, built from a resolved open response problem."""

# This file was generated with LLM assistance.

import json
from datetime import UTC, datetime
from typing import Any

from sparkth.plugins.openedx.exceptions import ProblemNotBuilt
from sparkth.plugins.openedx.studio.dates import get_date_text
from sparkth.plugins.storyboard.lib import AssessmentStepKind, ProblemKind
from sparkth.plugins.storyboard.lib.schemas import (
    MAX_RUBRIC_LABEL_LENGTH,
    ResolvedAssessmentStep,
    ResolvedOpenResponse,
    ResolvedProblem,
    ResolvedRubricCriterion,
    SourcedDate,
)

# The name the block gives each kind of assessment step.
_STEP_NAMES: dict[AssessmentStepKind, str] = {
    AssessmentStepKind.PEER: "peer-assessment",
    AssessmentStepKind.SELF: "self-assessment",
    AssessmentStepKind.STAFF: "staff-assessment",
}

# The block's own defaults for the two peer settings the storyboard does not give.
_PEER_FLEXIBLE_GRADING = False
_PEER_GRADING_STRATEGY = "median"

# The block names its criteria and options itself; they are technical values no learner sees.
_CRITERION_NAME = "criterion-{}"
_OPTION_NAME = "option-{}"

# The preset of file types the block offers when a file upload names none: PDF and image files.
_PDF_AND_IMAGE_FILE_TYPES = "pdf-and-image"

# File extensions the block refuses to accept as uploads. Copied from edx-ora2 ``openassessment/xblock/files_mixin.py``
# (``FILE_EXT_BLACK_LIST``, tag v6.17.2).
_FILE_EXT_BLACK_LIST = frozenset(
    {
        "exe", "msi", "app", "dmg", "com", "pif", "application", "gadget",
        "msp", "scr", "hta", "cpl", "msc", "jar", "bat", "cmd", "vb", "vbs",
        "jse", "ws", "wsf", "wsc", "wsh", "scf", "lnk", "inf", "reg", "ps1",
        "ps1xml", "ps2", "ps2xml", "psc1", "psc2", "msh", "msh1", "msh2", "mshxml",
        "msh1xml", "msh2xml", "action", "apk", "bin", "command", "csh",
        "ins", "inx", "ipa", "isu", "job", "mst", "osx", "out", "paf", "prg",
        "rgs", "run", "sct", "shb", "shs", "u3p", "vbscript", "vbe", "workflow",
        "htm", "html",
    }
)  # fmt: skip

# The fields that hold the submission dates. The block's own defaults for them are real dates, 2001-01-01 and
# 2029-01-01 (edx-ora2 ``openassessment/xblock/utils/defaults.py``), so a date the problem does not set is cleared.
_SUBMISSION_DATE_FIELDS = ("submission_start", "submission_due")

# The most characters of a label a refusal quotes.
_LABEL_QUOTE_LENGTH = 40

# The most characters ORA keeps in a criterion's prompt and in an option's explanation. Copied from edx-ora2
# ``openassessment/assessment/models/base.py`` (``Criterion.prompt`` and ``CriterionOption.explanation``, tag v6.17.2).
_MAX_RUBRIC_TEXT_LENGTH = 10_000

# The first and last moments the block's date rules compare against when a date is not set.
_DISTANT_PAST = datetime.min.replace(tzinfo=UTC)
_DISTANT_FUTURE = datetime.max.replace(tzinfo=UTC)


def _get_date_text_or_none(date: SourcedDate | None) -> str | None:
    """Get a date as the text the block takes, or None when it is not set."""
    return None if date is None else get_date_text(date)


def _create_criteria(criteria: list[ResolvedRubricCriterion]) -> list[dict[str, Any]]:
    """Create the rubric criteria, each with its options, in the storyboard's order."""
    return [
        {
            "order_num": criterion_index,
            "name": _CRITERION_NAME.format(criterion_index),
            "label": criterion.label,
            "prompt": criterion.prompt,
            "feedback": "disabled",
            "options": [
                {
                    "order_num": option_index,
                    "name": _OPTION_NAME.format(option_index),
                    "label": option.label,
                    "points": option.points,
                    "explanation": option.explanation,
                }
                for option_index, option in enumerate(criterion.options)
            ],
        }
        for criterion_index, criterion in enumerate(criteria)
    ]


def _create_step(step: ResolvedAssessmentStep) -> dict[str, Any]:
    """Create one assessment step, with the settings its kind has."""
    fields: dict[str, Any] = {
        "name": _STEP_NAMES[step.kind],
        "start": _get_date_text_or_none(step.start),
        "due": _get_date_text_or_none(step.due),
    }
    if step.kind == AssessmentStepKind.PEER:
        fields |= {
            "must_grade": step.must_grade,
            "must_be_graded_by": step.must_be_graded_by,
            "enable_flexible_grading": _PEER_FLEXIBLE_GRADING,
            "grading_strategy": _PEER_GRADING_STRATEGY,
        }
    if step.kind == AssessmentStepKind.STAFF:
        fields["required"] = True
    return fields


def _get_normalised_file_types(file_types: list[str]) -> list[str]:
    """Get the file types as the block keeps them: lowercase, with no dots or spaces around, one per comma."""
    parts = (part.strip().strip(".").strip().lower() for text in file_types for part in text.split(","))
    return [part for part in parts if part]


def _get_file_upload_fields(open_response: ResolvedOpenResponse) -> dict[str, Any]:
    """Get the fields of a file upload response, or none when learners upload no file.

    Raises:
        ProblemNotBuilt: When file types are given without a file upload, they name nothing, or one is blocked.
    """
    if open_response.file_upload_response is None:
        if open_response.file_types:
            raise ProblemNotBuilt("An open response with file types needs a file upload response")
        return {}
    fields: dict[str, Any] = {"file_upload_response_raw": open_response.file_upload_response.value}
    if not open_response.file_types:
        return fields | {"file_upload_type_raw": _PDF_AND_IMAGE_FILE_TYPES}
    file_types = _get_normalised_file_types(open_response.file_types)
    if not file_types:
        raise ProblemNotBuilt("The open response names no file type in its file types")
    blocked = sorted(_FILE_EXT_BLACK_LIST.intersection(file_types))
    if blocked:
        raise ProblemNotBuilt(f"Open edX blocks uploads of the file types: {', '.join(blocked)}")
    return fields | {"file_upload_type_raw": "custom", "white_listed_file_types": file_types}


def _check_labels_fit(criteria: list[ResolvedRubricCriterion]) -> None:
    """Check that no criterion or option label is longer than the block assesses.

    Raises:
        ProblemNotBuilt: When a label is longer, because the block saves it but then fails every assessment.
    """
    labels = [label for criterion in criteria for label in (criterion.label, *(o.label for o in criterion.options))]
    for label in labels:
        if len(label) > MAX_RUBRIC_LABEL_LENGTH:
            raise ProblemNotBuilt(
                f"The rubric label {label[:_LABEL_QUOTE_LENGTH]!r}... is longer than the "
                f"{MAX_RUBRIC_LABEL_LENGTH} characters the block assesses"
            )


def _check_criterion_texts_fit(criteria: list[ResolvedRubricCriterion]) -> None:
    """Check that every criterion has a prompt, and that no prompt or explanation is longer than the block keeps.

    Raises:
        ProblemNotBuilt: When a prompt is blank, which the block refuses on every assessment, or a prompt or an
            explanation is longer, because the block saves it but then fails every assessment.
    """
    for number, criterion in enumerate(criteria, start=1):
        if not criterion.prompt.strip():
            raise ProblemNotBuilt(f"Criterion {number} of the rubric has no prompt, which the block requires")
        texts = {"prompt": criterion.prompt} | {
            f"explanation of option {index}": option.explanation for index, option in enumerate(criterion.options, 1)
        }
        for name, text in texts.items():
            if len(text) > _MAX_RUBRIC_TEXT_LENGTH:
                raise ProblemNotBuilt(
                    f"The {name} of criterion {number} is longer than the {_MAX_RUBRIC_TEXT_LENGTH} characters "
                    "the block keeps"
                )


def _get_filled_moments(dates: list[SourcedDate | None], default: datetime) -> list[datetime]:
    """Get each date as a moment, where a date that is not set takes the one before it, or ``default`` first."""
    moments: list[datetime] = []
    previous = default
    for date in dates:
        previous = previous if date is None else date.value.astimezone(UTC)
        moments.append(previous)
    return moments


def _check_dates_fit(open_response: ResolvedOpenResponse) -> None:
    """Check that the dates of the submission and the steps follow the order the block requires.

    A date that is not set takes the start before it or the due after it, as the block resolves it.

    Raises:
        ProblemNotBuilt: When a range starts before the one before it, is due after the one after it, or does not
            start before its own due date.
    """
    names = ["submission", *(f"{step.kind.value} step" for step in open_response.steps)]
    ranges = [(open_response.submission_start, open_response.submission_due)]
    ranges += [(step.start, step.due) for step in open_response.steps]
    starts = _get_filled_moments([start for start, _ in ranges], _DISTANT_PAST)
    dues = _get_filled_moments([due for _, due in reversed(ranges)], _DISTANT_FUTURE)[::-1]
    for index in range(1, len(ranges)):
        if starts[index] < starts[index - 1]:
            raise ProblemNotBuilt(f"The {names[index]} starts before the {names[index - 1]}")
        if dues[index - 1] > dues[index]:
            raise ProblemNotBuilt(f"The {names[index - 1]} is due after the {names[index]}")
    for name, start, due in zip(names, starts, dues, strict=True):
        if start >= due:
            raise ProblemNotBuilt(f"The {name} does not start before it is due")


def get_open_response_metadata(problem: ResolvedProblem, title: str) -> dict[str, Any]:
    """Get the fields that make an open response assessment block hold an open response problem.

    The block's own validation does not run when Studio saves these fields, so the rules it would apply are
    checked here. A field is set only when the problem sets it.

    Args:
        problem: The resolved open response problem.
        title: The block's title.

    Returns:
        The block's fields: its title, prompt, rubric, assessment steps, responses and the dates that are set.

    Raises:
        ProblemNotBuilt: When the problem is not an open response, a rubric label is too long, a criterion has no
            prompt or a rubric text is too long, a file type is blocked or names nothing, or the dates break the
            block's order.
    """
    open_response = problem.open_response
    if problem.kind != ProblemKind.OPEN_RESPONSE or open_response is None:
        raise ProblemNotBuilt(f"A {problem.kind.value} problem is not an open response problem")
    _check_labels_fit(open_response.criteria)
    _check_criterion_texts_fit(open_response.criteria)
    _check_dates_fit(open_response)
    text_response = open_response.text_response
    metadata: dict[str, Any] = {
        "display_name": title,
        "title": title,
        "prompt": json.dumps([{"description": problem.stem_html}]),
        "prompts_type": "html",
        "rubric_criteria": _create_criteria(open_response.criteria),
        "rubric_assessments": [_create_step(step) for step in open_response.steps],
        "text_response_raw": "" if text_response is None else text_response.value,
    }
    metadata |= _get_file_upload_fields(open_response)
    if open_response.submission_start is not None:
        metadata["submission_start"] = get_date_text(open_response.submission_start)
    if open_response.submission_due is not None:
        metadata["submission_due"] = get_date_text(open_response.submission_due)
    return metadata


def get_open_response_nullout(metadata: dict[str, Any]) -> list[str]:
    """Get the names of the submission date fields that the metadata does not set.

    The block's defaults for these fields are real dates, so a field left out of the metadata is not unset.

    Args:
        metadata: The fields of an open response assessment block.

    Returns:
        The names Studio must set to None, in the order of the block's fields.
    """
    return [name for name in _SUBMISSION_DATE_FIELDS if name not in metadata]
