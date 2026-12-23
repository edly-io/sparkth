"""
Unit tests for the provider/model feature:
  - PROVIDER_MODELS registry and catalog helpers (providers.py)
  - ComposeUserConfig.provider validation and model field (config.py)
  - streaming_error_message error mapping (routes.py)
  - GET /api/v1/llm/providers endpoint (routes.py)
"""

from unittest.mock import MagicMock

import anthropic
import httpx
import openai
import pytest
from google.api_core import exceptions as google_exceptions
from langchain_core.messages import HumanMessage

from sparkth.llm.providers import (
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    PROVIDER_MODELS,
    PROVIDER_REGISTRY,
    AnthropicProvider,
    GoogleProvider,
    OpenAIProvider,
    get_models_for_provider,
    get_provider,
    get_provider_catalog,
    get_supported_providers,
    small_model_for,
)
from sparkth.plugins.compose.routes.utils.stream_processor import streaming_error_message


def _anthropic_response(status_code: int) -> httpx.Response:
    """Minimal httpx.Response for constructing Anthropic error instances."""
    return httpx.Response(
        status_code,
        request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"),
    )


def _openai_response(status_code: int) -> httpx.Response:
    """Minimal httpx.Response for constructing OpenAI error instances."""
    return httpx.Response(
        status_code,
        request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"),
    )


# ===========================================================================
# Provider model registry
# ===========================================================================


class TestProviderModels:
    def test_all_registered_providers_have_model_list(self) -> None:
        for provider in PROVIDER_REGISTRY:
            assert provider in PROVIDER_MODELS, f"No models defined for provider '{provider}'"

    def test_each_provider_has_at_least_one_model(self) -> None:
        for provider, models in PROVIDER_MODELS.items():
            assert len(models) > 0, f"Provider '{provider}' has an empty model list"

    def test_all_model_ids_are_non_empty_strings(self) -> None:
        for provider, models in PROVIDER_MODELS.items():
            for model in models:
                assert isinstance(model, str) and model.strip(), (
                    f"Provider '{provider}' has a blank/non-string model id: {model!r}"
                )

    def test_get_models_for_known_providers(self) -> None:
        for provider in ("openai", "anthropic", "google"):
            models = get_models_for_provider(provider)
            assert isinstance(models, list)
            assert len(models) > 0

    def test_get_models_case_insensitive(self) -> None:
        assert get_models_for_provider("Anthropic") == get_models_for_provider("anthropic")
        assert get_models_for_provider("OPENAI") == get_models_for_provider("openai")

    def test_get_models_unknown_provider_returns_empty_list(self) -> None:
        assert get_models_for_provider("nonexistent") == []
        assert get_models_for_provider("") == []

    def test_get_provider_catalog_length_matches_registry(self) -> None:
        catalog = get_provider_catalog()
        assert len(catalog) == len(PROVIDER_REGISTRY)

    def test_get_provider_catalog_entry_shape(self) -> None:
        for entry in get_provider_catalog():
            assert "id" in entry
            assert "label" in entry
            assert "models" in entry
            assert isinstance(entry["id"], str) and entry["id"]
            assert isinstance(entry["label"], str) and entry["label"]
            assert isinstance(entry["models"], list) and len(entry["models"]) > 0

    def test_get_provider_catalog_ids_match_supported_providers(self) -> None:
        supported = set(get_supported_providers())
        catalog_ids = {entry["id"] for entry in get_provider_catalog()}
        assert catalog_ids == supported

    def test_get_provider_catalog_label_is_capitalised_id(self) -> None:
        for entry in get_provider_catalog():
            assert entry["label"] == entry["id"].capitalize()

    def test_every_provider_declares_its_provider_name(self) -> None:
        assert OpenAIProvider.provider_name == "openai"
        assert AnthropicProvider.provider_name == "anthropic"
        assert GoogleProvider.provider_name == "google"


# ===========================================================================
# ComposeUserConfig validation
# ===========================================================================


