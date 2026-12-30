"""The Canvas agent."""

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.canvas.constants import CANVAS_PLUGIN_NAME
from sparkth.plugins.canvas.tools import CANVAS_TOOLS
from sparkth.plugins.compose.lib.hooks import Agent

CANVAS_AGENT = Agent(
    CANVAS_PLUGIN_NAME,
    title="Canvas",
    description=(
        "Creates, retrieves and lists courses on the author's Canvas, and creates, retrieves, changes "
        "and deletes their modules, module items, pages, quizzes and quiz questions. It can't change "
        "or delete a course itself. "
        "Never use it to build a course from documents listed as storyboards (source storyboard): "
        "another agent does that."
    ),
    prompt=read_asset(__file__, "prompt.md"),
    status=gettext_noop("Working on Canvas…"),
    tools=tuple(CANVAS_TOOLS),
)
