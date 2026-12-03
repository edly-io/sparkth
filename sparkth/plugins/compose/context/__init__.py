"""What a turn's model calls read besides the conversation, one class per kind of context."""

from dataclasses import dataclass, field

from sparkth.plugins.compose.constants import CONTEXT_HEADING
from sparkth.plugins.compose.context.files import FileContext


@dataclass
class Context:
    """Everything a turn's model calls read besides the conversation.

    Attributes:
        files: The uploaded files.
    """

    files: FileContext = field(default_factory=FileContext)

    def format(self) -> str:
        """Format every kind of context under one heading.

        Returns:
            The heading and each kind's text, or an empty string when no kind holds anything.
        """
        text = self.files.format()
        return f"{CONTEXT_HEADING}\n{text}" if text else ""
