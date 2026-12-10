"""The uploaded files as context."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sparkth.lib.llm import count_tokens, truncate_to_tokens
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.context.source import ContextSource

# Imported for type checking only, because a real import is a cycle: schemas.py imports planner/types.py,
# which imports context/__init__.py, which imports this file.
if TYPE_CHECKING:
    from sparkth.plugins.compose.schemas import UploadedFile


@dataclass(frozen=True)
class FileUsage:
    """How much of an uploaded file is used.

    Attributes:
        name: The file's name.
        retained_percent: Share of the file's text that is used; 0 when the file is dropped.
    """

    name: str
    retained_percent: int


@dataclass
class FileContext(ContextSource):
    """The files uploaded to the conversation.

    Attributes:
        files: The uploaded files, oldest first.
        pruned_file_usages: The files not used in full, in the files' order. Empty until the files are pruned.
    """

    files: list[UploadedFile] = field(default_factory=list)
    pruned_file_usages: list[FileUsage] = field(default_factory=list)

    def format(self) -> str:
        """Format each file as its name above its text.

        Returns:
            The files' text, or an empty string with no files.
        """
        return "\n\n".join(f"[File: {file.name}]\n\n{file.text}" for file in self.files)

    def prune(self) -> None:
        """Cut the files down to the cap, and record each file not used in full.

        Files are kept whole, oldest first, while they fit. The first file that doesn't fit keeps the start of
        its text, as much as still fits, and every file after it is dropped.
        """
        remaining_tokens = self.get_token_cap()
        kept_files: list[UploadedFile] = []
        pruned_file_usages: list[FileUsage] = []
        for file in self.files:
            file_tokens = count_tokens(file.text)
            if file_tokens <= remaining_tokens:
                kept_files.append(file)
                remaining_tokens -= file_tokens
                continue
            kept_text = truncate_to_tokens(file.text, remaining_tokens)
            remaining_tokens = 0
            if not kept_text:
                pruned_file_usages.append(FileUsage(file.name, 0))
                continue
            kept_files.append(file.model_copy(update={"text": kept_text}))
            # A file that lost any text never reads as whole, and one that kept any never reads as dropped.
            retained_percent = min(99, max(1, round(100 * len(kept_text) / len(file.text))))
            pruned_file_usages.append(FileUsage(file.name, retained_percent))
        self.files = kept_files
        self.pruned_file_usages = pruned_file_usages

    @classmethod
    def get_token_cap(cls) -> int:
        """Get the most tokens the uploaded files may take.

        Returns:
            The cap, in tokens.
        """
        return get_compose_settings().file_context_token_cap