class TestComposeUserConfig:
    """
    ComposeUserConfig lives in sparkth.plugins.compose.config.
    It now uses llm_config_id (FK to LLMConfig) and an optional
    llm_model_override instead of inline provider/model/key fields.
    """

    def test_valid_config_with_llm_config_id(self) -> None:
        from sparkth.plugins.compose.config import ComposeUserConfig

        cfg = ComposeUserConfig(llm_config_id=1)
        assert cfg.llm_config_id == 1
        assert cfg.llm_model_override is None

    def test_llm_model_override_defaults_to_none(self) -> None:
        from sparkth.plugins.compose.config import ComposeUserConfig

        cfg = ComposeUserConfig(llm_config_id=42)
        assert cfg.llm_model_override is None

    def test_llm_model_override_can_be_set(self) -> None:
        from sparkth.plugins.compose.config import ComposeUserConfig

        cfg = ComposeUserConfig(llm_config_id=1, llm_model_override="claude-opus-5-5")
        assert cfg.llm_model_override == "claude-opus-5-5"

    def test_missing_llm_config_id_raises_validation_error(self) -> None:
        from pydantic import ValidationError

        from sparkth.plugins.compose.config import ComposeUserConfig

        with pytest.raises(ValidationError):
            ComposeUserConfig()  # type: ignore[call-arg]


# ===========================================================================
# streaming_error_message
# ===========================================================================


