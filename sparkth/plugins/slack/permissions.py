"""Permissions the Slack plugin declares."""

from sparkth.lib.i18n import gettext_noop
from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.scopes import PLUGIN

# The category this plugin's permissions are listed under.
_CATEGORY = "Slack"

# Connecting and disconnecting the instance's Slack workspace, checked at the Slack plugin's scope.
WORKSPACE_CONNECT = Permission.create(
    "slack.workspace.connect",
    gettext_noop("Connect the Slack workspace"),
    gettext_noop("Connect a Slack workspace for every user, or disconnect it."),
    _CATEGORY,
    (PLUGIN,),
)
