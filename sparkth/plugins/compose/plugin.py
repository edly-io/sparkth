from fastapi import status

from sparkth.lib.analytics import register_event_schemas, register_summary_figure
from sparkth.lib.config.hooks import CONFIG_ADAPTERS, CONFIG_SCHEMAS
from sparkth.lib.documents import DOCUMENT_DELETED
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
from sparkth.lib.log import get_logger
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.compose.analytics import events
from sparkth.plugins.compose.analytics.reads import SUMMARY_FIGURES_COMPOSE
from sparkth.plugins.compose.config import ComposeUserConfig, get_compose_settings
from sparkth.plugins.compose.constants import COMPOSE_PLUGIN_NAME
from sparkth.plugins.compose.exceptions import (
    AIKeyDeactivated,
    AIKeyHasNoModel,
    AIKeyNotFound,
    ApprovedPlanGone,
    ConversationBusy,
    ConversationNotFound,
    DocumentNotFound,
    ProviderFailedTurn,
    SiteAIKeyUnavailable,
    SiteModelOverrideRefused,
    StudioContextRefused,
    StudioDocumentsNotAllowed,
    TurnFailedUnexpectedly,
    TurnNotRunning,
    UploadedFilesTooLarge,
)
from sparkth.plugins.compose.lib.exceptions import ChangeSetNotFound
from sparkth.plugins.compose.models import (  # noqa: F401 — registers tables in SQLModel metadata for Alembic
    Conversation,
    Message,
)
from sparkth.plugins.compose.routes import compose_router
from sparkth.plugins.compose.service import detach_deleted_document

logger = get_logger(__name__)

# Registered here rather than in ComposePlugin.__init__: a second registration of the same
# type raises, and the plugin class is instantiated more than once across a test session.
register_exception_handler(ConversationBusy, status.HTTP_409_CONFLICT)
register_exception_handler(ConversationNotFound, status.HTTP_404_NOT_FOUND)
register_exception_handler(DocumentNotFound, status.HTTP_404_NOT_FOUND)
register_exception_handler(UploadedFilesTooLarge, status.HTTP_413_CONTENT_TOO_LARGE)
register_exception_handler(AIKeyNotFound, status.HTTP_404_NOT_FOUND)
register_exception_handler(AIKeyHasNoModel, status.HTTP_422_UNPROCESSABLE_CONTENT)
register_exception_handler(AIKeyDeactivated, status.HTTP_409_CONFLICT)
register_exception_handler(SiteAIKeyUnavailable, status.HTTP_503_SERVICE_UNAVAILABLE)
register_exception_handler(SiteModelOverrideRefused, status.HTTP_403_FORBIDDEN)
register_exception_handler(StudioContextRefused, status.HTTP_403_FORBIDDEN)
register_exception_handler(StudioDocumentsNotAllowed, status.HTTP_403_FORBIDDEN)
register_exception_handler(ProviderFailedTurn, status.HTTP_502_BAD_GATEWAY)
register_exception_handler(TurnFailedUnexpectedly, status.HTTP_500_INTERNAL_SERVER_ERROR)
register_exception_handler(TurnNotRunning, status.HTTP_404_NOT_FOUND)
register_exception_handler(ChangeSetNotFound, status.HTTP_404_NOT_FOUND)
register_exception_handler(ApprovedPlanGone, status.HTTP_410_GONE)


class ComposePlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__(COMPOSE_PLUGIN_NAME)
        # Read before anything registers, so a setting that cannot be read keeps the plugin from loading.
        get_compose_settings()
        register_router(self, compose_router)
        DOCUMENT_DELETED.add_item(self, detach_deleted_document)
        CONFIG_SCHEMAS.add_item(self, ComposeUserConfig)
        CONFIG_ADAPTERS.add_item(self, LLMConfigAdapter())
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Compose"),
                gettext_noop("Transform your resources into courses with AI"),
                icon="plus",
            ),
        )
        SIDEBAR_ENTRIES.add_item(self, SidebarEntry(gettext_noop("Compose"), icon="plus", order=1))
        FRONTEND_APPS.add_item(self, FrontendApp())

        register_event_schemas(self, events)
        for figure in SUMMARY_FIGURES_COMPOSE:
            register_summary_figure(self, figure)
