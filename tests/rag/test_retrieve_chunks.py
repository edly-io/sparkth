"""Tests for agentic_retrieve_context — multi-document readiness validation + concurrent retrieval."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from sparkth.lib.rag import agentic_retrieve_context as retrieve_chunks
from sparkth.rag.enums import RagStatus
from sparkth.rag.exceptions import DocumentNotFoundError, RAGNotReadyError, RAGRetrievalError
from sparkth.rag.models import DocumentChunk
from sparkth.rag.types import RAGContext, RetrievedChunk


def _ctx(source: str, *contents: str) -> RAGContext:
    chunks = [
        DocumentChunk(
            source_name=source,
            content=c,
            chapter="Ch",
            section=None,
            subsection=None,
        )
        for c in contents
    ]
    return RAGContext(document_id=0, source_name=source, chunks=chunks, formatted_text="")


class TestRetrieveChunks:
    @pytest.mark.asyncio
    async def test_empty_document_ids_returns_empty(self) -> None:
        result = await retrieve_chunks("q", [], MagicMock(), False)
        assert result == []

    @pytest.mark.asyncio
    async def test_maps_chunks_to_retrieved_chunks(self) -> None:
        with (
            patch("sparkth.rag.retrieval.validate_documents_ready", new=AsyncMock()),
            patch(
                "sparkth.rag.retrieval.get_context_via_agent_with_isolated_session",
                new=AsyncMock(side_effect=[_ctx("a.pdf", "alpha"), _ctx("b.pdf", "beta")]),
            ),
        ):
            result = await retrieve_chunks("q", [10, 11], MagicMock(), False)
        assert result == [
            RetrievedChunk(source_name="a.pdf", chapter="Ch", section=None, subsection=None, content="alpha"),
            RetrievedChunk(source_name="b.pdf", chapter="Ch", section=None, subsection=None, content="beta"),
        ]

    @pytest.mark.asyncio
    async def test_not_found_raises_before_search(self) -> None:
        get_ctx = AsyncMock()
        with (
            patch(
                "sparkth.rag.retrieval.validate_documents_ready",
                new=AsyncMock(side_effect=DocumentNotFoundError("nope")),
            ),
            patch("sparkth.rag.retrieval.get_context_via_agent_with_isolated_session", new=get_ctx),
        ):
            with pytest.raises(DocumentNotFoundError):
                await retrieve_chunks("q", [10], MagicMock(), False)
        get_ctx.assert_not_awaited()  # nothing searched

    @pytest.mark.asyncio
    async def test_not_ready_raises_before_search(self) -> None:
        get_ctx = AsyncMock()
        with (
            patch(
                "sparkth.rag.retrieval.validate_documents_ready",
                new=AsyncMock(side_effect=RAGNotReadyError(10, str(RagStatus.PROCESSING))),
            ),
            patch("sparkth.rag.retrieval.get_context_via_agent_with_isolated_session", new=get_ctx),
        ):
            with pytest.raises(RAGNotReadyError):
                await retrieve_chunks("q", [10], MagicMock(), False)
        get_ctx.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_retrieval_error_propagates(self) -> None:
        with (
            patch("sparkth.rag.retrieval.validate_documents_ready", new=AsyncMock()),
            patch(
                "sparkth.rag.retrieval.get_context_via_agent_with_isolated_session",
                new=AsyncMock(side_effect=RAGRetrievalError("agent boom")),
            ),
        ):
            with pytest.raises(RAGRetrievalError):
                await retrieve_chunks("q", [10], MagicMock(), False)
