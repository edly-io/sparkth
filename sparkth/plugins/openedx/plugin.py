from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.openedx.agent import OPENEDX_AGENT
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.course_writer import OPENEDX_COURSE_WRITER
from sparkth.plugins.openedx.tools import OPENEDX_TOOLS
from sparkth.plugins.storyboard.lib.hooks import register_course_writer


class OpenEdxPlugin(SparkthPlugin):
    """
    Open edX Integration Plugin

    Provides comprehensive Open edX API integration with MCP tools for:
    - Checking the user's stored Open edX settings
    - Course CRUD operations
    - Section and subsection management
    - Unit, Problem and HTML Component Management
    - Releasing authored content to learners
    - Creating a course from storyboard changes, through its course writer

    Tools are contributed to the MCP_TOOLS hook in ``__init__``; each tool's
    description comes from its handler docstring.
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
        MCP_TOOLS.add_items(self, OPENEDX_TOOLS)
        register_agent(self, OPENEDX_AGENT)
        register_course_writer(self, OPENEDX_COURSE_WRITER)
