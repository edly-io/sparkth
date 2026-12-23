"""Public API for plugin command-line commands.

A plugin contributes a ``typer.Typer`` group with ``PLUGIN_CLI_APPS.add_item(self, app)``. Its
commands then run as ``sparkth <plugin-name> <command>``.
"""

from sparkth.cli.hooks import PLUGIN_CLI_APPS

__all__ = ["PLUGIN_CLI_APPS"]
