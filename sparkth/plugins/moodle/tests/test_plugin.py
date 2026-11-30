"""Tests for the moodle plugin's declared identity and frontend metadata."""

from sparkth.lib.compose.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.lib.frontend import (
    get_plugin_display_info,
    get_plugin_sidebar_entry,
    plugin_has_frontend,
)
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.plugins.moodle.plugin import MoodlePlugin
from sparkth.plugins.moodle.tools import moodle_about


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


async def test_registers_about_tool() -> None:
    plugin = MoodlePlugin()
    names = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}
    assert "moodle_about" in names

    about = (await moodle_about())["about"]
    assert "publish" in about.lower()


def test_gives_compose_an_agent_that_runs_its_lms_operations_with_its_tools() -> None:
    """The about tool is left out: its text is the agent's prompt."""
    plugin = MoodlePlugin()
    agents = [agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin]
    tools = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert [(agent.name, agent.runs_lms_operations) for agent in agents] == [("moodle", True)]
    assert {tool.name for tool in agents[0].tools} == tools - {"moodle_about"}


async def test_its_agents_prompt_is_the_about_text() -> None:
    plugin = MoodlePlugin()
    agent = next(agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin)

    assert agent.prompt == (await moodle_about())["about"]


def test_its_agent_is_offered_once_after_a_second_construction() -> None:
    first, second = MoodlePlugin(), MoodlePlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert [agent.name for agent in enabled_agents(set(), None)].count("moodle") == 1
