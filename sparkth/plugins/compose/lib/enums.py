"""Enums the Compose plugin shares with other plugins."""

from enum import StrEnum


class OptionsFence(StrEnum):
    """The tag of the fenced block that offers the author choices."""

    MULTIPLE = "options"
    SINGLE = "options single"


class StudioSurface(StrEnum):
    """The Studio page a turn is sent from."""

    OUTLINE = "outline"
    UNIT = "unit"
    SETTINGS = "settings"


class ChangeAction(StrEnum):
    """What a turn did to a course block."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
