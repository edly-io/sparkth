import weakref
from typing import Callable, Generic, Iterator, TypeVar

from sparkth.lib.plugins import SparkthPlugin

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
    """A flat hook, not grouped by plugin, holding items under a key derived from each item.

    A caller-supplied key function derives the key, which can be any hashable value: the
    item's name, a composite ``(event_type, version)``, or the type in an
    ``(exc_type, handler)`` entry. Adding a second item whose key is already present raises
    ``ValueError``. Callers that want a domain-specific error, or a no-op when the same item
    is added again, check ``get`` before ``add_item``.
    """

    def __init__(self, key: Callable[[T], K]) -> None:
        self._key = key
        self._items: dict[K, T] = {}

    def add_item(self, item: T) -> None:
        key = self._key(item)
        if key in self._items:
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
