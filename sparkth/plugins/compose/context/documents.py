"""The sections of the attached documents as context."""

from dataclasses import dataclass, field, replace

from sparkth.lib.llm import count_tokens
from sparkth.lib.rag import DocumentSections, RetrievedChunk, SectionRef, SectionSelection, get_section_chunks
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.constants import NO_SECTION_FOUND, SECTIONS_FOUND_HEADING
from sparkth.plugins.compose.context.source import ContextSource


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


class ContextDocument(DocumentSections):
    """An attached document in the context, as saved with a reply.

    Attributes:
        document_id: The document the sections belong to.
        name: What the document was called when the reply was saved.
        sections: The headings of each of its sections in the context.
    """

    name: str


@dataclass
class DocumentContext(ContextSource):
    """The sections of the attached documents in the conversation's context.

    Attributes:
        sections: The sections, oldest first.
    """

    sections: list[ContextSection] = field(default_factory=list)

    async def add_selected_sections(self, section_selection: SectionSelection) -> None:
        """Add the selected sections that are not in the context yet, then prune.

        Only the sections not in the context are fetched. A section with no text is not added.

        Args:
            section_selection: The sections a request needs.
        """
        for document in section_selection.documents:
            existing_section_refs = [
                section.section_ref for section in self.sections if section.document_id == document.document_id
            ]
            section_chunks = await get_section_chunks(
                document.document_id, [section.model_dump() for section in document.sections], existing_section_refs
            )
            chunks_by_section: dict[tuple[str | None, str | None, str | None], list[RetrievedChunk]] = {}
            for chunk in section_chunks:
                chunks_by_section.setdefault((chunk.chapter, chunk.section, chunk.subsection), []).append(chunk)
            self.sections.extend(
                ContextSection(document.document_id, tuple(chunks)) for chunks in chunks_by_section.values()
            )
        self.prune()

    def get_context_documents(self) -> list[ContextDocument]:
        """Get each document in the context with its name and the headings of its sections, to save with a reply.

        Returns:
            The documents, in the order their first section was added.
        """
        context_documents: dict[int, ContextDocument] = {}
        for section in self.sections:
            context_document = context_documents.setdefault(
                section.document_id,
                ContextDocument(document_id=section.document_id, name=section.source_name, sections=[]),
            )
            context_document.sections.append(section.section_ref)
        return list(context_documents.values())

    def get_selected_sections(self, section_selection: SectionSelection) -> list[ContextSection]:
        """Get the selected sections that are in the context.

        Args:
            section_selection: The sections a request needs.

        Returns:
            The sections, oldest first. Empty when none of the selected sections is in the context.
        """
        selected = [
            (document.document_id, section) for document in section_selection.documents for section in document.sections
        ]
        return [
            context_section
            for context_section in self.sections
            if (context_section.document_id, context_section.section_ref) in selected
        ]

    def get_selected_sections_summary(self, section_selection: SectionSelection) -> str:
        """Get a summary of the selected sections in the context.

        Args:
            section_selection: The sections a request needs.

        Returns:
            The document name and headings of each selected section in the context, or that none was found,
            followed by why a document could not be read, if given.
        """
        lines = [
            f"- {context_section.source_name}: {context_section.headings}"
            for context_section in self.get_selected_sections(section_selection)
        ]
        blocks = ["\n".join([SECTIONS_FOUND_HEADING, *lines]) if lines else NO_SECTION_FOUND]
        if section_selection.unavailable:
            blocks.append(section_selection.unavailable)
        return "\n\n".join(blocks)

    def format(self) -> str:
        """Format each section as its text under its document's name and its headings.

        Returns:
            The sections' text, or an empty string with no sections.
        """
        blocks: list[str] = []
        for section in self.sections:
            headings = f", section: {section.headings}" if section.headings else ""
            label = f"[Document: {section.source_name}{headings}]"
            blocks.append("\n\n".join([label, *(chunk.content.strip() for chunk in section.chunks)]))
        return "\n\n".join(blocks)

    def prune(self) -> None:
        """Prune the sections down to the cap.

        The oldest sections are dropped first. If only one section is left and it is still over the cap,
        chunks are removed from its end until it fits. A section left with no chunks is removed.
        """
        cap = get_compose_settings().context_token_cap
        section_tokens = [sum(count_tokens(chunk.content) for chunk in section.chunks) for section in self.sections]
        while len(self.sections) > 1 and sum(section_tokens) > cap:
            self.sections.pop(0)
            section_tokens.pop(0)
        if not self.sections or section_tokens[0] <= cap:
            return
        chunks = list(self.sections[0].chunks)
        chunk_tokens = [count_tokens(chunk.content) for chunk in chunks]
        while chunks and sum(chunk_tokens) > cap:
            chunks.pop()
            chunk_tokens.pop()
        self.sections = [replace(self.sections[0], chunks=tuple(chunks))] if chunks else []
