"""Types the planner builds on."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from sparkth.lib.audit import ToolFailureKind
from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.rag import SectionSelection
from sparkth.plugins.compose.constants import MAX_PLAN_STEPS
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.enums import ApprovalAnswer, StepOutcome
from sparkth.plugins.compose.lib.hooks import Agent

# What to call after a tool call, with the tool's name and its failure, if any.
OnToolFinished = Callable[[str, ToolFailureKind | None], None]


@dataclass(frozen=True)
class AgentGraph:
    """An enabled agent and the graph that runs it."""

    spec: Agent
    graph: CompiledStateGraph[Any, AuditModelInfo, Any, Any]


@dataclass(frozen=True)
class TurnRouting:
    """Who answered a turn: the agent it was handed to, if any, and whether it was refused."""

    agent: str | None = None
    refused: bool = False


@dataclass(frozen=True)
class AgentProposedCall:
    """A tool call an agent made that waits for the author's approval.

    Attributes:
        name: The tool's name.
        args: The call's arguments.
    """

    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class StepResult:
    """What an agent replied in a step, and how the step stands.

    Attributes:
        reply: The agent's whole reply, or a summary of the sections it selected. Empty when it gave none.
        outcome: How the step stands.
        agent_proposed_call: The call that waits for the author's approval, or None.
        reply_is_data: Whether the reply is data for the planner, which the author is not shown.
    """

    reply: str
    outcome: StepOutcome
    agent_proposed_call: AgentProposedCall | None = None
    reply_is_data: bool = False


@dataclass(frozen=True)
class PlannedStep:
    """One step of the plan.

    Attributes:
        agent: The name of the agent that carries out the step.
        task: The step's task, as the author reads it.
    """

    agent: str
    task: str


@dataclass(frozen=True)
class ExistingPlan:
    """A plan the author was shown that isn't finished: its steps, the number of the step it is at, the
    latest that started or the next when the turn stopped at its limit of steps, and whether that step
    has run."""

    steps: tuple[PlannedStep, ...]
    current_step: int
    has_current_step_run: bool = True

    def __post_init__(self) -> None:
        """Refuse a plan whose number of steps a plan can't have, or whose ``current_step`` isn't one of its steps."""
        if not 2 <= len(self.steps) <= MAX_PLAN_STEPS:
            raise ValueError(f"A plan can have 2 to {MAX_PLAN_STEPS} steps, not {len(self.steps)}.")
        if not 1 <= self.current_step <= len(self.steps):
            raise ValueError(f"Step {self.current_step} is not one of the plan's {len(self.steps)} steps.")


@dataclass(frozen=True)
class PlanSnapshot:
    """A plan as the author sees it: its tasks, the number of the step it is at (0 before the first starts),
    and whether that step has run."""

    tasks: tuple[str, ...]
    current_step: int
    has_current_step_run: bool


@dataclass(frozen=True)
class NonStreamedReply:
    """What one non-streamed turn returned.

    Attributes:
        content: The reply's text.
        metadata: What is saved with the reply.
        routing: Which agent gave the latest answer, if any, and whether the message was refused.
        agents: The agents that worked on the turn, in order.
        tool_executions: The tool calls made in the turn.
        section_selections: The document sections the agents picked.
        returned_to_planner: Whether an agent returned the author's message to the planner.
    """

    content: str
    metadata: dict[str, Any]
    routing: TurnRouting
    agents: Sequence[str]
    tool_executions: Sequence[dict[str, Any]]
    section_selections: Sequence[SectionSelection]
    returned_to_planner: bool


@dataclass(frozen=True)
class PlannerSetup:
    """What one turn's planner and agents are built from.

    Attributes:
        agents: Agents the planner can hand the message to.
        planner_llm: Model the planner runs on.
        existing_plan: The plan saved with the latest reply, for this turn to continue, or None.
        context: What the turn's model calls read besides the conversation.
        agent_in_progress: The agent working on a step in progress, or None.
        approved_call: The call of the agent in progress that the author approved, or None.
        approval_answer: How the author's message answered the question about a proposed call, or None.
        on_tool_finished: Called after each tool call with the tool's name and its failure, if any. None calls nothing.
    """

    agents: Sequence[Agent]
    planner_llm: BaseChatModel
    existing_plan: ExistingPlan | None
    context: Context = field(default_factory=Context)
    agent_in_progress: str | None = None
    approved_call: AgentProposedCall | None = None
    approval_answer: ApprovalAnswer | None = None
    on_tool_finished: OnToolFinished | None = None
