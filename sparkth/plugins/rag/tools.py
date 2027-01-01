"""The rag agent's tools, which read the attached documents and select their sections."""

from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.rag import get_document_metadata, get_document_structure, search_section_by_keyword
from sparkth.plugins.compose.lib.context import SectionSelection, select_sections


async def select_document_sections(section_selection: SectionSelection) -> str:
    """Select the sections of the attached documents that the request needs, so the next step can read their text.

    Select every section in one call. When no section fits the request, give each document that was searched with
    an empty list of sections, so the search is reported as one that found nothing.

    Args:
        section_selection: The documents that were searched, each with the sections selected from it.

    Returns:
        The document name and headings of each selected section that was found, or that none was found.

    Raises:
        ToolFailure: No document is given, or none of the sections given could be added.
    """
    return await select_sections(section_selection)


# The agent's tools, in the order they are offered.
RAG_TOOLS = [
    Tool(get_document_metadata),
    Tool(get_document_structure),
    Tool(search_section_by_keyword),
    Tool(select_document_sections),
]
