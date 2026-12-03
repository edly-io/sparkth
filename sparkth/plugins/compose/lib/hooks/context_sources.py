"""Hook through which a plugin gives Compose a source of context.

A *context source* is one kind of content Compose sends to the model with a message, such as the text
of uploaded files.

The hook is keyed by plugin, so Compose can leave out the sources of a plugin that is switched off for a
user or that the user may not use. A plugin registers a source from its ``__init__``::

    register_context_source(self, MyContextSource)
"""

from collections.abc import Collection

from sparkth.lib.hooks import PluginCollectionHook
from sparkth.lib.log import get_logger
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.lib.context_source import ContextSource
from sparkth.plugins.compose.lib.exceptions import ContextSourcesOverBudget, DuplicateContextSource

logger = get_logger(__name__)

COMPOSE_CONTEXT_SOURCES: PluginCollectionHook[type[ContextSource]] = PluginCollectionHook()


def _enforce_context_token_budget(context_sources: Collection[type[ContextSource]]) -> None:
    """Refuse ``context_sources`` whose token caps together exceed Compose's context token budget.

    Args:
        context_sources: the context sources to total, the one being registered included

    Raises:
        ContextSourcesOverBudget: the caps add up to more than the budget
    """
    total_token_cap = sum(source.get_token_cap() for source in context_sources)
    context_token_budget = get_compose_settings().context_token_budget
    if total_token_cap > context_token_budget:
        logger.error(
            "The context sources' token caps add up to %s, more than the budget of %s tokens",
            total_token_cap,
            context_token_budget,
        )
        raise ContextSourcesOverBudget(total_token_cap, context_token_budget)


def register_context_source(plugin: SparkthPlugin, source: type[ContextSource]) -> None:
    """Register ``plugin``'s context ``source`` on ``COMPOSE_CONTEXT_SOURCES``.

    Call this from a plugin's ``__init__``. The same source arriving again from another construction of
    the plugin is accepted.

    Args:
        plugin: the plugin that owns the source
        source: the source to register

    Raises:
        DuplicateContextSource: another source already holds the name
        ContextSourcesOverBudget: the source takes the sources' caps over Compose's context budget
    """
    registered = {registered_source for _, registered_source in COMPOSE_CONTEXT_SOURCES.iter_items()}
    if any(
        registered_source.name == source.name and registered_source is not source for registered_source in registered
    ):
        logger.error("Context source '%s' collides with a source already registered", source.name)
        raise DuplicateContextSource(source.name)
    _enforce_context_token_budget(registered | {source})
    COMPOSE_CONTEXT_SOURCES.add_item(plugin, source)


def get_available_context_sources(
    disabled_plugins: set[str], allowed_plugins: set[str] | None
) -> list[type[ContextSource]]:
    """Return the context sources Compose reads, in plugin-name order.

    A source registered by repeated constructions of one plugin is returned once.

    Args:
        disabled_plugins: plugins whose sources are left out
        allowed_plugins: the only plugins whose sources are returned, or None for every plugin

    Returns:
        The sources of the plugins that are neither disabled nor missing from the allowed ones.
    """
    offered: list[type[ContextSource]] = []
    for plugin, source in COMPOSE_CONTEXT_SOURCES.iter_items():
        if plugin.name in disabled_plugins:
            continue
        # allowed_plugins is None if the grant is global
        if allowed_plugins is None or plugin.name in allowed_plugins:
            offered.append(source)
    return list(dict.fromkeys(offered))
