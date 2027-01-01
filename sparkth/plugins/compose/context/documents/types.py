"""The sections of the attached documents, as kept in the context."""

from dataclasses import dataclass

from sparkth.lib.rag import RetrievedChunk, SectionRef


@dataclass(frozen=True)
class ContextSection:
    """A section of an attached document and its text.

    Attributes:
        document_id: The document's id.
        chunks: The section's text, in document order. Never empty.
    """

    document_id: int
    chunks: tuple[RetrievedChunk, ...]

    @property
    def section_ref(self) -> SectionRef:
        """Get the section's headings, which every chunk carries.

        Returns:
            The chapter, section and subsection.
        """
        first_chunk = self.chunks[0]
        return SectionRef(chapter=first_chunk.chapter, section=first_chunk.section, subsection=first_chunk.subsection)

    @property
    def source_name(self) -> str:
        """Get the name of the section's document, which every chunk carries.

        Returns:
            The document's name.
        """
        return self.chunks[0].source_name

    @property
    def headings(self) -> str:
        """Get the section's headings joined with " / ".

        Returns:
            The headings, or an empty string when the section has none.
        """
        return " / ".join(filter(None, self.section_ref.model_dump().values()))
