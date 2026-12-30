"""Tests for the canvas plugin's declared identity and frontend metadata."""

from sparkth.lib.frontend import (
    get_plugin_display_info,
    get_plugin_sidebar_entry,
    plugin_has_frontend,
)
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import PluginAccess
from sparkth.plugins.canvas.agent import CANVAS_AGENT
from sparkth.plugins.canvas.plugin import CanvasPlugin
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS, enabled_agents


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


def test_gives_compose_an_agent_with_its_tools() -> None:
    plugin = CanvasPlugin()
    agents = [agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin]
    tools = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert [agent.name for agent in agents] == ["canvas"]
    assert {tool.name for tool in agents[0].tools} == tools


def test_its_agent_is_offered_once_after_a_second_construction() -> None:
    first, second = CanvasPlugin(), CanvasPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert [agent.name for agent in enabled_agents(PluginAccess(frozenset(), None))].count("canvas") == 1


def test_its_agent_leaves_storyboards_to_another_agent() -> None:
    assert "build or change a course from documents listed with source storyboard" in CANVAS_AGENT.description
