"""The sections selected from the attached documents, and the documents in the context as saved with a reply."""

from pydantic import BaseModel, Field

from sparkth.lib.rag import SectionRef


class DocumentSections(BaseModel):
    """The sections selected from one document."""

    document_id: int = Field(description="The document's id.")
    sections: list[SectionRef] = Field(description="The sections the request needs.")


class SectionSelection(BaseModel):
    """The sections of the attached documents that a request needs."""

    documents: list[DocumentSections] = Field(default_factory=list, description="The documents the request draws on.")


class ContextDocument(DocumentSections):
    """An attached document in the context, as saved with a reply.

    Attributes:
        document_id: The document the sections belong to.
        name: What the document was called when the reply was saved.
        sections: The headings of each of its sections in the context.
    """

    name: str
