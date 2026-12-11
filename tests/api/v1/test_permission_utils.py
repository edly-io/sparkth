"""Tests for the helpers the permission routes share.

Authored with LLM (Claude) assistance.
"""

from sparkth.api.v1.permissions.utils import get_scope_object_ids
from sparkth.lib.permissions import RoleAssignmentScope


def test_the_object_ids_of_scope_objects_are_their_ids() -> None:
    scopes = {RoleAssignmentScope("group", "7"), RoleAssignmentScope("group", "13")}
    assert get_scope_object_ids(scopes) == {"7", "13"}


def test_no_scope_objects_give_no_ids() -> None:
    assert get_scope_object_ids(set()) == set()


def test_every_object_stays_every_object() -> None:
    assert get_scope_object_ids(None) is None
