"""The Open edX agent."""

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.tools import OPENEDX_TOOLS

OPENEDX_AGENT = Agent(
    OPENEDX_PLUGIN_NAME,
    title="Open edX",
    description=(
        "Creates, retrieves, lists and changes courses on the author's Open edX: course runs and "
        "their sections, subsections, units and components, adds activities other plugins built, "
        "and releases them to learners. It can't delete a course or anything in it. "
        "Never use it to build a course from documents listed as storyboards (source storyboard): "
        "another agent does that."
    ),
    prompt=read_asset(__file__, "prompt.md"),
    status=gettext_noop("Working on Open edX…"),
    tools=tuple(OPENEDX_TOOLS),
)
