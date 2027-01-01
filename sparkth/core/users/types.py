"""Value objects of the users package."""

from dataclasses import dataclass

from sparkth.core.models.user_mapping import LmsUserMapping


@dataclass(frozen=True)
class LmsUserMappingConflict:
    """An active mapping that holds a key a create needs, with whether its Sparkth user is active.

    Attributes:
        mapping: The mapping that holds the key.
        is_user_active: False when the mapping's Sparkth user is soft-deleted or no longer exists.
    """

    mapping: LmsUserMapping
    is_user_active: bool
