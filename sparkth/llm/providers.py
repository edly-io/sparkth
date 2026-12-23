from abc import ABC, abstractmethod
from typing import Any, ClassVar, TypedDict

import httpx
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import LangChainException
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from sparkth.lib.log import get_logger

logger = get_logger(__name__)


def to_langchain_messages(messages: list[dict[str, Any]]) -> list[AnyMessage]:
    """Convert ``{"role", "content"}`` dicts to LangChain messages; any role but system or assistant is the user's."""
    langchain_messages: list[AnyMessage] = []

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")

        if role == "system":
            langchain_messages.append(SystemMessage(content=content))
        elif role == "assistant":
            langchain_messages.append(AIMessage(content=content))
        else:
            langchain_messages.append(HumanMessage(content=content))

    return langchain_messages


class BaseChatProvider(ABC):
    # Stable provider identifier recorded as AI provenance on audit events;
    # subclasses set it to their PROVIDER_REGISTRY key.
    provider_name: ClassVar[str]

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_retries: int = 2,
    ):
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self._llm: Any = None
        self.system_prompt = system_prompt or ""

    @abstractmethod
    def _create_llm(self, streaming: bool = False) -> Any:
        pass

    def create_llm(self, streaming: bool = False) -> Any:
        """Public interface for creating a configured LangChain LLM instance."""
        return self._create_llm(streaming=streaming)

    async def send_message(self, messages: list[dict[str, Any]], max_tokens: int | None = None) -> dict[str, Any]:
        """Send a message and get the model's reply, without tools."""
        try:
            return await self._send_message_simple(self._create_llm(streaming=False), messages)
        except (LangChainException, ValidationError, ValueError, RuntimeError, httpx.RemoteProtocolError) as e:
            logger.error(f"Error in send_message: {e}")
            raise

    async def _send_message_simple(self, llm: Any, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """Send a message without tools."""
        langchain_messages: list[BaseMessage] = [SystemMessage(content=self.system_prompt)]
        langchain_messages.extend(to_langchain_messages(messages))

        response = await llm.ainvoke(langchain_messages)

        return {
            "content": response.content,
            "role": "assistant",
            "model": self.model,
            "tool_calls": None,
            "metadata": {
                "response_metadata": getattr(response, "response_metadata", {}),
                "usage_metadata": getattr(response, "usage_metadata", {}),
            },
        }


class OpenAIProvider(BaseChatProvider):
    provider_name: ClassVar[str] = "openai"

    def _create_llm(self, streaming: bool = False) -> ChatOpenAI:
        return ChatOpenAI(  # type: ignore[call-arg]
            api_key=self.api_key,
            model=self.model,
            temperature=self.temperature,
            streaming=streaming,
            max_retries=self.max_retries,
        )


# Claude models that still take a sampling temperature. Opus 4.7 and every later model reject it
# with a 400, so a model not listed here gets none.
_ANTHROPIC_TEMPERATURE_MODEL_PREFIXES = (
    "claude-3",
    "claude-opus-4-0",
    "claude-opus-4-1",
    "claude-opus-4-2025",
    "claude-opus-4-5",
    "claude-opus-4-6",
    "claude-sonnet-4-0",
    "claude-sonnet-4-2025",
    "claude-sonnet-4-5",
    "claude-sonnet-4-6",
    "claude-haiku-4-5",
)


def anthropic_model_accepts_temperature(model: str) -> bool:
    """Whether the Anthropic API accepts a ``temperature`` for ``model``."""
    return model.startswith(_ANTHROPIC_TEMPERATURE_MODEL_PREFIXES)


class AnthropicProvider(BaseChatProvider):
    provider_name: ClassVar[str] = "anthropic"

    def _create_llm(self, streaming: bool = False) -> ChatAnthropic:
        return ChatAnthropic(  # type: ignore[call-arg]
            api_key=self.api_key,
            model=self.model,
            temperature=self.temperature if anthropic_model_accepts_temperature(self.model) else None,
            streaming=streaming,
            max_retries=self.max_retries,
        )


class GoogleProvider(BaseChatProvider):
    provider_name: ClassVar[str] = "google"

    def _create_llm(self, streaming: bool = False) -> ChatGoogleGenerativeAI:
        return ChatGoogleGenerativeAI(
            google_api_key=self.api_key,
            model=self.model,
            temperature=self.temperature,
            streaming=streaming,
            max_retries=self.max_retries,
        )


PROVIDER_REGISTRY: dict[str, type[BaseChatProvider]] = {
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "google": GoogleProvider,
}

DEFAULT_PROVIDER = "anthropic"
DEFAULT_MODEL = "claude-sonnet-5-5"

PROVIDER_MODELS: dict[str, list[str]] = {
    "openai": [
        "gpt-4o",
        "gpt-4o-mini",
        "o1",
        "o1-mini",
        "o3-mini",
    ],
    "anthropic": [
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-haiku-5-5",
        "claude-fable-5-2",
        "claude-sonnet-4-6",
        "claude-opus-4-8",
        "claude-haiku-4-5",
    ],
    "google": [
        "gemini-2.0-flash",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
    ],
}

# Smallest capable model per provider, for quick calls such as classifying or routing a message.
SMALL_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
    "google": "gemini-2.0-flash",
}

_registry_only = set(PROVIDER_REGISTRY) - set(PROVIDER_MODELS)
_models_only = set(PROVIDER_MODELS) - set(PROVIDER_REGISTRY)
_without_small_model = set(PROVIDER_REGISTRY) - set(SMALL_MODELS)
if _registry_only or _models_only or _without_small_model:
    raise ValueError(
        f"PROVIDER_REGISTRY, PROVIDER_MODELS and SMALL_MODELS are out of sync. Registry only: {_registry_only}, "
        f"Models only: {_models_only}, No small model: {_without_small_model}"
    )


def get_provider(
    provider_name: str,
    api_key: str,
    model: str,
    system_prompt: str | None = None,
    temperature: float = 0.7,
    max_retries: int = 2,
) -> BaseChatProvider:
    """Get a chat provider instance."""
    provider_class = PROVIDER_REGISTRY.get(provider_name.lower())

    if not provider_class:
        supported = ", ".join(PROVIDER_REGISTRY.keys())
        raise ValueError(f"Unsupported provider: {provider_name}. Supported providers: {supported}")

    return provider_class(api_key, model, system_prompt, temperature, max_retries)


def small_model_for(provider_name: str) -> str:
    """Return the smallest model registered for ``provider_name``.

    Raises:
        ValueError: no small model is registered for that provider.
    """
    model = SMALL_MODELS.get(provider_name)
    if model is None:
        raise ValueError(f"Unsupported provider for a small model: {provider_name!r}")
    return model


def get_supported_providers() -> list[str]:
    """Get list of supported provider names."""
    return list(PROVIDER_REGISTRY.keys())


def get_models_for_provider(provider: str) -> list[str]:
    """Get the list of available model IDs for a given provider."""
    return PROVIDER_MODELS.get(provider.lower(), [])


class ProviderCatalogEntry(TypedDict):
    id: str
    label: str
    models: list[str]


def get_provider_catalog() -> list[ProviderCatalogEntry]:
    """Return all providers with their available models."""
    return [{"id": p, "label": p.capitalize(), "models": PROVIDER_MODELS[p]} for p in PROVIDER_REGISTRY]
