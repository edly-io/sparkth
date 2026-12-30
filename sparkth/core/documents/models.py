"""SQLModel for registered documents (plugin-agnostic source identity)."""

from typing import Optional

from sqlalchemy import Column, Enum
from sqlmodel import Field

from sparkth.core.documents.enums import DocumentStatus
from sparkth.core.models.base import SoftDeleteModel, TimestampedModel


def _document_status_values(enum_cls: type[DocumentStatus]) -> list[str]:
    """Enum labels for the documentstatus DB type: the lowercase member values,
    matching the strings stored in documents.status rows."""
    return [status.value for status in enum_cls]


class Document(TimestampedModel, SoftDeleteModel, table=True):
    """A document a plugin registered, for retrieval or for a plugin's own reading.

    - Retrieval ingests only the documents queued for it.

    Attributes:
        id: The document's database id.
        user_id: The id of the user who owns the document.
        name: The document's name, as the author knows it.
        mime_type: The document's media type, such as `application/pdf`, or None.
        source: The id of the source the document came from, such as `storyboard`, or None.
        status: Where the document stands in ingestion.
        error: Why ingestion failed, or None.
    """

    __tablename__ = "documents"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)

    name: str = Field(max_length=500)
    mime_type: Optional[str] = Field(default=None, max_length=255)
    # The id of the source the document came from, such as a plugin's attachment source, so a client
    # can show where it came from.
    source: Optional[str] = Field(default=None, max_length=100)

    # Native documentstatus enum; labels are the member *values* so they match
    # both the stored rows and the API serialization of DocumentStatus.
    status: DocumentStatus = Field(
        default=DocumentStatus.QUEUED,
        sa_column=Column(
            Enum(DocumentStatus, name="documentstatus", values_callable=_document_status_values),
            nullable=False,
        ),
    )
    error: Optional[str] = Field(default=None)
