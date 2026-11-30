"""Moodle LMS Plugin"""

from collections.abc import Callable
from typing import Any

import sparkth.plugins.moodle.tools as moodle_tools
from sparkth.lib.assets import read_asset
from sparkth.lib.compose.hooks import Agent, register_agent
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS, Tool
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.moodle.config import MoodleConfig
from sparkth.plugins.moodle.constants import MOODLE_PLUGIN_NAME


class MoodlePlugin(SparkthPlugin):
    """
    Moodle LMS Integration Plugin

    Provides Moodle web services integration with MCP tools for:
    - Moodle vocabulary, structure and publish semantics (``moodle_about``)
    - Checking the user's stored Moodle settings
    - Course creation and listing
    - Section, Page and Quiz authoring

    Compose gets an agent that runs all of them but the about tool, whose text is the agent's prompt.
    """

    def __init__(self) -> None:
        super().__init__(MOODLE_PLUGIN_NAME)
        CONFIG_SCHEMAS.add_item(self, MoodleConfig)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Moodle"),
                gettext_noop("Moodle integration with tools for courses, sections, pages, and quizzes"),
            ),
        )
        tools_per_category: list[tuple[str, list[Callable[..., Any]]]] = [
            ("moodle-settings", [moodle_tools.moodle_check_settings]),
            (
                "moodle-courses",
                [
                    moodle_tools.moodle_list_courses,
                    moodle_tools.moodle_create_course,
                ],
            ),
            (
                "moodle-content",
                [
                    moodle_tools.moodle_create_section,
                    moodle_tools.moodle_create_page,
                    moodle_tools.moodle_create_quiz,
                ],
            ),
        ]
        about = Tool(moodle_tools.moodle_about, category="moodle-about")
        tools = [Tool(handler, category=category) for category, handlers in tools_per_category for handler in handlers]
        MCP_TOOLS.add_items(self, [about, *tools])
        register_agent(
            self,
            Agent(
                MOODLE_PLUGIN_NAME,
                title="Moodle",
                description=(
                    "Creates and lists courses on the author's Moodle: courses and their sections, pages and "
                    "quizzes. It can't retrieve, change or delete what a course holds."
                ),
                prompt=read_asset(__file__, "about.txt"),
                status=gettext_noop("Working on Moodle…"),
                tools=tuple(tools),
                runs_lms_operations=True,
            ),
        )
