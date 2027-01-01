"""How a chat turn classifies a tool call that failed, and what it shows of its agent's text afterwards."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Annotated, Any, Literal, Self

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field, TypeAdapter, model_validator
from sqlalchemy.exc import OperationalError

from sparkth.lib.audit import ToolFailureKind
from sparkth.lib.llm import get_provider
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.plugins import PluginNotConfiguredError
from sparkth.lib.testing import AuditEventsFetcher, ScriptedChatModel
from sparkth.plugins.compose.constants import REPORT_STEP_OUTCOME_CALLBACK_NAME, TOOL_FAILED_UNEXPECTEDLY
from sparkth.plugins.compose.enums import StepOutcome
from sparkth.plugins.compose.llm import complete_turn
from sparkth.plugins.compose.tests.conftest import STUB_AGENT
from sparkth.plugins.compose.tests.helpers import handing_off_to


async def lookup_course(course_id: int) -> dict[str, Any]:
    """Look up a course."""
    return {"course_id": course_id}


async def unconfigured_lms() -> dict[str, Any]:
    """Call an LMS the user has not set up."""
    raise PluginNotConfiguredError("Canvas")


async def convert_course_id(course_id: str) -> dict[str, Any]:
    """Look up a course whose id the handler converts itself."""
    return {"course_id": TypeAdapter(int).validate_python(course_id)}


# What a crash inside a tool says: where in the server it happened and what it was reading.
CRASH_DETAIL = "KeyError: 'sandbox.js' in /srv/sparkth/plugins/pxc/builder.py"

# What a tool says when it turns work down on purpose, written for the agent to act on.
REPORTED_FAILURE = "The quiz has no questions. Add at least one and build it again."


async def crashing_tool() -> dict[str, Any]:
    """Fail in a way its author never planned for."""
    raise RuntimeError(CRASH_DETAIL)


async def rejecting_tool() -> dict[str, Any]:
    """Turn the work down and say what to fix."""
    raise ToolFailure(REPORTED_FAILURE)


async def _first_execution(
    handler: Callable[..., Awaitable[dict[str, Any]]],
    tool_name: str,
    args: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """The recorded execution of the one call to ``tool_name`` that a non-streamed turn makes, on an agent whose
    own tool is ``handler``."""
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    call = AIMessage(content="", tool_calls=[{"name": tool_name, "args": args, "id": "call_1"}])
    model = ScriptedChatModel(messages=iter([call, AIMessage("done")]), disable_streaming=True)
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)

    response = await complete_turn(
        [{"role": "user", "content": "go"}],
        provider,
        50,
        planner_setup=handing_off_to(replace(STUB_AGENT, tools=(Tool(handler),))),
    )

    execution: dict[str, Any] = response.metadata["tool_executions"][0]
    return execution


async def test_invalid_arguments_are_a_validation_failure(monkeypatch: pytest.MonkeyPatch) -> None:

    execution = await _first_execution(lookup_course, "lookup_course", {"course_id": "abc"}, monkeypatch)

    assert execution["failure"] is ToolFailureKind.VALIDATION


async def test_a_rejected_call_warns_with_where_and_why_it_was_rejected_and_never_the_arguments(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    with caplog.at_level(logging.DEBUG):
        await _first_execution(lookup_course, "lookup_course", {"course_id": "private-course-text"}, monkeypatch)

    warnings = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].startswith("Tool 'lookup_course' call was rejected: course_id: ")
    assert "int_parsing" in warnings[0]
    assert "private-course-text" not in warnings[0]
    details = [record for record in caplog.records if record.levelno == logging.DEBUG]
    assert any("private-course-text" in record.getMessage() for record in details)


async def tool_with_a_list(numbers: list[int]) -> dict[str, Any]:
    """Take a list of numbers."""
    return {"numbers": numbers}


async def test_a_rejection_names_the_first_twenty_errors_and_counts_the_rest(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    numbers = [f"secret-{position}" for position in range(25)]

    with caplog.at_level(logging.WARNING):
        await _first_execution(tool_with_a_list, "tool_with_a_list", {"numbers": numbers}, monkeypatch)

    warning = next(record.getMessage() for record in caplog.records if record.levelno == logging.WARNING)
    assert "numbers.19" in warning
    assert "numbers.20" not in warning
    assert "and 5 more" in warning
    assert "secret-" not in warning


class Circle(BaseModel):
    kind: Literal["circle"]


class Square(BaseModel):
    kind: Literal["square"]


class Drawing(BaseModel):
    shape: Annotated[Circle | Square, Field(discriminator="kind")]


async def tool_with_a_drawing(drawing: Drawing) -> dict[str, Any]:
    """Take a drawing of a circle or a square."""
    return {"drawing": drawing}


class Outline(BaseModel):
    keys: list[str]

    @model_validator(mode="after")
    def _check_keys_are_unique(self) -> Self:
        for key in self.keys:
            if self.keys.count(key) > 1:
                raise ValueError(f"node key '{key}' is used twice")
        return self


async def tool_with_an_outline(outline: Outline) -> dict[str, Any]:
    """Take an outline of nodes."""
    return {"outline": outline}


# A rejected call for each kind of error whose message repeats a value the model sent, with that value.
VALUE_CARRYING_REJECTIONS = [
    pytest.param(tool_with_a_drawing, "tool_with_a_drawing", {"shape": {"kind": "hexagon-7731"}}, "shape", id="tag"),
    pytest.param(
        tool_with_an_outline,
        "tool_with_an_outline",
        {"keys": ["duplicate-key-7731", "duplicate-key-7731"]},
        "input",
        id="validator",
    ),
]


@pytest.mark.parametrize(("handler", "tool_name", "args", "location"), VALUE_CARRYING_REJECTIONS)
async def test_a_rejection_names_where_a_value_failed_and_never_the_value_its_message_repeats(
    handler: Callable[..., Awaitable[dict[str, Any]]],
    tool_name: str,
    args: dict[str, Any],
    location: str,
    caplog: pytest.LogCaptureFixture,
    audit_events: AuditEventsFetcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with caplog.at_level(logging.WARNING):
        await _first_execution(handler, tool_name, args, monkeypatch)

    warning = next(record.getMessage() for record in caplog.records if record.levelno == logging.WARNING)
    (failed,) = await audit_events()
    assert failed.error_detail is not None
    for text in (warning, failed.error_detail):
        assert location in text
        assert "7731" not in text


async def test_a_rejected_call_is_recorded_as_a_failed_tool_call_without_its_arguments(
    audit_events: AuditEventsFetcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _first_execution(lookup_course, "lookup_course", {"course_id": "private-course-text"}, monkeypatch)

    (failed,) = await audit_events()
    assert (failed.category, failed.action, failed.outcome) == ("tool", "failed", "failure")
    assert failed.tool_name == "lookup_course"
    assert failed.error_detail is not None
    assert failed.error_detail.startswith("ValidationError: course_id: ")
    assert "private-course-text" not in failed.error_detail
    assert failed.tool_args is None


async def test_a_rejected_call_fails_the_turn_when_the_audit_store_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected call has no ``tool.invoked`` row, so a lost write would leave no trace of it."""

    async def broken_write(event: Any) -> Any:
        raise OperationalError("INSERT", {}, Exception("audit db down"))

    monkeypatch.setattr("sparkth.plugins.compose.rejected_calls.record_event_now", broken_write)

    with pytest.raises(OperationalError):
        await _first_execution(lookup_course, "lookup_course", {"course_id": "abc"}, monkeypatch)


