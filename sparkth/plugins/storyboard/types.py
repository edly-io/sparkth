"""Types shared by the storyboard plugin's services."""

from dataclasses import dataclass

from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.types import Storyboard


@dataclass(frozen=True)
class ReadStoryboard:
    """An attached storyboard as it was read, with the reader that read it.

    Attributes:
        storyboard: The storyboard, at the revision it was read.
        reader: The reader of the storyboard's source, which can also fetch the files the storyboard refers to.
    """

    storyboard: Storyboard
    reader: StoryboardReader
