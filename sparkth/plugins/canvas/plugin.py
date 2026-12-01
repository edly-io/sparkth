"""
Canvas LMS Plugin
"""

from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.canvas.agent import CANVAS_AGENT
from sparkth.plugins.canvas.config import CanvasConfig
from sparkth.plugins.canvas.constants import CANVAS_PLUGIN_NAME
from sparkth.plugins.canvas.tools import CANVAS_TOOLS
from sparkth.plugins.compose.lib.hooks import register_agent


class CanvasPlugin(SparkthPlugin):
    """
    Canvas LMS Integration Plugin

    Provides comprehensive Canvas LMS API integration with 30+ MCP tools for:
    - Checking the user's stored Canvas settings
    - Course CRUD operations
    - Module and module item management
    - Wiki page management
    - Quiz and question management

    Tools are contributed to the MCP_TOOLS hook in ``__init__``; each tool's
    description comes from its handler docstring.
    """

    def __init__(self) -> None:
        super().__init__(CANVAS_PLUGIN_NAME)
        CONFIG_SCHEMAS.add_item(self, CanvasConfig)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Canvas"),
                gettext_noop("Canvas LMS integration with tools for courses, modules, pages, and quizzes"),
            ),
        )
        MCP_TOOLS.add_items(self, CANVAS_TOOLS)
        register_agent(self, CANVAS_AGENT)
