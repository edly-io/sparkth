from sparkth.lib.frontend import get_plugin_display_info, get_plugin_sidebar_entry, plugin_has_frontend
from sparkth.lib.plugins import PluginAccess
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS, enabled_agents
from sparkth.plugins.rag.agent import RAG
from sparkth.plugins.rag.plugin import RagPlugin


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
    assert enabled_agents(PluginAccess(frozenset(), None)).count(RAG) == 1


def test_the_agent_reads_documents_with_its_own_tools() -> None:
    assert [tool.name for tool in RAG.tools] == [
        "get_document_metadata",
        "get_document_structure",
        "search_section_by_keyword",
    ]


def test_the_agent_is_told_to_skip_sections_already_in_the_context() -> None:
    """The agent picks only the sections the context does not have yet."""
    assert "never pick one of them again" in RAG.prompt


def test_the_planner_is_told_not_to_search_for_sections_already_in_the_context() -> None:
    """The planner gives the agent no step when the context has the sections the next step needs."""
    assert "already has the sections that step needs" in RAG.description


def test_the_planner_is_told_to_leave_storyboards_to_another_agent() -> None:
    assert "documents listed with source storyboard" in RAG.description
