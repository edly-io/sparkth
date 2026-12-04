"""The uploaded files as context."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.context.source import ContextSource

# Imported for type checking only, because a real import is a cycle: schemas.py imports planner/types.py,
# which imports context/__init__.py, which imports this file.
if TYPE_CHECKING:
    from sparkth.plugins.compose.schemas import UploadedFile


@dataclass
class FileContext(ContextSource):
    """The files uploaded to the conversation.

    Attributes:
        files: The uploaded files, oldest first.
    """

    files: list[UploadedFile] = field(default_factory=list)

    def format(self) -> str:
        """Format each file as its name above its text.

        Returns:
            The files' text, or an empty string with no files.
        """
        return "\n\n".join(f"[File: {file.name}]\n\n{file.text}" for file in self.files)

    @classmethod
    def get_token_cap(cls) -> int:
        """Get the most tokens the uploaded files may take.

        Returns:
            The cap, in tokens.
        """
        return get_compose_settings().file_context_token_cap
