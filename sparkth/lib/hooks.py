import weakref
from typing import Callable, Generic, Iterator, TypeVar

from sparkth.lib.plugins import PluginAccess, SparkthPlugin

T = TypeVar("T")
K = TypeVar("K")


class BasePluginHook(Generic[T]):
    def __init__(self) -> None:
        self._items: weakref.WeakKeyDictionary[SparkthPlugin, T] = weakref.WeakKeyDictionary()

    def _iter_plugin_items(self) -> Iterator[tuple[SparkthPlugin, T]]:
        items = list(self._items.items())

        # Sort items by alphabetical plugin name
        items.sort(key=lambda item: item[0].name)

        yield from items


class PluginHook(BasePluginHook[T]):
    """A hook that holds a single item per plugin (the last one added wins)."""

    def add_item(self, plugin: SparkthPlugin, item: T) -> None:
        self._items[plugin] = item

    def iter_items(self) -> Iterator[tuple[SparkthPlugin, T]]:
        yield from self._iter_plugin_items()


class PluginCollectionHook(BasePluginHook[list[T]]):
    """A hook that holds a list of items per plugin."""

    def add_item(self, plugin: SparkthPlugin, item: T) -> None:
        self.add_items(plugin, [item])

    def add_items(self, plugin: SparkthPlugin, items: list[T]) -> None:
        if plugin not in self._items:
            self._items[plugin] = []
        self._items[plugin].extend(items)

    def iter_items(self) -> Iterator[tuple[SparkthPlugin, T]]:
        for plugin, plugin_items in self._iter_plugin_items():
            for plugin_item in plugin_items:
                yield plugin, plugin_item


class KeyedItemHook(Generic[K, T]):
    """A flat hook, not grouped by plugin, that holds each item under a key derived from the item.

    Adding the same item again is a no-op, so a module imported twice stays harmless. A caller that
    wants its own error catches the ValueError and raises that error in its place.

    Args:
        key: function that derives an item's key, such as its name or its event type and version

    Raises:
        ValueError: an item is added under a key that a different item already holds
    """

    def __init__(self, key: Callable[[T], K]) -> None:
        self._key = key
        self._items: dict[K, T] = {}

    def add_item(self, item: T) -> None:
        key = self._key(item)
        if key in self._items and self._items[key] is not item:
            raise ValueError(f"Duplicate hook item for key {key!r}")
        self._items[key] = item

    def get(self, key: K) -> T | None:
        """Return the item registered under ``key``, or ``None`` if none is registered."""
        return self._items.get(key)

    def remove(self, key: K) -> None:
        """Remove the item registered under ``key`` if present; a no-op otherwise.

        Lets callers undo a registration (e.g. test cleanup) without reaching into
        the hook's internal storage.
        """
        self._items.pop(key, None)

    def iter_values(self) -> Iterator[T]:
        """Yield the registered items in insertion order."""
        yield from self._items.values()


def get_permitted_items[T](hook: PluginHook[T] | PluginCollectionHook[T], access: PluginAccess) -> list[T]:
    """Get the items of the plugins a caller may use, in the order of the hook.

    - Items come grouped by plugin, sorted by plugin name.
    - Of equal items, only the first is kept. Items are compared by equality, so they need not be hashable.

    Args:
        hook: The hook to read the items from.
        access: The plugins the caller has switched off and may use.

    Returns:
        The permitted items, without repeats.
    """
    items: list[T] = []
    for plugin, item in hook.iter_items():
        if access.permits(plugin.name) and item not in items:
            items.append(item)
    return items
