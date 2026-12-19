import typer

from sparkth.lib.hooks import PluginHook

# Each item is the command group a plugin contributes, mounted under the plugin's name.
PLUGIN_CLI_APPS: PluginHook[typer.Typer] = PluginHook()
