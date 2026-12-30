"""What the user reads when a provider fails the call, and what the turn routes store.

The wording tests hand ``streaming_error_message`` the exceptions the providers' SDKs raise. The
route tests drive a real request with the chat model raising one, then read back what the
conversation stored.
"""

from collections.abc import Callable
from typing import Any, cast
from unittest.mock import MagicMock, patch

import aiohttp
import anthropic
import openai
import pytest
from google.api_core import exceptions as google_exceptions
from httpx import AsyncClient, Request, Response
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.i18n import locale_context
from sparkth.lib.models import User
from sparkth.plugins.compose.routes.utils.stream_processor import streaming_error_message
from sparkth.plugins.compose.tests.helpers import (
    GOOGLE_FAILURES,
    GOOGLE_INVALID_KEY,
    GOOGLE_KEY_INVALID,
    GOOGLE_OVERLOADED,
    GOOGLE_OVERLOADED_ERROR,
    GOOGLE_UNREACHABLE,
    MODEL_UNAVAILABLE,
    build_conversation_turn_url,
    failing_model,
    google_client_error,
    seed_conversation,
    seed_llm_config,
    stored_messages,
    wrapped_google_error,
)

GENERIC_FAILURE = "An error occurred while generating a response. Please try again."


class TestGoogleErrorWording:
    """A Google failure tells the user what went wrong, wrapped or raw."""

    @pytest.mark.parametrize(
        ("failure", "detail"),
        [
            pytest.param(wrapped_google_error(GOOGLE_KEY_INVALID), GOOGLE_INVALID_KEY, id="bad-key-wrapped"),
            # A streamed call raises Google's error unwrapped.
            pytest.param(GOOGLE_KEY_INVALID, GOOGLE_INVALID_KEY, id="bad-key-raw"),
            pytest.param(google_client_error(401, "UNAUTHENTICATED"), GOOGLE_INVALID_KEY, id="unauthenticated"),
            pytest.param(
                wrapped_google_error(google_client_error(403, "PERMISSION_DENIED")),
                "Your Google API key does not have permission to use this model.",
                id="permission",
            ),
            pytest.param(
                wrapped_google_error(google_client_error(429, "RESOURCE_EXHAUSTED")),
                "Google API rate limit reached. Please wait a moment and try again.",
                id="rate-limit",
            ),
            pytest.param(
                wrapped_google_error(google_client_error(400, "INVALID_ARGUMENT")),
                "The request was rejected by Google. Please try a different message.",
                id="rejected",
            ),
            pytest.param(
                wrapped_google_error(google_client_error(404, "NOT_FOUND")),
                MODEL_UNAVAILABLE,
                id="model-unavailable-wrapped",
            ),
            pytest.param(google_client_error(404, "NOT_FOUND"), MODEL_UNAVAILABLE, id="model-unavailable-raw"),
            pytest.param(GOOGLE_OVERLOADED_ERROR, GOOGLE_OVERLOADED, id="server-error"),
            pytest.param(aiohttp.ClientConnectionError("Connection refused"), GOOGLE_UNREACHABLE, id="unreachable"),
            # Raised for a local failure too, with no Google error underneath.
            pytest.param(ChatGoogleGenerativeAIError("Unknown error"), GENERIC_FAILURE, id="no-google-cause"),
        ],
    )
    def test_the_user_reads(self, failure: Exception, detail: str) -> None:
        with locale_context("en"):
            assert streaming_error_message(failure) == detail


class TestModelUnavailableWording:
    """A 404 from a provider's SDK tells the user to choose another model."""

    @pytest.mark.parametrize(
        "failure",
        [
            pytest.param(
                anthropic.NotFoundError(
                    "model: retired-model",
                    response=Response(404, request=Request("POST", "https://api.anthropic.com/")),
                    body=None,
                ),
                id="anthropic",
            ),
            pytest.param(
                openai.NotFoundError(
                    "The model does not exist",
                    response=Response(404, request=Request("POST", "https://api.openai.com/")),
                    body=None,
                ),
                id="openai",
            ),
            pytest.param(
                cast(Callable[[str], Exception], google_exceptions.NotFound)("models/retired-model is not found"),
                id="google-api-core",
            ),
        ],
    )
    def test_the_user_reads(self, failure: Exception) -> None:
        with locale_context("en"):
            assert streaming_error_message(failure) == MODEL_UNAVAILABLE


def _chat_provider(failure: Exception) -> MagicMock:
    provider = MagicMock()
    provider.model = "gpt-4o"
    provider.system_prompt = ""
    provider.create_llm.return_value = failing_model(failure)
    return provider


class TestAGoogleChatModelFailure:
    """A Google SDK error from the chat model fails the turn like any other provider error."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("failure", "detail"), GOOGLE_FAILURES)
    async def test_the_turn_fails_with_a_502_and_the_error_is_stored(
        self, client: AsyncClient, current_user: User, session: AsyncSession, failure: Exception, detail: str
    ) -> None:
        user_id = current_user.id or 1
        config_id = await seed_llm_config(session, user_id)
        conversation_uuid = await seed_conversation(session, user_id)
        body: dict[str, Any] = {
            "llm_config_id": config_id,
            "messages": [{"role": "user", "content": "Create a course on data privacy"}],
            "stream": False,
        }

        with (
            locale_context("en"),
            patch("sparkth.plugins.compose.routes.utils.turn.get_provider", return_value=_chat_provider(failure)),
        ):
            response = await client.post(build_conversation_turn_url(conversation_uuid), json=body)

        assert response.status_code == 502
        assert response.json() == {"detail": detail}
        stored = await stored_messages(session, conversation_uuid)
        assert [(m.role, m.is_error) for m in stored] == [("user", False), ("assistant", True)]
        assert stored[-1].content == detail
