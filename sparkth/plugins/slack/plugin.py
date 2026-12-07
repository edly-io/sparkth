"""Slack TA Bot plugin for Sparkth."""

from fastapi import status

import sparkth.plugins.slack.models  # noqa: F401 — registers tables in SQLModel metadata for Alembic
from sparkth.lib.config.hooks import CONFIG_ADAPTERS, CONFIG_SCHEMAS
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
from sparkth.lib.llm import LLMConfigAdapter
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.slack.config import SlackConfig
from sparkth.plugins.slack.constants import SLACK_PLUGIN_NAME
from sparkth.plugins.slack.exceptions import WorkspaceAlreadyConnectedError
from sparkth.plugins.slack.routes import router

# Registered here, not in Slack.__init__: the class is constructed more than once and a second
# registration of the same type raises.
register_exception_handler(WorkspaceAlreadyConnectedError, status.HTTP_409_CONFLICT)


class Slack(SparkthPlugin):
    """Slack TA Bot — OAuth-connected RAG assistant for Slack workspaces."""

    def __init__(self) -> None:
        super().__init__(SLACK_PLUGIN_NAME)
        CONFIG_SCHEMAS.add_item(self, SlackConfig)
        CONFIG_ADAPTERS.add_item(self, LLMConfigAdapter())
        register_router(self, router)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Slack TA Bot"),
                gettext_noop("Answer student questions in Slack from your course materials"),
                icon="slack",
            ),
        )
        SIDEBAR_ENTRIES.add_item(self, SidebarEntry(gettext_noop("Slack TA Bot"), icon="slack", order=3))
        FRONTEND_APPS.add_item(self, FrontendApp())
