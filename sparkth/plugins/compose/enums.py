"""Enums shared across the compose plugin."""

from enum import StrEnum


class PlannerModel(StrEnum):
    """Which model the planner runs on."""

    SMALL = "small"
    SAME_AS_COMPOSE = "same_as_compose"


class ResponseGenerationStatus(StrEnum):
    """Where a streamed reply's writing stands."""

    GENERATING = "generating"


class DocumentSectionProcessingStatus(StrEnum):
    """What a streamed reply does with a document section."""

    SCANNING_SECTION = "scanning_section"
    SECTION_CONFIRMED = "section_confirmed"


class ToolExecutionStatus(StrEnum):
    """Where a tool call stands, as reported on a streamed reply or kept with a stored one."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class StepOutcome(StrEnum):
    """How a step stands once its agent has replied."""

    IN_PROGRESS = "in_progress"
    FINISHED = "finished"
    FAILED = "failed"
    RETURNED_TO_PLANNER = "returned_to_planner"


class TurnEventType(StrEnum):
    """What one event of a running turn reports."""

    ROUTED = "routed"
    PLAN = "plan"
    PLAN_STEP = "plan_step"
    PLAN_DROPPED = "plan_dropped"
    TOKEN = "token"
    TOOL_START = "tool_start"
    TOOL_END = "tool_end"
    LIMIT_REACHED = "limit_reached"
    USAGE = "usage"
    FINAL = "final"
    STRUCTURED_REPLY = "structured_reply"
    STEP_STATUS_UPDATED = "step_status_updated"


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
