"""What every kind of context offers."""

from abc import ABC, abstractmethod


class ContextSource(ABC):
    """One kind of context, which formats itself and stays within the cap."""

    @abstractmethod
    def format(self) -> str:
        """Format this kind's content for the model.

        Returns:
            The text, or an empty string when there is no content.
        """

    @abstractmethod
    def prune(self) -> None:
        """Cut this kind's content down to the cap, and record what was cut."""
