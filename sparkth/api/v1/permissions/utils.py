"""Helpers the permission routes share.

Authored with LLM (Claude) assistance.
"""

from collections.abc import Iterable

from sparkth.lib.permissions.scopes import PermissionScopeObject


def get_scope_object_ids(scopes: Iterable[PermissionScopeObject] | None) -> set[str] | None:
    """Get the object ids that a set of scope objects names.

    A scope object of an ancestor scope gives its id too. So the ids name the objects of one scope only when
    that scope has no ancestor object, as a role or a group has none.

    Args:
        scopes: The scope objects, or ``None`` when every object is meant.

    Returns:
        The object ids, or ``None`` when every object is meant.
    """
    if scopes is None:
        return None
    return {scope.scope_object_id for scope in scopes}
