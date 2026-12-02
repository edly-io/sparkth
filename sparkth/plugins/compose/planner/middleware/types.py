"""Types the planner's middleware builds on."""

from collections.abc import Sequence
from dataclasses import dataclass

from sparkth.plugins.compose.planner.types import PlannedStep


@dataclass(frozen=True)
class Plan:
    """The plan a turn follows: its steps, and the numbers of the steps that may run next."""

    steps: Sequence[PlannedStep]
    allowed_numbers: tuple[int, ...]
