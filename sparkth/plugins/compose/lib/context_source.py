"""What a plugin implements to give Compose a source of context.

A *context source* is one kind of content Compose sends to the model with a message, besides the
conversation itself, such as the text of uploaded files.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Self

# Only for type checking: the schemas import the planner, which imports the hooks that import this module.
if TYPE_CHECKING:
    from sparkth.plugins.compose.schemas import UploadedFile


@dataclass(frozen=True)
class TurnInput:
    """What a source loads its context from.

    Attributes:
        saved: What the source saved with the latest reply, or None.
        uploaded_files: The conversation's uploaded files, this message's included.
    """

    saved: Any
    uploaded_files: list[UploadedFile]


class ContextSource(ABC):
    """One kind of context, capped on its own.

    Attributes:
        name: Identifies the source in a reply's saved context.
    """

    name: ClassVar[str]

    @classmethod
    @abstractmethod
    def get_token_cap(cls) -> int:
        """Return the cap.

        Returns:
            The most tokens the source's context may hold.
        """

    @classmethod
    @abstractmethod
    async def load(cls, turn: TurnInput) -> Self:
        """Load the source's context for one turn.

        Args:
            turn: what the context is loaded from

        Returns:
            The source, holding its context.
        """

    @abstractmethod
    def format(self) -> str:
        """Render the context as the model reads it.

        Returns:
            The text, empty when the source holds nothing.
        """
