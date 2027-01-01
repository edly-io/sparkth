"""How an agent's structured reply is asked for: natively as the reply's own text, or by a tool call."""

import copy
from typing import Any

from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from pydantic import BaseModel

# The keywords of a JSON schema whose value maps names to schemas: its properties and its definitions.
_SCHEMA_MAP_KEYWORDS = ("properties", "$defs", "definitions")

# The keywords of a JSON schema whose value is a list of schemas.
_SCHEMA_LIST_KEYWORDS = ("anyOf", "oneOf", "allOf", "prefixItems")

# The keywords of a JSON schema whose value is a schema.
_SCHEMA_KEYWORDS = ("items", "additionalProperties", "not")


def _require_every_property(schema: Any) -> None:
    """Make every object of ``schema``, nested ones included, require all of its properties, in place.

    Only the places of a JSON schema that hold a schema are entered, so a property named like a keyword is left alone.

    Args:
        schema: A JSON schema, or a part of one that holds a schema.
    """
    if not isinstance(schema, dict):
        return
    properties = schema.get("properties")
    if isinstance(properties, dict):
        schema["required"] = list(properties)
    for key in _SCHEMA_MAP_KEYWORDS:
        for part in schema.get(key, {}).values():
            _require_every_property(part)
    for key in _SCHEMA_LIST_KEYWORDS:
        for part in schema.get(key, []):
            _require_every_property(part)
    for key in _SCHEMA_KEYWORDS:
        _require_every_property(schema.get(key))


class _AllRequiredProviderStrategy(ProviderStrategy[BaseModel]):
    """The provider's native structured output, with every property of the schema required.

    A provider compiles the native schema into a grammar and refuses one with too many optional properties.
    """

    def to_model_kwargs(self) -> dict[str, Any]:
        """Convert the strategy to the arguments that make a model give its reply as text of the schema.

        Returns:
            The arguments to bind to a model, with every property of the schema required.
        """
        kwargs = copy.deepcopy(super().to_model_kwargs())
        _require_every_property(kwargs["response_format"]["json_schema"]["schema"])
        return kwargs


def create_structured_reply_format(
    schema: type[BaseModel], is_native: bool
) -> ProviderStrategy[BaseModel] | ToolStrategy[BaseModel]:
    """Create how the model is asked for a structured reply of ``schema``.

    Args:
        schema: The shape of the structured reply.
        is_native: Whether the provider gives the reply natively as text, instead of by a tool call.

    Returns:
        The provider's native structured output with every property required when ``is_native``, a tool call
        otherwise.
    """
    if is_native:
        return _AllRequiredProviderStrategy(schema)
    return ToolStrategy(schema=schema)
