"""The records Compose's analytics are emitted from."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from sparkth.lib.audit import ToolFailureKind
from sparkth.plugins.compose.analytics.events import StopPoint
from sparkth.plugins.compose.enums import ApprovalAnswer
from sparkth.plugins.compose.planner import TurnRouting


@dataclass(frozen=True)
class AnalyticsAttribution:
    """What every event of one request shares.

    Attributes:
        conversation_id: The conversation the request belongs to.
        provider: The provider of the request's model.
        model: The model the agents run on.
        actor_id: The author.
    """

    conversation_id: str
    provider: str
    model: str
    actor_id: str


class ExecutedTool(NamedTuple):
    """One tool execution: its name and how it failed, or ``None`` if it succeeded."""

    name: str
    failure: ToolFailureKind | None


@dataclass(frozen=True)
class ServedTurn:
    """What happened in one served turn, to record in analytics.

    Attributes:
        executed_tools: The tools the turn executed.
        occurred_at: When the reply was saved.
        rag_used: Whether a step searched the attached documents.
        routing: Which agent gave the latest answer, if any, and whether the message was refused.
        agents: The agents that worked on the turn, in order.
        routed_to_agent_in_progress: Whether the message went straight to the agent working on a step in progress.
        returned_to_planner: Whether an agent returned the message to the planner.
        call_proposed: Whether the turn ended on a question about a proposed call.
        approval_answer: How the author's message answered the question about a proposed call, or None.
    """

    executed_tools: list[ExecutedTool]
    occurred_at: datetime
    rag_used: bool
    routing: TurnRouting
    agents: Sequence[str]
    routed_to_agent_in_progress: bool
    returned_to_planner: bool
    call_proposed: bool
    approval_answer: ApprovalAnswer | None


@dataclass(frozen=True)
class StreamedTurn(ServedTurn):
    """What happened in one served turn whose reply was streamed.

    Attributes:
        stopped_at: Where the author stopped the turn, or None.
    """

    stopped_at: StopPoint | None = None
