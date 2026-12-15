"""Building the planner: its prompt and its graph."""

from collections.abc import Sequence
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.log import get_logger
from sparkth.plugins.compose.constants import (
    MAX_PLAN_STEPS,
    MAX_STEPS_PER_TURN,
    PLANNER_EXISTING_PLAN,
    PLANNER_PROMPT,
)
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.lib.constants import PLANNER_AGENT_NAME
from sparkth.plugins.compose.lib.enums import OptionsFence
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.lib.studio import StudioTurnContext
from sparkth.plugins.compose.planner.middleware import (
    append_context,
    end_turn_after_failed_step,
    enforce_plan,
    enforce_rejected_call_limit,
    enforce_step_limit,
    first_hand_off_only,
    record_denied_agent_calls,
    route_to_agent_in_progress,
    wait_for_author_while_step_in_progress,
)
from sparkth.plugins.compose.planner.tools import (
    DROP_PLAN_TOOL,
    REFUSAL_TOOL,
    build_handoff_tool,
    show_plan_tool,
)
from sparkth.plugins.compose.planner.types import AgentGraph, ExistingPlan
from sparkth.plugins.compose.prompt import render_studio_course_section

logger = get_logger(__name__)


def _get_plan_or_none(existing_plan: ExistingPlan | None, agents: Sequence[str]) -> ExistingPlan | None:
    """``existing_plan``, or None when there is none or one of its steps from the one in progress
    onwards is for an agent that isn't in ``agents``."""
    if existing_plan is None:
        return None
    missing = {step.agent for step in existing_plan.steps[existing_plan.current_step - 1 :]} - set(agents)
    if missing:
        logger.info("The existing plan is dropped: no agent in this turn does the steps of %s", sorted(missing))
        return None
    return existing_plan


def _get_step_state(step_number: int, plan: ExistingPlan) -> str:
    """Where step ``step_number`` of ``plan`` stands, as the planner reads it: the plan's current step is
    done once it has finished, and the first step that isn't done is next."""
    last_finished_step = plan.current_step if plan.has_current_step_run else plan.current_step - 1
    if step_number <= last_finished_step:
        return "done"
    return "next" if step_number == last_finished_step + 1 else "not started"


def render_planner_prompt(
    agents: Sequence[Agent], existing_plan: ExistingPlan | None, studio_context: StudioTurnContext | None = None
) -> str:
    """The planner's system prompt. It lists each of ``agents`` by title and description, gives the step
    limits for a plan and for a message, then ``existing_plan`` when there is one, and ends with the Open edX
    course the turn was sent from when ``studio_context`` names one."""
    listed = "\n\n".join(f"## {agent.title}\n{agent.description}" for agent in agents)
    prompt = PLANNER_PROMPT.format(
        agents=listed,
        max_steps=MAX_STEPS_PER_TURN,
        max_plan_steps=MAX_PLAN_STEPS,
        options_tag=OptionsFence.MULTIPLE,
        single_options_tag=OptionsFence.SINGLE,
    )
    if existing_plan is not None:
        steps = "\n".join(
            f"{number}. {step.task} ({step.agent}): {_get_step_state(number, existing_plan)}"
            for number, step in enumerate(existing_plan.steps, start=1)
        )
        prompt = f"{prompt}\n\n{PLANNER_EXISTING_PLAN.format(steps=steps)}"
    if studio_context is not None:
        prompt = f"{prompt.rstrip()}\n\n{render_studio_course_section(studio_context)}"
    return prompt


def build_planner(
    llm: BaseChatModel,
    agents: Sequence[AgentGraph],
    existing_plan: ExistingPlan | None,
    context: Context,
    agent_in_progress: str | None = None,
    studio_context: StudioTurnContext | None = None,
) -> CompiledStateGraph[Any, AuditModelInfo, Any, Any]:
    """Build the planner on ``llm``.

    Stream it with ``stream_mode`` including ``"custom"`` and ``subgraphs=True``. Each step and tool
    call waits until the reader sets the ``go`` of its ``routed`` or ``tool_start`` event.

    Args:
        llm: The model the planner runs on.
        agents: The agents the planner gives steps to.
        existing_plan: The existing plan, which the turn may continue, or None.
        context: The turn's context, read by each of the planner's model calls on its last user message.
        agent_in_progress: The agent working on a step in progress, or None. The author's message goes
            straight to it, and it is ignored when it isn't one of ``agents``.
        studio_context: Where in an Open edX course the author is, for a turn sent from a Studio page, or
            None. The planner's prompt then names the course.

    Returns:
        The planner's graph.
    """
    agent_names = [agent.spec.name for agent in agents]
    # Nobody to give a step to means nothing to plan.
    plan_tools = [show_plan_tool(agent_names)] if agent_names else []
    existing_plan = _get_plan_or_none(existing_plan, agent_names)
    if existing_plan is not None:
        plan_tools.append(DROP_PLAN_TOOL)
    tools = [*(build_handoff_tool(agent) for agent in agents), *plan_tools, REFUSAL_TOOL]
    # After-model hooks run in reverse order: a reply is trimmed to one call, then checked against each
    # limit. The before-model hooks run each time before the planner is asked.
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        wait_for_author_while_step_in_progress,
        end_turn_after_failed_step,
        enforce_step_limit(existing_plan),
        enforce_rejected_call_limit(existing_plan),
        first_hand_off_only,
        # Outside the plan's checks, so a call they reject is recorded too.
        record_denied_agent_calls,
        enforce_plan(existing_plan),
        append_context(context),
    ]
    if agent_in_progress in agent_names:
        middleware.insert(0, route_to_agent_in_progress(agent_in_progress, existing_plan))
    return create_agent(
        llm,
        tools,
        system_prompt=render_planner_prompt([agent.spec for agent in agents], existing_plan, studio_context),
        middleware=middleware,
        context_schema=AuditModelInfo,
        name=PLANNER_AGENT_NAME,
    )
