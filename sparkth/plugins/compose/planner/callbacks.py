"""The calls an agent makes to say how its step stands: its outcome, or that the message is not its work."""

from typing import Final, Literal

from langchain_core.messages import AnyMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import create_model

from sparkth.lib.audit.callbacks import AUDIT_SKIP_TAG
from sparkth.plugins.compose.constants import (
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME,
)
from sparkth.plugins.compose.enums import StepOutcome

# Each ends the agent's run when it is the only call of a reply, and is no tool call the author sees.
STEP_CALLBACKS: Final[tuple[BaseTool, ...]] = (
    StructuredTool.from_function(
        # The run's messages keep the outcome as the call's result.
        func=lambda outcome: outcome,
        name=REPORT_STEP_OUTCOME_CALLBACK_NAME,
        description=(
            "Report how the step of the plan you were given ended: finished once its task is delivered, "
            "failed when it can't be performed. Call it in the same reply as your closing message to the author."
        ),
        # A lambda carries no type hints, so the outcomes an agent may report are given here.
        args_schema=create_model("StepOutcomeReport", outcome=(Literal[StepOutcome.FINISHED, StepOutcome.FAILED], ...)),
        return_direct=True,
        tags=[AUDIT_SKIP_TAG],
    ),
    StructuredTool.from_function(
        func=lambda: "Returned to the planner.",
        name=RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME,
        description=(
            "Return the author's message to the planner when it is not your work. Write nothing to the author."
        ),
        return_direct=True,
        tags=[AUDIT_SKIP_TAG],
    ),
)


def get_step_outcome(messages: list[AnyMessage], step: int | None, has_structured_reply: bool) -> StepOutcome:
    """Read how a step stands off its agent's run.

    Args:
        messages: the messages of the agent's run
        step: the number of the plan's step the run carried out, or None outside a plan
        has_structured_reply: whether the agent replies with data the author never reads

    Returns:
        Returned to the planner when the agent returned the message to it. Otherwise what the agent last
        reported, which counts only for a plan's step. Otherwise finished for a structured reply, and in
        progress for any other
    """
    called = {m.name: m.text for m in messages if isinstance(m, ToolMessage) and m.status != "error"}
    if RETURN_MESSAGE_TO_PLANNER_CALLBACK_NAME in called:
        return StepOutcome.RETURNED_TO_PLANNER
    if step is not None and REPORT_STEP_OUTCOME_CALLBACK_NAME in called:
        return StepOutcome(called[REPORT_STEP_OUTCOME_CALLBACK_NAME])
    return StepOutcome.FINISHED if has_structured_reply else StepOutcome.IN_PROGRESS