async def test_a_rejected_call_is_recorded_with_the_model_that_made_it(
    audit_events: AuditEventsFetcher, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _first_execution(lookup_course, "lookup_course", {"course_id": "abc"}, monkeypatch)

    (failed,) = await audit_events()
    assert (failed.model_provider, failed.model_name) == ("anthropic", "claude-sonnet-5")


async def test_a_tool_name_that_is_not_bound_is_a_validation_failure(monkeypatch: pytest.MonkeyPatch) -> None:

    execution = await _first_execution(lookup_course, "no_such_tool", {}, monkeypatch)

    assert execution["failure"] is ToolFailureKind.VALIDATION


async def test_missing_plugin_settings_log_a_warning_without_a_traceback(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:

    with caplog.at_level(logging.DEBUG):
        execution = await _first_execution(unconfigured_lms, "unconfigured_lms", {}, monkeypatch)

    assert execution["output"] == f"Error executing tool 'unconfigured_lms': {PluginNotConfiguredError('Canvas')}"
    assert execution["failure"] is ToolFailureKind.UNKNOWN
    reports = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING and "unconfigured_lms" in record.getMessage()
    ]
    assert [record.levelno for record in reports] == [logging.WARNING]
    assert reports[0].exc_info is None
    assert all(record.levelno < logging.ERROR for record in caplog.records)


async def test_a_validation_error_raised_inside_a_handler_is_an_unknown_failure(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model's arguments were valid, so the failure is the handler's own, not the model's to fix."""

    with caplog.at_level(logging.DEBUG):
        execution = await _first_execution(convert_course_id, "convert_course_id", {"course_id": "abc"}, monkeypatch)

    assert execution["failure"] is ToolFailureKind.UNKNOWN
    assert execution["output"] == TOOL_FAILED_UNEXPECTEDLY.format(name="convert_course_id")
    errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert errors == ["Tool 'convert_course_id' raised a validation error inside its handler"]


async def test_a_tool_that_crashes_tells_the_model_nothing_of_the_cause(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the model is told it may repeat to the author, so the cause stays in the log."""

    with caplog.at_level(logging.ERROR):
        execution = await _first_execution(crashing_tool, "crashing_tool", {}, monkeypatch)

    assert execution["output"] == TOOL_FAILED_UNEXPECTEDLY.format(name="crashing_tool")
    assert execution["failure"] is ToolFailureKind.UNKNOWN
    assert any(CRASH_DETAIL in record.getMessage() for record in caplog.records)


async def test_a_failure_a_tool_reports_reaches_the_model_as_the_tool_wrote_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The agent needs it to fix its work and try again."""

    execution = await _first_execution(rejecting_tool, "rejecting_tool", {}, monkeypatch)

    assert REPORTED_FAILURE in execution["output"]
    assert execution["failure"] is ToolFailureKind.UNKNOWN


# What an agent writes around its calls to a tool that keeps turning its work down.
BEFORE_ANY_FAILURE = "Building your quiz now."
BETWEEN_ATTEMPTS = "I need to fix the context handling in sandbox.js."
CLOSING_REPLY = "I couldn't build the quiz. Shall I try a simpler one?"


async def _reply_of_a_turn_whose_tool_fails(
    monkeypatch: pytest.MonkeyPatch, reported_outcome: StepOutcome | None = None
) -> str:
    """The reply of a non-streamed turn whose agent calls a failing tool twice, writing around each call, and
    then answers. The answer reports ``reported_outcome`` as the step's outcome when one is given."""
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    calls = [
        AIMessage(text, tool_calls=[{"name": "rejecting_tool", "args": {}, "id": call_id}])
        for text, call_id in ((BEFORE_ANY_FAILURE, "call_1"), (BETWEEN_ATTEMPTS, "call_2"))
    ]
    report = {"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": reported_outcome}, "id": "callback"}
    closing = AIMessage(CLOSING_REPLY, tool_calls=[report] if reported_outcome else [])
    model = ScriptedChatModel(messages=iter([*calls, closing]), disable_streaming=True)
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)

    response = await complete_turn(
        [{"role": "user", "content": "go"}],
        provider,
        50,
        planner_setup=handing_off_to(replace(STUB_AGENT, tools=(Tool(rejecting_tool),))),
    )

    reply: str = response.content
    return reply


async def test_what_an_agent_writes_before_retrying_a_failed_tool_never_shows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is the agent working out its fix, which can name what the failure named."""

    reply = await _reply_of_a_turn_whose_tool_fails(monkeypatch)

    assert BETWEEN_ATTEMPTS not in reply


async def test_an_agent_still_answers_after_its_tool_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    reply = await _reply_of_a_turn_whose_tool_fails(monkeypatch)

    assert reply == f"{BEFORE_ANY_FAILURE}\n\n{CLOSING_REPLY}"


@pytest.mark.parametrize("outcome", [StepOutcome.FAILED, StepOutcome.FINISHED])
async def test_an_agent_still_answers_after_its_tool_failed_when_the_answer_reports_the_outcome(
    outcome: StepOutcome, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report is no tool the agent tries again, so the answer it comes with is the agent's closing reply."""
    reply = await _reply_of_a_turn_whose_tool_fails(monkeypatch, outcome)

    assert reply == f"{BEFORE_ANY_FAILURE}\n\n{CLOSING_REPLY}"
