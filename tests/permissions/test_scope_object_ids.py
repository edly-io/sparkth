"""Tests for reading the object ids that a set of scope objects names.

Authored with LLM (Claude) assistance.
"""

from sparkth.lib.permissions import get_scope_object_ids
from sparkth.lib.permissions.scopes import GROUP, PermissionScopeObject


def test_the_object_ids_of_scope_objects_are_their_ids() -> None:
    scope_objects = {PermissionScopeObject(GROUP, "7"), PermissionScopeObject(GROUP, "13")}
    assert get_scope_object_ids(scope_objects) == {"7", "13"}


def test_no_scope_objects_give_no_ids() -> None:
    assert get_scope_object_ids(set()) == set()


def test_every_object_stays_every_object() -> None:
    assert get_scope_object_ids(None) is None
