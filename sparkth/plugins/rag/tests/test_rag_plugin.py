from sparkth.lib.compose.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.lib.frontend import get_plugin_display_info, get_plugin_sidebar_entry, plugin_has_frontend
from sparkth.lib.rag import DocumentSections, SectionRef, SectionSelection
from sparkth.plugins.rag.agent import RAG, build_document_context
from sparkth.plugins.rag.constants import NOTHING_MATCHED
from sparkth.plugins.rag.plugin import RagPlugin

STILL_PROCESSING = "Notes.pdf is still processing."


def _selection(unavailable: str | None = None) -> SectionSelection:
    """The Nucleus section of document 10."""
    section = SectionRef(chapter="Cells", section="Nucleus")
    return SectionSelection(documents=[DocumentSections(document_id=10, sections=[section])], unavailable=unavailable)


def test_the_plugin_is_named_rag() -> None:
    assert RagPlugin().name == "rag"


def test_the_author_never_sees_the_plugin() -> None:
    plugin = RagPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    assert get_plugin_display_info("rag") is None
    assert get_plugin_sidebar_entry("rag") is None
    assert not plugin_has_frontend("rag")


def test_the_plugin_contributes_the_rag_agent_once() -> None:
    plugin = RagPlugin()

    assert [item for owner, item in COMPOSE_AGENTS.iter_items() if owner is plugin] == [RAG]
    assert enabled_agents(set(), None).count(RAG) == 1


def test_the_agent_reads_documents_with_its_own_tools() -> None:
    assert [tool.name for tool in RAG.tools] == [
        "get_document_metadata",
        "get_document_structure",
        "search_section_by_keyword",
    ]


async def test_the_context_lists_the_selected_sections_headings_without_their_text() -> None:
    context = await build_document_context(_selection())

    assert context == "- Document 10: Cells / Nucleus"


async def test_why_a_document_couldnt_be_read_follows_the_sections() -> None:
    context = await build_document_context(_selection(unavailable=STILL_PROCESSING))

    assert context == f"- Document 10: Cells / Nucleus\n\n{STILL_PROCESSING}"


async def test_the_context_of_an_empty_selection_is_nothing_matched() -> None:
    assert (
        await build_document_context(SectionSelection(unavailable=STILL_PROCESSING))
        == f"{NOTHING_MATCHED}\n\n{STILL_PROCESSING}"
    )