class TestStreamingErrorMessage:
    def test_anthropic_auth_error(self) -> None:
        exc = anthropic.AuthenticationError("invalid x-api-key", response=_anthropic_response(401), body=None)
        msg = streaming_error_message(exc)
        assert "Invalid API key" in msg
        assert "Anthropic" in msg

    def test_anthropic_permission_error(self) -> None:
        exc = anthropic.PermissionDeniedError("forbidden", response=_anthropic_response(403), body=None)
        msg = streaming_error_message(exc)
        assert "permission" in msg.lower()

    def test_anthropic_rate_limit_error(self) -> None:
        exc = anthropic.RateLimitError("rate limit exceeded", response=_anthropic_response(429), body=None)
        msg = streaming_error_message(exc)
        assert "rate limit" in msg.lower()
        assert "Anthropic" in msg

    def test_anthropic_bad_request_error(self) -> None:
        exc = anthropic.BadRequestError("invalid request", response=_anthropic_response(400), body=None)
        msg = streaming_error_message(exc)
        assert "rejected" in msg.lower()

    def test_anthropic_generic_api_status_error(self) -> None:
        exc = anthropic.APIStatusError("server error", response=_anthropic_response(500), body=None)
        msg = streaming_error_message(exc)
        assert "500" in msg
        assert "Anthropic" in msg

    def test_anthropic_connection_error(self) -> None:
        exc = anthropic.APIConnectionError(
            message="connection failed",
            request=httpx.Request("POST", "https://api.anthropic.com/"),
        )
        msg = streaming_error_message(exc)
        assert "network" in msg.lower() or "reach" in msg.lower()

    def test_openai_auth_error(self) -> None:
        exc = openai.AuthenticationError("invalid api key", response=_openai_response(401), body={})
        msg = streaming_error_message(exc)
        assert "Invalid API key" in msg
        assert "OpenAI" in msg

    def test_openai_permission_error(self) -> None:
        exc = openai.PermissionDeniedError("forbidden", response=_openai_response(403), body={})
        msg = streaming_error_message(exc)
        assert "permission" in msg.lower()

    def test_openai_rate_limit_error(self) -> None:
        exc = openai.RateLimitError("rate limit exceeded", response=_openai_response(429), body={})
        msg = streaming_error_message(exc)
        assert "rate limit" in msg.lower()
        assert "OpenAI" in msg

    def test_openai_bad_request_error(self) -> None:
        exc = openai.BadRequestError("invalid request", response=_openai_response(400), body={})
        msg = streaming_error_message(exc)
        assert "rejected" in msg.lower()

    def test_openai_generic_api_status_error(self) -> None:
        exc = openai.APIStatusError("server error", response=_openai_response(500), body={})
        msg = streaming_error_message(exc)
        assert "500" in msg
        assert "OpenAI" in msg

    def test_openai_connection_error(self) -> None:
        exc = openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/"))
        msg = streaming_error_message(exc)
        assert "network" in msg.lower() or "reach" in msg.lower()

    def test_google_unauthenticated_error(self) -> None:
        exc = google_exceptions.Unauthenticated("invalid api key")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "Invalid API key" in msg
        assert "Google" in msg

    def test_google_permission_denied_error(self) -> None:
        exc = google_exceptions.PermissionDenied("forbidden")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "permission" in msg.lower()
        assert "Google" in msg

    def test_google_resource_exhausted_error(self) -> None:
        exc = google_exceptions.ResourceExhausted("quota exceeded")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "rate limit" in msg.lower()
        assert "Google" in msg

    def test_google_invalid_argument_error(self) -> None:
        exc = google_exceptions.InvalidArgument("bad request")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "rejected" in msg.lower()
        assert "Google" in msg

    def test_google_service_unavailable_error(self) -> None:
        exc = google_exceptions.ServiceUnavailable("unavailable")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "network" in msg.lower() or "reach" in msg.lower()
        assert "Google" in msg

    def test_google_generic_api_call_error(self) -> None:
        exc = google_exceptions.GoogleAPICallError("server error")  # type: ignore[no-untyped-call]
        msg = streaming_error_message(exc)
        assert "Google" in msg
        assert str(exc.grpc_status_code or "unknown") in msg

    def test_runtime_error_returns_generic_message(self) -> None:
        msg = streaming_error_message(RuntimeError("boom"))
        assert "error occurred" in msg.lower()

    def test_value_error_returns_generic_message(self) -> None:
        msg = streaming_error_message(ValueError("bad value"))
        assert "error occurred" in msg.lower()

    def test_httpx_remote_protocol_error(self) -> None:
        exc = httpx.RemoteProtocolError("peer closed connection without sending complete message body")
        msg = streaming_error_message(exc)
        assert "connection was interrupted" in msg.lower()
        assert "try again" in msg.lower()

    def test_all_messages_are_non_empty_strings(self) -> None:
        errors: list[Exception] = [
            anthropic.AuthenticationError("x", response=_anthropic_response(401), body=None),
            anthropic.RateLimitError("x", response=_anthropic_response(429), body=None),
            openai.AuthenticationError("x", response=_openai_response(401), body={}),
            openai.RateLimitError("x", response=_openai_response(429), body={}),
            google_exceptions.Unauthenticated("x"),  # type: ignore[no-untyped-call]
            google_exceptions.ResourceExhausted("x"),  # type: ignore[no-untyped-call]
            google_exceptions.GoogleAPICallError("x"),  # type: ignore[no-untyped-call]
            RuntimeError("x"),
        ]
        for exc in errors:
            msg = streaming_error_message(exc)
            assert isinstance(msg, str) and msg.strip(), f"Empty message for {type(exc).__name__}"


# ===========================================================================
# GET /api/v1/llm/providers endpoint
# ===========================================================================


