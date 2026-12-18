"""What a turn has done so far, recorded from its events."""

from typing import Any

from sparkth.lib.rag import SectionSelection
from sparkth.plugins.compose.enums import StepOutcome, TurnEventType
from sparkth.plugins.compose.planner.types import ExistingPlan, PlanSnapshot, TurnRouting


class TurnActivity:
    """Keeps track of what happened in a turn.

    It also tracks the turn's plan: how far it got, whether it was shown and whether the planner dropped it.

    Args:
        existing_plan: The existing plan from earlier messages, or None.
        agent_in_progress: The agent in progress saved with the previous reply, or None.
        waits_for_approval: Whether the turn only shows its plan, which then waits at its first step for
            the author to approve it.

    Attributes:
        routing: Which agent gave the latest answer, if any, and whether the message was refused.
        agents: The agents that worked on this turn, in order.
        section_selections: The document sections the agents picked.
        agent_in_progress: The agent working on a step in progress, or None.
        was_returned_to_planner: Whether an agent returned the author's message to the planner.
    """

    def __init__(
        self,
        existing_plan: ExistingPlan | None,
        agent_in_progress: str | None = None,
        waits_for_approval: bool = False,
    ) -> None:
        self._waits_for_approval = waits_for_approval
        # Stays empty if the turn is stopped before an agent answers.
        self.routing = TurnRouting()
        self.agents: list[str] = []
        self._plan_steps = existing_plan.steps if existing_plan is not None else ()
        self._current_step = existing_plan.current_step if existing_plan is not None else 0
        self._has_current_step_run = existing_plan.has_current_step_run if existing_plan is not None else False
        self._is_plan_shown = False
        self._is_plan_dropped = False
        self.section_selections: list[SectionSelection] = []
        # Updated only on a step status update. If the turn stops mid-step, the same agent stays in progress.
        self.agent_in_progress = agent_in_progress
        self.was_returned_to_planner = False

    def record(self, event: dict[str, Any]) -> None:
        """Update the activity from one event of the turn.

        Args:
            event: The event to record. Only routing, plan, document section and step status update events are
                recorded; any other event is ignored.
        """
        match event["type"]:
            case TurnEventType.ROUTED:
                self.routing = event["routing"]
                if self.routing.agent is not None:
                    self.agents.append(self.routing.agent)
            case TurnEventType.PLAN:
                self._plan_steps = tuple(event["steps"])
                self._current_step = 0
                self._has_current_step_run = False
                self._is_plan_shown = True
            case TurnEventType.PLAN_STEP:
                self._current_step = event["number"]
                self._has_current_step_run = event["ran"]
                self._is_plan_shown = True
            case TurnEventType.PLAN_DROPPED:
                self._is_plan_dropped = True
            case TurnEventType.STEP_STATUS_UPDATED:
                in_progress = event["outcome"] == StepOutcome.IN_PROGRESS
                self.agent_in_progress = event["agent"] if in_progress else None
                self.was_returned_to_planner |= event["outcome"] == StepOutcome.RETURNED_TO_PLANNER
            case TurnEventType.STRUCTURED_REPLY if isinstance(event["reply"], SectionSelection):
                self.section_selections.append(event["reply"])

    def get_plan_in_progress(self) -> ExistingPlan | None:
        """Get the plan in progress after a turn that ended.

        An existing plan the turn didn't touch comes back unchanged. The result is None when:

        - The plan hasn't started.
        - The plan's last step has run.
        - The planner dropped the plan.

        Returns:
            The plan, or None in the cases above.
        """
        return None if self._is_plan_dropped else self.get_plan_left_when_cut_short()

    def get_plan_left_when_cut_short(self) -> ExistingPlan | None:
        """Get the plan in progress after a turn cut short, either by the author or by a failure.

        An existing plan the turn didn't touch comes back unchanged. A plan the turn showed for the
        author to approve comes back waiting at its first step. The result is None when:

        - The plan hasn't started, and the turn doesn't wait for its approval.
        - The plan's last step has run.

        Returns:
            The plan, or None in the cases above.
        """
        if self._waits_for_approval and self._is_plan_shown and self._current_step == 0:
            return ExistingPlan(self._plan_steps, 1, has_current_step_run=False)
        finished = self._has_current_step_run and self._current_step >= len(self._plan_steps)
        if self._current_step == 0 or finished:
            return None
        return ExistingPlan(self._plan_steps, self._current_step, self._has_current_step_run)

    def get_plan_snapshot(self) -> PlanSnapshot | None:
        """Get the plan as it stands now.

        Returns:
            The plan, or None when the turn neither made a plan nor started a step of one.
        """
        if not self._is_plan_shown:
            return None
        return PlanSnapshot(
            tasks=tuple(step.task for step in self._plan_steps),
            current_step=self._current_step,
            has_current_step_run=self._has_current_step_run,
        )
