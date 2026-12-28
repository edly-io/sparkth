"""FastAPI dependencies gating the plugin endpoints."""

from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN

require_plugin_use = PLUGIN_USE.require_for_object(PLUGIN, path_param="plugin_name")
