"""Moodle LMS Plugin"""

from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.moodle.agent import MOODLE_AGENT
from sparkth.plugins.moodle.config import MoodleConfig
from sparkth.plugins.moodle.constants import MOODLE_PLUGIN_NAME
from sparkth.plugins.moodle.tools import MOODLE_TOOLS


class MoodlePlugin(SparkthPlugin):
    """
    Moodle LMS Integration Plugin

    Provides Moodle web services integration with MCP tools for:
    - Checking the user's stored Moodle settings
    - Course creation and listing
    - Section, Page and Quiz authoring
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
        MCP_TOOLS.add_items(self, MOODLE_TOOLS)
        register_agent(self, MOODLE_AGENT)
