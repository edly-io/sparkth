"""Request and response models of the storyboard plugin's routes."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from sparkth.plugins.storyboard.enums import AttachLinkError


class AttachStoryboardsRequest(BaseModel):
    """The links an author pasted to attach as storyboards.

    Attributes:
        links: The pasted links, at least one; each is stripped of whitespace and must not be blank.
    """

    links: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]] = Field(
        min_length=1, max_length=20
    )


class AttachedStoryboard(BaseModel):
    """A storyboard attached as a document.

    Attributes:
        id: The document's id.
        name: The storyboard's title in its source.
        source: The source of the document, always the storyboard plugin's name.
    """

    id: int
    name: str
    source: str


class StoryboardLinkError(BaseModel):
    """Why one pasted link was not attached.

    Attributes:
        link: The link as pasted, without surrounding whitespace.
        error: The reason the link was refused.
        source: The label of the source that recognised the link, for a link it could not read.
        readers: The labels of the sources Sparkth can read, only for a link that no source recognises.
    """

    link: str
    error: AttachLinkError
    source: str | None = None
    readers: list[str] = []


class AttachStoryboardsResponse(BaseModel):
    """What came of pasting links, link by link.

    Attributes:
        documents: The storyboards attached, in the order their links first appeared.
        errors: The links that were not attached, in the order they first appeared.
    """

    documents: list[AttachedStoryboard]
    errors: list[StoryboardLinkError]
