"""Compose's planner: hands each message to the agent suited for it, answers small talk itself,
or refuses.

A step is work the planner gives to one enabled agent. The
agent's reply goes back to the planner, which calls the next agent or ends the turn.
"""

from sparkth.plugins.compose.planner.graph import build_planner, render_planner_prompt
from sparkth.plugins.compose.planner.tools import create_agent_input
from sparkth.plugins.compose.planner.types import AgentGraph, ExistingPlan, PlannedStep, PlannerSetup, TurnRouting

__all__ = [
    "AgentGraph",
    "ExistingPlan",
    "PlannedStep",
    "PlannerSetup",
    "TurnRouting",
    "build_planner",
    "create_agent_input",
    "render_planner_prompt",
]
