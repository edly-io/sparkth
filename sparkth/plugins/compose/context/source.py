"""What every kind of context offers."""

from abc import ABC, abstractmethod


class ContextSource(ABC):
    """One kind of context, which formats itself and stays within its own cap."""

    @abstractmethod
    def format(self) -> str:
        """Format what this kind holds for the model.

        Returns:
            The text, or an empty string when it holds nothing.
        """

    @abstractmethod
    def prune(self) -> None:
        """Cut what this kind holds down to its cap, and record what was cut."""

    @classmethod
    @abstractmethod
    def get_token_cap(cls) -> int:
        """Get the most tokens this kind may take.

        Returns:
            The cap, in tokens.
        """
