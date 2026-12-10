"""The RAG agent: selects the sections of the author's attached documents that a request needs."""

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.rag import (
    SectionSelection,
    get_document_metadata,
    get_document_structure,
    search_section_by_keyword,
)
from sparkth.plugins.compose.lib.hooks import Agent, AgentStructuredReply

RAG = Agent(
    "rag",
    title="Attached documents",
    description=(
        "Finds the parts of the author's attached documents that a request needs, for the next step to use. "
        "Give it a step before any step that draws on what the attached documents say, such as a question "
        "about them, a summary, or a course, lesson or assessment built from them. The attached documents "
        "are the ones the conversation lists by id and name. A file whose text is already in the conversation "
        "is not one of them, and needs no step from this agent. Never use it when the conversation lists no "
        "documents, or for chit-chat, confirmations, phrasing tweaks or anything unrelated to the documents."
    ),
    prompt=read_asset(__file__, "rag_prompt.txt"),
    status=gettext_noop("Searching your documents…"),
    tools=(Tool(get_document_metadata), Tool(get_document_structure), Tool(search_section_by_keyword)),
    structured_reply=AgentStructuredReply(SectionSelection),
)
