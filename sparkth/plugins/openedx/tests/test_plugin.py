"""Tests for the openedx plugin's declared identity and frontend metadata."""

from sparkth.lib.frontend import (
    get_plugin_display_info,
    get_plugin_sidebar_entry,
    plugin_has_frontend,
)
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import PluginAccess
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.plugins.openedx.agent import OPENEDX_AGENT
from sparkth.plugins.openedx.plugin import OpenEdxPlugin
from sparkth.plugins.openedx.tools import OPENEDX_TOOLS


def test_declares_explicit_name() -> None:
    assert OpenEdxPlugin().name == "openedx"


def test_declares_display_info_but_no_frontend() -> None:
    plugin = OpenEdxPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    display = get_plugin_display_info("openedx")
    assert display is not None
    assert display.display_name == "Open edX"
    assert display.description

    # Backend-only plugin: no frontend page, no sidebar entry.
    assert plugin_has_frontend("openedx") is False
    assert get_plugin_sidebar_entry("openedx") is None


def test_gives_compose_an_agent_with_its_tools() -> None:
    plugin = OpenEdxPlugin()
    agents = [agent for owner, agent in COMPOSE_AGENTS.iter_items() if owner is plugin]
    tools = {tool.name for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert [agent.name for agent in agents] == ["openedx"]
    assert {tool.name for tool in agents[0].tools} == tools


def test_its_agent_is_offered_once_after_a_second_construction() -> None:
    first, second = OpenEdxPlugin(), OpenEdxPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert [agent.name for agent in enabled_agents(PluginAccess(frozenset(), None))].count("openedx") == 1


def test_only_the_tools_that_create_a_course_publish_or_delete_from_openedx_require_approval() -> None:
    approval_required = {tool.name for tool in OPENEDX_TOOLS if tool.approval_required}
    deleting = {tool.name for tool in OPENEDX_TOOLS if tool.name.startswith("openedx_delete_")}

    assert approval_required == deleting | {"openedx_create_course_run", "openedx_publish_content"}


def test_its_agent_leaves_storyboards_to_another_agent() -> None:
    assert "build or change a course from documents listed with source storyboard" in OPENEDX_AGENT.description
