"""Tests for the moodle plugin's declared identity and frontend metadata."""

from sparkth.lib.frontend import (
    get_plugin_display_info,
    get_plugin_sidebar_entry,
    plugin_has_frontend,
)
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import PluginAccess
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.plugins.moodle.agent import MOODLE_AGENT
from sparkth.plugins.moodle.plugin import MoodlePlugin


def test_declares_explicit_name() -> None:
    assert MoodlePlugin().name == "moodle"


def test_declares_display_info_but_no_frontend() -> None:
    plugin = MoodlePlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    display = get_plugin_display_info("moodle")
    assert display is not None
    assert display.display_name == "Moodle"
    assert display.description

    assert plugin_has_frontend("moodle") is False
    assert get_plugin_sidebar_entry("moodle") is None


def test_gives_compose_an_agent_with_its_tools() -> None:
    plugin = MoodlePlugin()
    agents = [agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin]
    tools = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert [agent.name for agent in agents] == ["moodle"]
    assert {tool.name for tool in agents[0].tools} == tools


def test_its_agent_is_offered_once_after_a_second_construction() -> None:
    first, second = MoodlePlugin(), MoodlePlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert [agent.name for agent in enabled_agents(PluginAccess(frozenset(), None))].count("moodle") == 1


def test_its_agent_leaves_storyboards_to_another_agent() -> None:
    assert "build or change a course from documents listed with source storyboard" in MOODLE_AGENT.description
