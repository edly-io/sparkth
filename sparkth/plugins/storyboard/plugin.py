from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.storyboard import models  # noqa: F401 — registers tables in SQLModel metadata for Alembic
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME


class StoryboardPlugin(SparkthPlugin):
    """Builds courses from approved storyboards."""

    def __init__(self) -> None:
        super().__init__(STORYBOARD_PLUGIN_NAME)
        DISPLAY_INFO.add_item(
            self,
            DisplayInfo(
                gettext_noop("Storyboards"),
                gettext_noop("Build courses from approved storyboards"),
            ),
        )
