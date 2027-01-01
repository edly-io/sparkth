"""The attached documents in the context, as saved with a reply."""

from sparkth.lib.rag import DocumentSections


class ContextDocument(DocumentSections):
    """An attached document in the context, as saved with a reply.

    Attributes:
        document_id: The document the sections belong to.
        name: What the document was called when the reply was saved.
        sections: The headings of each of its sections in the context.
    """

    name: str
