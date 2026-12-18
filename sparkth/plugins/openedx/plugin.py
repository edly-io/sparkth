from fastapi import status

import sparkth.plugins.openedx.models  # noqa: F401  # registers tables in SQLModel metadata for Alembic
from sparkth.lib.cli import PLUGIN_CLI_APPS
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.cors import CORS_ORIGIN_SOURCES
from sparkth.lib.exceptions.handlers import register_exception_handler
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.compose.lib.studio import STUDIO_SESSION_PROVIDERS, StudioSessionProvider
from sparkth.plugins.openedx.agent import OPENEDX_AGENT
from sparkth.plugins.openedx.cli import app as cli_app
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.exceptions import (
    AuthorEmailAlreadyRegistered,
    AuthorEmailNotVerified,
    AuthorEmailTooLong,
    ComposeDisabledForCourse,
    CourseAccessCheckFailed,
    CourseAccessDenied,
    InvalidAuthorToken,
    OpenEdxSiteNotFound,
    StudioSessionExpired,
    StudioSessionRequired,
    StudioSessionsDisabled,
    StudioSessionStoreUnavailable,
)
from sparkth.plugins.openedx.routes import router
from sparkth.plugins.openedx.sites import get_studio_origins
from sparkth.plugins.openedx.studio.session import get_studio_site_id_or_none
from sparkth.plugins.openedx.studio.turns import authorize_studio_turn
from sparkth.plugins.openedx.tools import OPENEDX_TOOLS

# Registered here rather than in OpenEdxPlugin.__init__: a second registration of the same
# type raises, and the plugin class is instantiated more than once across a test session.
register_exception_handler(StudioSessionsDisabled, status.HTTP_404_NOT_FOUND)
register_exception_handler(OpenEdxSiteNotFound, status.HTTP_404_NOT_FOUND)
register_exception_handler(InvalidAuthorToken, status.HTTP_401_UNAUTHORIZED)
register_exception_handler(AuthorEmailNotVerified, status.HTTP_403_FORBIDDEN)
register_exception_handler(AuthorEmailAlreadyRegistered, status.HTTP_409_CONFLICT)
register_exception_handler(AuthorEmailTooLong, status.HTTP_422_UNPROCESSABLE_CONTENT)
register_exception_handler(CourseAccessDenied, status.HTTP_403_FORBIDDEN)
register_exception_handler(ComposeDisabledForCourse, status.HTTP_409_CONFLICT)
register_exception_handler(CourseAccessCheckFailed, status.HTTP_502_BAD_GATEWAY)
register_exception_handler(StudioSessionStoreUnavailable, status.HTTP_503_SERVICE_UNAVAILABLE)
register_exception_handler(StudioSessionExpired, status.HTTP_401_UNAUTHORIZED)
register_exception_handler(StudioSessionRequired, status.HTTP_403_FORBIDDEN)


class OpenEdxPlugin(SparkthPlugin):
    """
    Open edX Integration Plugin

    Provides comprehensive Open edX API integration with MCP tools for:
    - Checking the user's stored Open edX settings
    - Course CRUD operations
    - Section and subsection management
    - Unit, Problem and HTML Component Management
    - Releasing authored content to learners

    Tools are contributed to the MCP_TOOLS hook in ``__init__``; each tool's
    description comes from its handler docstring.

    It also lets a registered Open edX site open Compose sessions for its Studio authors: a
    route that trades an author's JWT for a Sparkth token, the browser origins those sites are
    served from, and a command to register a site. In such a session the tools act as the author
    with the author's own token, inside the course the turn was sent from, and Compose is told
    what the session lets each turn do.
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
        register_router(self, router)
        CORS_ORIGIN_SOURCES.add_item(self, get_studio_origins)
        PLUGIN_CLI_APPS.add_item(self, cli_app)
        STUDIO_SESSION_PROVIDERS.add_item(
            self, StudioSessionProvider(get_studio_site_id_or_none, authorize_studio_turn)
        )
