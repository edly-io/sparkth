"""Pydantic models of the permissions package."""

from collections.abc import Mapping

from pydantic import BaseModel


class PermissionCacheEntry(BaseModel):
    """One user's entry in the shared permission cache.

    Attributes:
        permission_cache_token: The permission cache token the entry was stored under.
        permission_grants: The pairs of scope name and object id for each permission name, with None as the object id
            at a scope without objects.
    """

    permission_cache_token: str
    permission_grants: Mapping[str, frozenset[tuple[str, str | None]]]
