"""The PXC plugin: hosts a PXC learning activity and owns its data.

Exception mappings are registered at module level, not in ``__init__``: the loader constructs
the plugin once but its own tests construct it again, and ``register_exception_handler`` builds
a fresh handler closure on every call, so a second registration is a genuine duplicate rather
than a repeat of the same one. The Compose agent and the MCP tools are per plugin instance,
so they register in ``__init__``.
"""

from fastapi import APIRouter, Depends

from sparkth.lib.content.hooks import ContentContributor, register_content_contributor
from sparkth.lib.exceptions.handlers import register_exception_handler
from sparkth.lib.frontend.hooks import (
    DISPLAY_INFO,
    FRONTEND_APPS,
    SIDEBAR_ENTRIES,
    DisplayInfo,
    FrontendApp,
    SidebarEntry,
)
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.pxc.agent import PXC_ACTIVITY_BUILDER
from sparkth.plugins.pxc.constants import (
    PXC_AUTHOR_ONLY_EXCEPTIONS,
    PXC_CORS_HEADERS,
    PXC_EXCEPTION_STATUSES,
    PXC_PLUGIN_NAME,
)
from sparkth.plugins.pxc.contributor import build_pxc_block, list_pxc_options, record_pxc_placement
from sparkth.plugins.pxc.routes import router as learner_router
from sparkth.plugins.pxc.routes.activities import router as activity_router
from sparkth.plugins.pxc.tools import PXC_TOOLS

# Errors the embed page can hit carry CORS headers so it can read them.
for exc_type, status_code in PXC_EXCEPTION_STATUSES.items():
    headers = None if issubclass(exc_type, PXC_AUTHOR_ONLY_EXCEPTIONS) else PXC_CORS_HEADERS
    register_exception_handler(exc_type, status_code, headers)

# PLUGIN_ROUTERS keeps one router per plugin, so both surfaces go in under one parent.
pxc_router = APIRouter()
# The learner routes carry a launch token instead, so they need no plugin.use.
pxc_router.include_router(learner_router)
pxc_router.include_router(
    activity_router, dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, object_id=PXC_PLUGIN_NAME))]
)


class PxcPlugin(SparkthPlugin):
    """Hosts PXC activities, builds new ones from chat, serves them to learners inside another
    LMS's course."""

    def __init__(self) -> None:
        super().__init__(PXC_PLUGIN_NAME)
        register_router(self, pxc_router)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("PXC Activities"),
                gettext_noop("Portable, sandboxed learning activities hosted by Sparkth"),
            ),
        )
        SIDEBAR_ENTRIES.add_item(self, SidebarEntry(gettext_noop("Activities"), icon="blocks", order=2))
        FRONTEND_APPS.add_item(self, FrontendApp())
        MCP_TOOLS.add_items(self, PXC_TOOLS)
        register_agent(self, PXC_ACTIVITY_BUILDER)
        register_content_contributor(
            self,
            ContentContributor(
                "pxc",
                "A portable, sandboxed PXC learning activity hosted by Sparkth: a bundled sample "
                "or an activity the author may place",
                # Each key is an LMS publishing plugin's registered name, written as a literal so
                # this plugin imports no LMS plugin. These keys are the only place it names an LMS.
                {"openedx": build_pxc_block},
                list_pxc_options,
                record_pxc_placement,
            ),
        )
