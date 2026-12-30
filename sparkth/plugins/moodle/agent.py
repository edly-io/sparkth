"""The Moodle agent."""

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.moodle.constants import MOODLE_PLUGIN_NAME
from sparkth.plugins.moodle.tools import MOODLE_TOOLS

MOODLE_AGENT = Agent(
    MOODLE_PLUGIN_NAME,
    title="Moodle",
    description=(
        "Creates and lists courses on the author's Moodle: courses and their sections, pages and "
        "quizzes. It can't retrieve, change or delete what a course holds. "
        "Never use it to build a course from documents listed as storyboards (source storyboard): "
        "another agent does that."
    ),
    prompt=read_asset(__file__, "prompt.md"),
    status=gettext_noop("Working on Moodle…"),
    tools=tuple(MOODLE_TOOLS),
)
