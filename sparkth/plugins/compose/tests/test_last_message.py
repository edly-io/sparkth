"""Tests for GET /conversations/{conversation_id}/last-message endpoint."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.llm import get_llm_service
from sparkth.main import app, assemble_app
from sparkth.plugins.compose.config import get_compose_settings
from sparkth.plugins.compose.models import Conversation, Message
from sparkth.plugins.compose.service import ComposeService, get_compose_service


class TestGetLastMessage:
    @pytest.fixture(autouse=True)
    def _override_compose_deps(self, client: httpx.AsyncClient) -> None:  # noqa: PT004
        mock_config = MagicMock()
        mock_config.max_tool_executions = 50
        mock_config.title_max_length = 60

        mock_llm_service = MagicMock()

        app.dependency_overrides[get_compose_settings] = lambda: mock_config
        app.dependency_overrides[get_compose_service] = lambda: ComposeService()
        app.dependency_overrides[get_llm_service] = lambda: mock_llm_service

    async def test_returns_null_when_no_messages(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        response = await client.get(f"/api/v1/compose/conversations/{conv.uuid}/last-message")
        assert response.status_code == 200
        assert response.json() is None

    async def test_returns_last_message(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        conv_id = conv.id
        assert conv_id is not None
        conv_uuid = conv.uuid  # capture before second commit expires the object

        msg1 = Message(conversation_id=conv_id, role="user", content="hello")
        msg2 = Message(conversation_id=conv_id, role="assistant", content="world")
        session.add(msg1)
        session.add(msg2)
        await session.commit()
        await session.refresh(msg2)
        msg2_id = msg2.id

        response = await client.get(f"/api/v1/compose/conversations/{conv_uuid}/last-message")
        assert response.status_code == 200
        body = response.json()
        assert body is not None
        assert body["role"] == "assistant"
        assert body["content"] == "world"
        assert body["id"] == msg2_id

    async def test_returns_the_plan_a_reply_showed(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        shown = {"tasks": ["Write the lesson", "Build the activity"], "current_step": 1, "has_current_step_run": True}
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        assert conv.id is not None
        conv_uuid = conv.uuid
        session.add(
            Message(
                conversation_id=conv.id,
                role="assistant",
                content="Here is the lesson.",
                model_metadata=json.dumps({"plan_snapshot": shown}),
            )
        )
        await session.commit()

        response = await client.get(f"/api/v1/compose/conversations/{conv_uuid}/last-message")

        assert response.json()["plan"] == shown

    async def test_returns_the_files_a_reply_did_not_use_in_full(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        pruned_file_usages = [{"name": "notes.txt", "retained_percent": 60}]
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        assert conv.id is not None
        conv_uuid = conv.uuid
        session.add(
            Message(
                conversation_id=conv.id,
                role="assistant",
                content="Here is the lesson.",
                model_metadata=json.dumps({"pruned_file_usages": pruned_file_usages}),
            )
        )
        await session.commit()

        response = await client.get(f"/api/v1/compose/conversations/{conv_uuid}/last-message")

        assert response.json()["pruned_file_usages"] == pruned_file_usages

    async def test_returns_the_documents_in_a_replys_context(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        """A reply is returned with the documents saved in its context and the headings of their sections."""
        context_documents = [
            {
                "document_id": 10,
                "name": "Biology.pdf",
                "sections": [{"chapter": "Cells", "section": "Nucleus", "subsection": None}],
            }
        ]
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        assert conv.id is not None
        conv_uuid = conv.uuid
        session.add(
            Message(
                conversation_id=conv.id,
                role="assistant",
                content="Here is the summary.",
                model_metadata=json.dumps({"context_documents": context_documents}),
            )
        )
        await session.commit()

        response = await client.get(f"/api/v1/compose/conversations/{conv_uuid}/last-message")

        assert response.json()["context_documents"] == context_documents

    async def test_returns_last_message_by_created_at_order(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        """Last message is the most recently created one."""
        conv = Conversation(user_id=current_user.id, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)
        conv_id = conv.id
        assert conv_id is not None
        conv_uuid = conv.uuid

        now = datetime.now(timezone.utc)
        msg1 = Message(conversation_id=conv_id, role="user", content="earlier", created_at=now - timedelta(seconds=10))
        msg2 = Message(conversation_id=conv_id, role="assistant", content="later", created_at=now)
        session.add(msg1)
        session.add(msg2)
        await session.commit()

        response = await client.get(f"/api/v1/compose/conversations/{conv_uuid}/last-message")
        assert response.status_code == 200
        body = response.json()
        assert body["content"] == "later"

    async def test_returns_404_for_unknown_uuid(self, client: httpx.AsyncClient, current_user: MagicMock) -> None:
        response = await client.get(f"/api/v1/compose/conversations/{uuid4()}/last-message")
        assert response.status_code == 404

    async def test_returns_403_for_wrong_user(
        self, client: httpx.AsyncClient, current_user: MagicMock, session: AsyncSession
    ) -> None:
        conv = Conversation(user_id=99999, provider="openai", model="gpt-4o")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        response = await client.get(f"/api/v1/compose/conversations/{conv.uuid}/last-message")
        assert response.status_code == 403

    async def test_returns_422_for_non_uuid(self, client: httpx.AsyncClient, current_user: MagicMock) -> None:
        response = await client.get("/api/v1/compose/conversations/not-a-uuid/last-message")
        assert response.status_code == 422


def test_message_response_schema_types_role_and_metadata() -> None:
    """The generated frontend types read these fields' shapes from the published schema."""
    schema = assemble_app().openapi()["components"]["schemas"]
    props = schema["MessageResponse"]["properties"]

    assert props["role"]["enum"] == ["system", "user", "assistant", "tool"]
    assert props["message_type"]["enum"] == ["text", "attachment"]
    assert props["rag_sections"]["anyOf"][0]["items"]["$ref"] == "#/components/schemas/RagSection"
    assert props["tool_calls"]["anyOf"][0]["items"]["$ref"] == "#/components/schemas/PersistedToolCall"
    assert props["pruned_file_usages"]["anyOf"][0]["items"]["$ref"] == "#/components/schemas/FileUsage"
    assert props["context_documents"]["anyOf"][0]["items"]["$ref"] == "#/components/schemas/ContextDocument"
