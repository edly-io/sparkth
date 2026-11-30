from collections.abc import Callable
from typing import Any

from sparkth.lib.assets import read_asset
from sparkth.lib.compose.hooks import Agent, register_agent
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS, Tool
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.openedx import tools as openedx_tools
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME


class OpenEdxPlugin(SparkthPlugin):
    """
    Open edX Integration Plugin

    Provides comprehensive Open edX API integration with MCP tools for:
    - Open edX vocabulary, structure and publish semantics (``openedx_about``)
    - Checking the user's stored Open edX settings
    - Course CRUD operations
    - Section and subsection management
    - Unit, Problem and HTML Component Management
    - Releasing authored content to learners

    Tools are contributed to the MCP_TOOLS hook in ``__init__``; each tool's
    description comes from its handler docstring. Compose gets an agent that runs all of them but
    the about tool, whose text is the agent's prompt.
    """

    def __init__(self) -> None:
        super().__init__(OPENEDX_PLUGIN_NAME)
        CONFIG_SCHEMAS.add_item(self, OpenEdxConfig)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Open edX"),
                gettext_noop("Open edX integration with tools for courses, sections, and units"),
            ),
        )
        tools_per_category: list[tuple[str, list[Callable[..., Any]]]] = [
            (
                "openedx-settings",
                [
                    openedx_tools.openedx_check_settings,
                ],
            ),
            (
                "openedx-course",
                [
                    openedx_tools.openedx_create_course_run,
                    openedx_tools.openedx_list_course_runs,
                    openedx_tools.openedx_create_xblock,
                    openedx_tools.openedx_create_problem_or_html,
                    openedx_tools.openedx_update_xblock,
                    openedx_tools.openedx_publish_content,
                ],
            ),
            ("openedx-course-tree", [openedx_tools.openedx_get_course_tree_raw]),
            ("openedx-content-store", [openedx_tools.openedx_get_block_contentstore]),
            (
                "openedx-content",
                [
                    openedx_tools.openedx_add_plugin_content,
                    openedx_tools.openedx_list_content_contributors,
                ],
            ),
        ]
        about = Tool(openedx_tools.openedx_about, category="openedx-about")
        tools = [Tool(handler, category=category) for category, handlers in tools_per_category for handler in handlers]
        MCP_TOOLS.add_items(self, [about, *tools])
        register_agent(
            self,
            Agent(
                OPENEDX_PLUGIN_NAME,
                title="Open edX",
                description=(
                    "Creates, retrieves, lists and changes courses on the author's Open edX: course runs and "
                    "their sections, subsections, units and components, adds activities other plugins built, "
                    "and releases them to learners. It can't delete a course or anything in it."
                ),
                prompt=read_asset(__file__, "about.txt"),
                status=gettext_noop("Working on Open edX…"),
                tools=tuple(tools),
                runs_lms_operations=True,
            ),
        )
