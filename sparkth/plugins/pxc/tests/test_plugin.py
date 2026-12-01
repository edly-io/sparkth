from sparkth.lib.frontend import plugin_has_frontend
from sparkth.lib.frontend.hooks import DISPLAY_INFO, SIDEBAR_ENTRIES, SidebarEntry
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import get_plugin_loader
from sparkth.plugins.compose.lib.enums import OptionsFence
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS
from sparkth.plugins.pxc.agent import PXC_ACTIVITY_BUILDER
from sparkth.plugins.pxc.plugin import PxcPlugin


def test_the_plugin_is_named_pxc() -> None:
    assert PxcPlugin().name == "pxc"


def test_the_plugin_declares_display_info() -> None:
    plugin = PxcPlugin()

    assert any(item.display_name for owner, item in DISPLAY_INFO.iter_items() if owner is plugin)


def test_the_plugin_is_actually_loaded_by_the_loader() -> None:
    # Not a formality. PluginLoader._load_all wraps construction in a broad `except Exception`
    # and only logs, so a plugin that fails to import is silently absent — and a plugin missing
    # from the PLUGINS list is absent with no log at all. Either way every route it serves 404s
    # and nothing else fails. This is the test that names the cause.
    loaded_names = [name for name, _ in get_plugin_loader().get_loaded_plugins()]
    assert "pxc" in loaded_names


def test_the_plugin_contributes_its_tools_under_the_pxc_category() -> None:
    plugin = PxcPlugin()

    tools = {tool.name: tool.category for owner, tool in MCP_TOOLS.iter_items() if owner is plugin}

    assert tools == {
        "pxc_about": "pxc",
        "pxc_build_activity": "pxc",
        "pxc_list_activities": "pxc",
        "pxc_get_activity_source": "pxc",
        "pxc_update_activity": "pxc",
        "pxc_get_activity_failures": "pxc",
        "pxc_run_activity": "pxc",
    }


def test_the_plugin_contributes_the_activity_builder_agent() -> None:
    plugin = PxcPlugin()

    agents = [item for owner, item in COMPOSE_AGENTS.iter_items() if owner is plugin]

    assert agents == [PXC_ACTIVITY_BUILDER]
    assert list(PXC_ACTIVITY_BUILDER.tools) == [tool for owner, tool in MCP_TOOLS.iter_items() if owner is plugin]


def test_the_plugin_ships_a_frontend_page() -> None:
    plugin = PxcPlugin()

    assert plugin_has_frontend(plugin.name)


def test_the_plugin_adds_an_activities_entry_to_the_sidebar() -> None:
    plugin = PxcPlugin()

    entries = [item for owner, item in SIDEBAR_ENTRIES.iter_items() if owner is plugin]
    assert entries == [SidebarEntry("Activities", icon="blocks", order=2)]


def test_the_agent_is_never_allowed_to_show_code_or_errors_on_request() -> None:
    """The author sees the activity, never how it is built or why a build failed."""
    assert "unless the author asks" not in PXC_ACTIVITY_BUILDER.prompt
    assert "even when the author asks" in PXC_ACTIVITY_BUILDER.prompt


def test_the_activity_builder_prompt_offers_choices_under_the_single_choice_tag() -> None:
    assert f"```{OptionsFence.SINGLE}\nStart fresh in each lesson" in PXC_ACTIVITY_BUILDER.prompt
