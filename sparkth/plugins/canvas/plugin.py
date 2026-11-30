"""
Canvas LMS Plugin
"""

from collections.abc import Callable
from typing import Any

import sparkth.plugins.canvas.tools as canvas_tools
from sparkth.lib.assets import read_asset
from sparkth.lib.compose.hooks import Agent, register_agent
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS, Tool
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.canvas.config import CanvasConfig
from sparkth.plugins.canvas.constants import CANVAS_PLUGIN_NAME


class CanvasPlugin(SparkthPlugin):
    """
    Canvas LMS Integration Plugin

    Provides comprehensive Canvas LMS API integration with 30+ MCP tools for:
    - Canvas vocabulary, structure and publish semantics (``canvas_about``)
    - Checking the user's stored Canvas settings
    - Course CRUD operations
    - Module and module item management
    - Wiki page management
    - Quiz and question management

    Tools are contributed to the MCP_TOOLS hook in ``__init__``; each tool's
    description comes from its handler docstring. Compose gets an agent that runs all of them but
    the about tool, whose text is the agent's prompt.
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
        tools_per_category: list[tuple[str, list[Callable[..., Any]]]] = [
            ("canvas-settings", [canvas_tools.canvas_check_settings]),
            (
                "canvas-courses",
                [
                    canvas_tools.canvas_get_courses,
                    canvas_tools.canvas_get_course,
                    canvas_tools.canvas_create_course,
                ],
            ),
            (
                "canvas-modules",
                [
                    canvas_tools.canvas_list_modules,
                    canvas_tools.canvas_get_module,
                    canvas_tools.canvas_create_module,
                    canvas_tools.canvas_update_module,
                    canvas_tools.canvas_delete_module,
                ],
            ),
            (
                "canvas-module-items",
                [
                    canvas_tools.canvas_list_module_items,
                    canvas_tools.canvas_get_module_item,
                    canvas_tools.canvas_create_module_item,
                    canvas_tools.canvas_update_module_item,
                    canvas_tools.canvas_delete_module_item,
                ],
            ),
            (
                "canvas-pages",
                [
                    canvas_tools.canvas_list_pages,
                    canvas_tools.canvas_get_page,
                    canvas_tools.canvas_create_page,
                    canvas_tools.canvas_update_page,
                    canvas_tools.canvas_delete_page,
                ],
            ),
            (
                "canvas-quizzes",
                [
                    canvas_tools.canvas_list_quizzes,
                    canvas_tools.canvas_get_quiz,
                    canvas_tools.canvas_create_quiz,
                    canvas_tools.canvas_update_quiz,
                    canvas_tools.canvas_delete_quiz,
                ],
            ),
            (
                "canvas-questions",
                [
                    canvas_tools.canvas_list_questions,
                    canvas_tools.canvas_get_question,
                    canvas_tools.canvas_create_question,
                    canvas_tools.canvas_update_question,
                    canvas_tools.canvas_delete_question,
                ],
            ),
        ]
        about = Tool(canvas_tools.canvas_about, category="canvas-about")
        tools = [Tool(handler, category=category) for category, handlers in tools_per_category for handler in handlers]
        MCP_TOOLS.add_items(self, [about, *tools])
        register_agent(
            self,
            Agent(
                CANVAS_PLUGIN_NAME,
                title="Canvas",
                description=(
                    "Creates, retrieves and lists courses on the author's Canvas, and creates, retrieves, changes "
                    "and deletes their modules, module items, pages, quizzes and quiz questions. It can't change "
                    "or delete a course itself."
                ),
                prompt=read_asset(__file__, "about.txt"),
                status=gettext_noop("Working on Canvas…"),
                tools=tuple(tools),
                runs_lms_operations=True,
            ),
        )
