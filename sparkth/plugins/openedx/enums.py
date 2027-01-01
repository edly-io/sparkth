from enum import Enum


class Component(str, Enum):
    PROBLEM = "problem"
    HTML = "html"
    DRAG_AND_DROP = "drag-and-drop-v2"
    OPEN_RESPONSE = "openassessment"
