"""The status the author reads while a step runs, as its agent and the agent's tools start and end."""

from collections.abc import Mapping
from typing import Any

from sparkth.lib.i18n import gettext, gettext_noop
from sparkth.plugins.compose.enums import TurnEventType

# A tool's status once its agent has called it more than once, e.g. "Checking the plan (attempt 3)…".
ATTEMPT_STATUS = gettext_noop("{status} (attempt {attempt})…")

ELLIPSIS = "…"


class StepStatus:
    """Works out the status the author reads from the events of a turn.

    - A step's agent gives its status when the step starts.
    - A tool with a status gives it when a call starts, with the attempt once the tool has been called again.
    - A call that ends gives its tool's status for the phase after it, or the agent's status when the tool has none.
    - A tool's status names the call's whole-number arguments in braces, which are filled in once it is translated.
    """

    def __init__(self) -> None:
        self._agent_status: str | None = None
        self._call_status_shown = False

    def get_status_or_none(self, event: dict[str, Any]) -> str | None:
        """Get the status the author reads once ``event`` happened, translated.

        Args:
            event: An event of the turn.

        Returns:
            The status, or None when the author's status stays as it is.
        """
        match event["type"]:
            case TurnEventType.ROUTED:
                self._agent_status = event.get("status")
                return self._translate(self._agent_status)
            case TurnEventType.TOOL_START:
                self._call_status_shown = bool(event.get("status"))
                return self._translate(event.get("status"), event.get("attempt", 1), event.get("status_values"))
            case TurnEventType.TOOL_END:
                shown, self._call_status_shown = self._call_status_shown, False
                if event.get("status"):
                    return self._translate(event["status"], event.get("attempt", 1), event.get("status_values"))
                return self._translate(self._agent_status if shown else None)
        return None

    @staticmethod
    def _translate(status: str | None, attempt: int = 1, values: Mapping[str, int] | None = None) -> str | None:
        """Translate ``status``, fill in ``values`` and name the attempt when it is past the first."""
        if not status:
            return None
        text = gettext(status)
        if values:
            text = text.format(**values)
        if attempt == 1:
            return text
        return gettext(ATTEMPT_STATUS).format(status=text.removesuffix(ELLIPSIS), attempt=attempt)
