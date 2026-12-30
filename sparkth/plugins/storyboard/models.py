"""Database tables of the storyboard plugin."""

from sqlalchemy import UniqueConstraint
from sqlmodel import Field

from sparkth.lib.models import TimestampedModel


class StoryboardDocument(TimestampedModel, table=True):
    """The link between an attached document and the storyboard it was read from.

    Attributes:
        id: The row's primary key.
        user_id: The author who attached the storyboard, kept beside the document so the lookup needs no join.
        document_id: The document that stands for the storyboard in the author's chats.
        reader: The name of the reader that reads the storyboard, such as `google-docs`.
        external_id: The storyboard's id in its source, such as a Google Docs document id.
    """

    __tablename__ = "storyboard_documents"
    __table_args__ = (UniqueConstraint("user_id", "reader", "external_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    document_id: int = Field(foreign_key="documents.id", unique=True)
    reader: str = Field(max_length=100)
    external_id: str = Field(max_length=255)
