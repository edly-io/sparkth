"""What a turn's model calls read besides the conversation, and how a running turn selects document sections."""

from contextvars import ContextVar
from dataclasses import dataclass, field

from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.plugins.compose.constants import CONTEXT_HEADING, CONVERSATION_CONTEXT_TAG, SECTION_SELECTION_FAILED
from sparkth.plugins.compose.context.documents import DocumentContext
from sparkth.plugins.compose.context.documents.schemas import SectionSelection
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.context.source import ContextSource
from sparkth.plugins.compose.lib.exceptions import NoRunningTurn


@dataclass
class Context:
    """What a turn's model calls read besides the conversation, and the sections its tools selected.

    Attributes:
        files: The uploaded files.
        documents: The sections of the attached documents.
        pending_selections: The sections that tools selected and that are not in the context yet.
    """

    files: FileContext = field(default_factory=FileContext)
    documents: DocumentContext = field(default_factory=DocumentContext)
    pending_selections: list[SectionSelection] = field(default_factory=list)

    def format(self) -> str:
        """Format every kind of context under one heading, inside the context tags.

        Returns:
            The tags around the heading and each kind's text, or an empty string when every kind is empty.
        """
        sources: list[ContextSource] = [self.files, self.documents]
        text = "\n\n".join(filter(None, (source.format() for source in sources)))
        if not text:
            return ""
        return f"<{CONVERSATION_CONTEXT_TAG}>\n{CONTEXT_HEADING}\n{text}\n</{CONVERSATION_CONTEXT_TAG}>"


# The context of the turn the running request is carrying out. None when no turn is running.
_context: ContextVar[Context | None] = ContextVar("compose_context", default=None)


def bind_context(context: Context) -> None:
    """Bind the turn's context for the rest of the running request.

    Args:
        context: The turn's context.
    """
    _context.set(context)


async def select_sections(section_selection: SectionSelection) -> str:
    """Select sections of the attached documents for the context of the running turn.

    The selection is checked and kept as pending. The sections are not in the context yet when this returns.
    A selection that names documents and no sections is a search that found nothing.

    Args:
        section_selection: The sections a request needs, by document.

    Returns:
        The document name and headings of each selected section that was found, or that none was found.

    Raises:
        ToolFailure: The selection names no document, or none of the sections it names can be added to the context.
        NoRunningTurn: No turn is running.
    """
    context = _context.get()
    if context is None:
        raise NoRunningTurn
    # The selection is tried on a copy, because the agent must not see its own selection as context it already had.
    documents = DocumentContext(list(context.documents.sections))
    await documents.add_selected_sections(section_selection)
    names_sections = any(document.sections for document in section_selection.documents)
    if not section_selection.documents or (names_sections and not documents.get_selected_sections(section_selection)):
        raise ToolFailure(SECTION_SELECTION_FAILED)
    context.pending_selections.append(section_selection)
    return documents.get_selected_sections_summary(section_selection)
