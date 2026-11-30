"""Tests for the canvas plugin's declared identity and frontend metadata."""

from sparkth.lib.compose.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.lib.frontend import (
    get_plugin_display_info,
    get_plugin_sidebar_entry,
    plugin_has_frontend,
)
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.plugins.canvas.plugin import CanvasPlugin
from sparkth.plugins.canvas.tools import canvas_about


def test_declares_explicit_name() -> None:
    assert CanvasPlugin().name == "canvas"


def test_declares_display_info_but_no_frontend() -> None:
    plugin = CanvasPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    display = get_plugin_display_info("canvas")
    assert display is not None
    assert display.display_name == "Canvas"
    assert display.description

    # Backend-only plugin: no frontend page, no sidebar entry.
    assert plugin_has_frontend("canvas") is False
    assert get_plugin_sidebar_entry("canvas") is None


async def test_registers_about_tool() -> None:
    plugin = CanvasPlugin()
    names = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}
    assert "canvas_about" in names

    about = (await canvas_about())["about"]
    assert "publish" in about.lower()


def test_gives_compose_an_agent_that_runs_its_lms_operations_with_its_tools() -> None:
    """The about tool is left out: its text is the agent's prompt."""
    plugin = CanvasPlugin()
    agents = [agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin]
    tools = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert [(agent.name, agent.runs_lms_operations) for agent in agents] == [("canvas", True)]
    assert {tool.name for tool in agents[0].tools} == tools - {"canvas_about"}


async def test_its_agents_prompt_is_the_about_text() -> None:
    plugin = CanvasPlugin()
    agent = next(agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin)

    assert agent.prompt == (await canvas_about())["about"]


def test_its_agent_is_offered_once_after_a_second_construction() -> None:
    first, second = CanvasPlugin(), CanvasPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert [agent.name for agent in enabled_agents(set(), None)].count("canvas") == 1
