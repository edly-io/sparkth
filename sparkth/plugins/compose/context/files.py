"""The uploaded files as context."""

from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import MAX_COMBINED_UPLOAD_MB
from sparkth.plugins.compose.context.source import ContextSource


class UploadedFile(BaseModel):
    """A file uploaded from the computer, as the text read from it."""

    name: str = Field(max_length=255)
    text: str = Field(max_length=MAX_COMBINED_UPLOAD_MB * 1024 * 1024)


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
        return get_compose_settings().file_context_token_budget