class TestListProvidersEndpoint:
    async def test_returns_200_for_authenticated_user(
        self, client: "httpx.AsyncClient", current_user: MagicMock
    ) -> None:
        response = await client.get("/api/v1/llm/providers")
        assert response.status_code == 200

    async def test_response_contains_providers_list(self, client: "httpx.AsyncClient", current_user: MagicMock) -> None:
        response = await client.get("/api/v1/llm/providers")
        body = response.json()
        assert "providers" in body
        assert isinstance(body["providers"], list)

    async def test_provider_count_matches_registry(self, client: "httpx.AsyncClient", current_user: MagicMock) -> None:
        response = await client.get("/api/v1/llm/providers")
        providers = response.json()["providers"]
        assert len(providers) == len(PROVIDER_REGISTRY)

    async def test_each_provider_entry_has_required_keys(
        self, client: "httpx.AsyncClient", current_user: MagicMock
    ) -> None:
        response = await client.get("/api/v1/llm/providers")
        for entry in response.json()["providers"]:
            assert "id" in entry
            assert "label" in entry
            assert "models" in entry

    async def test_each_provider_has_non_empty_models_list(
        self, client: "httpx.AsyncClient", current_user: MagicMock
    ) -> None:
        response = await client.get("/api/v1/llm/providers")
        for entry in response.json()["providers"]:
            assert isinstance(entry["models"], list)
            assert len(entry["models"]) > 0

    async def test_all_known_provider_ids_present(self, client: "httpx.AsyncClient", current_user: MagicMock) -> None:
        response = await client.get("/api/v1/llm/providers")
        ids = {entry["id"] for entry in response.json()["providers"]}
        assert ids == set(get_supported_providers())

    async def test_unauthenticated_request_is_rejected(self, client: "httpx.AsyncClient") -> None:
        response = await client.get("/api/v1/llm/providers")
        assert response.status_code in (401, 403)


# ===========================================================================
# max_retries forwarding
# ===========================================================================


class TestMaxRetriesForwarding:
    def test_max_retries_forwarded_to_openai_llm(self) -> None:
        provider = get_provider("openai", api_key="test-key", model="gpt-4o", max_retries=5)
        llm = provider._create_llm()
        assert llm.max_retries == 5

    def test_max_retries_forwarded_to_anthropic_llm(self) -> None:
        provider = get_provider("anthropic", api_key="test-key", model="claude-sonnet-5-5", max_retries=3)
        llm = provider._create_llm()
        assert llm.max_retries == 3

    def test_max_retries_forwarded_to_google_llm(self) -> None:
        provider = get_provider("google", api_key="test-key", model="gemini-2.0-flash", max_retries=4)
        llm = provider._create_llm()
        assert llm.max_retries == 4

    def test_max_retries_defaults_to_two(self) -> None:
        provider = get_provider("openai", api_key="test-key", model="gpt-4o")
        assert provider.max_retries == 2
        llm = provider._create_llm()
        assert llm.max_retries == 2


def test_every_provider_has_a_small_model_it_offers() -> None:
    """The planner and classifiers run on it, so it must be a model the provider lists."""
    for provider in PROVIDER_REGISTRY:
        assert small_model_for(provider) in PROVIDER_MODELS[provider]


def test_default_model_is_one_the_default_provider_offers() -> None:
    assert DEFAULT_MODEL in PROVIDER_MODELS[DEFAULT_PROVIDER]


@pytest.mark.parametrize("model", ["claude-sonnet-4-5", "claude-sonnet-4-20250514", "claude-opus-4-5"])
def test_anthropic_catalog_offers_no_retired_or_deprecated_model(model: str) -> None:
    """Anthropic retired or deprecated these; a key created on one fails on its first request."""
    assert model not in get_models_for_provider("anthropic")


@pytest.mark.parametrize(
    "model", ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5", "claude-fable-5-2", "claude-opus-4-8"]
)
def test_anthropic_omits_temperature_for_models_that_reject_it(model: str) -> None:
    """These models answer a request carrying ``temperature`` with a 400."""
    llm = get_provider("anthropic", api_key="test-key", model=model, temperature=0.3).create_llm()

    payload = llm._get_request_payload([HumanMessage(content="hi")])

    assert "temperature" not in payload


@pytest.mark.parametrize("model", ["claude-sonnet-4-6", "claude-haiku-4-5", "claude-haiku-4-5-20251001"])
def test_anthropic_sends_temperature_for_models_that_take_it(model: str) -> None:
    llm = get_provider("anthropic", api_key="test-key", model=model, temperature=0.3).create_llm()

    payload = llm._get_request_payload([HumanMessage(content="hi")])

    assert payload["temperature"] == 0.3
