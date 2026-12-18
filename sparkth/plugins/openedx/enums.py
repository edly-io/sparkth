from enum import Enum, StrEnum


class Component(str, Enum):
    PROBLEM = "problem"
    HTML = "html"


class UndoStatus(StrEnum):
    """What became of one block an author asked to undo."""

    UNDONE = "undone"
    ALREADY_UNDONE = "already_undone"
    ALREADY_GONE = "already_gone"
    NOT_IN_CHANGE_SET = "not_in_change_set"
    FAILED = "failed"
