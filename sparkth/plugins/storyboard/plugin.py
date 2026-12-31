from fastapi import APIRouter, Depends, status

from sparkth.lib.documents import DOCUMENT_DELETED
from sparkth.lib.exceptions.handlers import register_exception_handler
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.storyboard import models  # noqa: F401 — registers tables in SQLModel metadata for Alembic
from sparkth.plugins.storyboard.agent import STORYBOARD_AGENT
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.exceptions import ChangeSetNotFound
from sparkth.plugins.storyboard.routes import router
from sparkth.plugins.storyboard.service import delete_storyboard_document

register_exception_handler(ChangeSetNotFound, status.HTTP_404_NOT_FOUND)

storyboard_router = APIRouter()
storyboard_router.include_router(
    router, dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, object_id=STORYBOARD_PLUGIN_NAME))]
)


class StoryboardPlugin(SparkthPlugin):
    """Builds courses from approved storyboards."""

    def __init__(self) -> None:
        super().__init__(STORYBOARD_PLUGIN_NAME)
        register_router(self, storyboard_router)
        DOCUMENT_DELETED.add_item(self, delete_storyboard_document)
        register_agent(self, STORYBOARD_AGENT)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Storyboards"),
                gettext_noop("Build courses from approved storyboards"),
            ),
        )
