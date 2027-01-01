import gc

import pytest

from sparkth.lib.hooks import (
    KeyedItemHook,
    PluginCollectionHook,
    PluginHook,
    get_permitted_items,
)
from sparkth.lib.plugins import PluginAccess, SparkthPlugin


def _plugin(name: str) -> SparkthPlugin:
    return SparkthPlugin(name)


class _Keyed:
    """Minimal item keyed by a composite ``(kind, version)``."""

    def __init__(self, kind: str, version: int) -> None:
        self.kind = kind
        self.version = version


def _keyed_hook() -> KeyedItemHook[tuple[str, int], _Keyed]:
    return KeyedItemHook(key=lambda item: (item.kind, item.version))


def test_plugin_hook_yields_added_item() -> None:
    hook: PluginHook[int] = PluginHook()
    plugin = _plugin("a")

    hook.add_item(plugin, 1)

    assert list(hook.iter_items()) == [(plugin, 1)]


def test_plugin_hook_keeps_only_last_item_per_plugin() -> None:
    hook: PluginHook[int] = PluginHook()
    plugin = _plugin("a")

    hook.add_item(plugin, 1)
    hook.add_item(plugin, 2)

    assert list(hook.iter_items()) == [(plugin, 2)]


def test_plugin_hook_iterates_sorted_by_plugin_name() -> None:
    hook: PluginHook[int] = PluginHook()
    plugin_b = _plugin("b")
    plugin_a = _plugin("a")

    hook.add_item(plugin_b, 2)
    hook.add_item(plugin_a, 1)

    assert list(hook.iter_items()) == [(plugin_a, 1), (plugin_b, 2)]


def test_collection_hook_appends_items_per_plugin() -> None:
    hook: PluginCollectionHook[int] = PluginCollectionHook()
    plugin = _plugin("a")

    hook.add_item(plugin, 1)
    hook.add_item(plugin, 2)

    assert list(hook.iter_items()) == [(plugin, 1), (plugin, 2)]


def test_collection_hook_flattens_sorted_by_plugin_name() -> None:
    hook: PluginCollectionHook[int] = PluginCollectionHook()
    plugin_b = _plugin("b")
    plugin_a = _plugin("a")

    hook.add_item(plugin_b, 3)
    hook.add_item(plugin_a, 1)
    hook.add_item(plugin_a, 2)

    assert list(hook.iter_items()) == [(plugin_a, 1), (plugin_a, 2), (plugin_b, 3)]


def test_hook_drops_items_when_plugin_is_garbage_collected() -> None:
    hook: PluginCollectionHook[int] = PluginCollectionHook()
    plugin = _plugin("a")
    hook.add_item(plugin, 1)

    del plugin
    gc.collect()

    assert list(hook.iter_items()) == []


def test_keyed_item_hook_get_returns_added_item() -> None:
    hook = _keyed_hook()
    item = _Keyed("thing_happened", 1)
    hook.add_item(item)

    assert hook.get(("thing_happened", 1)) is item


def test_keyed_item_hook_rejects_duplicate_key() -> None:
    hook = _keyed_hook()
    hook.add_item(_Keyed("thing_happened", 1))

    with pytest.raises(ValueError):
        hook.add_item(_Keyed("thing_happened", 1))


def test_keyed_item_hook_ignores_the_same_item_added_again() -> None:
    hook = _keyed_hook()
    item = _Keyed("thing_happened", 1)
    hook.add_item(item)

    hook.add_item(item)

    assert list(hook.iter_values()) == [item]


def test_keyed_item_hook_get_returns_none_for_unknown_key() -> None:
    hook = _keyed_hook()

    assert hook.get(("missing", 1)) is None


def test_keyed_item_hook_remove_deletes_item() -> None:
    hook = _keyed_hook()
    hook.add_item(_Keyed("thing_happened", 1))

    hook.remove(("thing_happened", 1))

    assert hook.get(("thing_happened", 1)) is None
    # Removal frees the key, so the same key can be registered again.
    hook.add_item(_Keyed("thing_happened", 1))


def test_keyed_item_hook_remove_is_noop_for_unknown_key() -> None:
    hook = _keyed_hook()

    # No KeyError for a key that was never registered.
    hook.remove(("missing", 1))


def test_keyed_item_hook_iter_values_yields_added_items_in_insertion_order() -> None:
    hook = _keyed_hook()
    # Added out of key order, so a hook that sorted by key would fail here.
    first = _Keyed("b", 1)
    second = _Keyed("a", 1)
    hook.add_item(first)
    hook.add_item(second)

    assert list(hook.iter_values()) == [first, second]


def test_keyed_item_hook_iter_values_is_empty_when_unused() -> None:
    hook = _keyed_hook()

    assert list(hook.iter_values()) == []


def test_permitted_items_leave_out_a_switched_off_plugin() -> None:
    hook: PluginHook[str] = PluginHook()
    alpha, beta = _plugin("alpha"), _plugin("beta")
    hook.add_item(alpha, "alpha item")
    hook.add_item(beta, "beta item")

    assert get_permitted_items(hook, PluginAccess(frozenset({"alpha"}), None)) == ["beta item"]


def test_permitted_items_leave_out_a_plugin_the_caller_may_not_use() -> None:
    hook: PluginHook[str] = PluginHook()
    alpha, beta = _plugin("alpha"), _plugin("beta")
    hook.add_item(alpha, "alpha item")
    hook.add_item(beta, "beta item")

    assert get_permitted_items(hook, PluginAccess(frozenset(), frozenset({"alpha"}))) == ["alpha item"]


def test_permitted_items_keep_every_item_of_a_collection_hook_in_plugin_order() -> None:
    hook: PluginCollectionHook[str] = PluginCollectionHook()
    alpha, beta = _plugin("alpha"), _plugin("beta")
    hook.add_items(beta, ["beta 1", "beta 2"])
    hook.add_item(alpha, "alpha 1")

    assert get_permitted_items(hook, PluginAccess(frozenset(), None)) == ["alpha 1", "beta 1", "beta 2"]


def test_permitted_items_keep_the_first_of_equal_items_by_equality() -> None:
    hook: PluginCollectionHook[list[int]] = PluginCollectionHook()
    alpha, beta = _plugin("alpha"), _plugin("beta")
    first, equal, other = [1], [1], [2]
    hook.add_items(alpha, [first, other])
    hook.add_item(beta, equal)

    permitted = get_permitted_items(hook, PluginAccess(frozenset(), None))

    assert permitted == [[1], [2]]
    assert permitted[0] is first
