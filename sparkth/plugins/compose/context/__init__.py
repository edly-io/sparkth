"""What a turn's model calls read besides the conversation, one class per kind of context."""

from dataclasses import dataclass, field

from sparkth.plugins.compose.constants import CONTEXT_HEADING
from sparkth.plugins.compose.context.documents import DocumentContext
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.context.source import ContextSource


@dataclass
class Context:
    """Everything a turn's model calls read besides the conversation.

    Attributes:
        files: The uploaded files.
        documents: The sections of the attached documents.
    """

    files: FileContext = field(default_factory=FileContext)
    documents: DocumentContext = field(default_factory=DocumentContext)

    def format(self) -> str:
        """Format every kind of context under one heading.

        Returns:
            The heading and each kind's text, or an empty string when every kind is empty.
        """
        sources: list[ContextSource] = [self.files, self.documents]
        text = "\n\n".join(filter(None, (source.format() for source in sources)))
        return f"{CONTEXT_HEADING}\n{text}" if text else ""
