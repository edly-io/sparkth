"""Types the plugin framework shares with the code that checks a caller's plugins."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PluginAccess:
    """The plugins a caller has switched off, and the plugins they may use.

    Attributes:
        disabled_plugins: names of the plugins switched off for the caller, system-wide or by their own preference
        allowed_plugins: names of the plugins the caller may use, or ``None`` when they may use every plugin
    """

    disabled_plugins: frozenset[str]
    allowed_plugins: frozenset[str] | None

    def permits(self, plugin_name: str) -> bool:
        """Check whether the caller may use a plugin, which is switched on and not out of their reach.

        Args:
            plugin_name: The name of the plugin to check.

        Returns:
            ``True`` when the plugin is not switched off and the caller may use it.
        """
        return plugin_name not in self.disabled_plugins and (
            self.allowed_plugins is None or plugin_name in self.allowed_plugins
        )
