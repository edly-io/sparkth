"""The schema each agent's structured reply is sent to a provider with: Anthropic refuses a native output schema with
too many optional fields, so every property must be required."""

from typing import Any

from langchain.agents.structured_output import ProviderStrategy
from langchain_anthropic.chat_models import _convert_to_anthropic_output_config_format
from pydantic import BaseModel, Field

from sparkth.lib.plugins import PluginAccess, get_plugin_loader
from sparkth.plugins.compose.lib.hooks import Agent, enabled_agents
from sparkth.plugins.compose.planner.structured_reply import create_structured_reply_format


class WithOptionalField(BaseModel):
    """A reply with an optional field inside a nested model, and an optional list."""

    class Nested(BaseModel):
        note: str | None = None

    title: str
    nested: list[Nested] = []


class WithRulesTheGrammarDrops(BaseModel):
    """A reply with a rule that Anthropic's grammar cannot enforce: a string length and a count of items."""

    label: str = Field(min_length=1)
    marks: list[str] = Field(min_length=2)


class WithFieldsNamedLikeKeywords(BaseModel):
    """A reply with fields named as the keywords of a JSON schema, and an optional one in a nested model."""

    class Nested(BaseModel):
        default: str | None = None

    properties: list[str]
    items: Nested = Nested()


def _get_optional_properties(schema: Any, path: str = "") -> list[str]:
    """Get the properties of ``schema``, and of every object inside it, that the schema does not require.

    Args:
        schema: A JSON schema, or a part of one.
        path: Where ``schema`` sits in the whole schema.

    Returns:
        The path of each property that is not required.
    """
    if isinstance(schema, list):
        return [
            optional
            for position, part in enumerate(schema)
            for optional in _get_optional_properties(part, f"{path}[{position}]")
        ]
    if not isinstance(schema, dict):
        return []
    required = schema.get("required", [])
    own = [f"{path}.{name}" for name in schema.get("properties", {}) if name not in required]
    inside = [optional for key, part in schema.items() for optional in _get_optional_properties(part, f"{path}/{key}")]
    return own + inside


def _get_agents_with_a_structured_reply() -> list[Agent]:
    """Get every agent of the loaded plugins that replies with data."""
    # Loading the plugins registers their agents.
    get_plugin_loader().get_loaded_plugins()
    agents = enabled_agents(PluginAccess(frozenset(), None))
    return [agent for agent in agents if agent.structured_reply is not None]


def _get_native_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Get the JSON schema a provider that gives the structured reply natively is sent for ``schema``."""
    strategy = create_structured_reply_format(schema, True)
    assert isinstance(strategy, ProviderStrategy)
    kwargs: dict[str, Any] = strategy.to_model_kwargs()
    native_schema: dict[str, Any] = kwargs["response_format"]["json_schema"]["schema"]
    return native_schema


def _get_wire_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Get the JSON schema that Anthropic is sent for ``schema``, after its own conversion of the native schema."""
    converted: dict[str, Any] = _convert_to_anthropic_output_config_format(_get_native_schema(schema))
    wire_schema: dict[str, Any] = converted["schema"]
    return wire_schema


def test_the_checker_finds_an_optional_property_at_every_level() -> None:
    optional = _get_optional_properties(WithOptionalField.model_json_schema())

    assert sorted(optional) == [".nested", "/$defs/Nested.note"]


def test_the_checker_finds_optional_properties_in_the_storyboard_reply_as_it_is_written() -> None:
    agent = next(agent for agent in _get_agents_with_a_structured_reply() if agent.name == "storyboard")
    assert agent.structured_reply is not None

    assert _get_optional_properties(agent.structured_reply.schema.model_json_schema()) != []


def test_a_reply_with_optional_fields_is_sent_with_every_property_required() -> None:
    assert _get_optional_properties(_get_native_schema(WithOptionalField)) == []


def test_a_field_named_like_a_schema_keyword_is_required_and_is_not_read_as_a_schema() -> None:
    native_schema = _get_native_schema(WithFieldsNamedLikeKeywords)

    assert native_schema["required"] == ["properties", "items"]
    assert "required" not in native_schema["properties"]
    assert native_schema["$defs"]["Nested"]["required"] == ["default"]


def test_the_loaded_plugins_give_the_storyboard_and_the_section_selection_replies() -> None:
    names = {agent.name for agent in _get_agents_with_a_structured_reply()}

    assert {"storyboard", "rag"} <= names


def test_every_agents_structured_reply_is_sent_with_every_property_required() -> None:
    sent = {
        agent.name: _get_optional_properties(_get_native_schema(agent.structured_reply.schema))
        for agent in _get_agents_with_a_structured_reply()
        if agent.structured_reply is not None
    }

    assert all(optional == [] for optional in sent.values()), sent


def test_a_reply_with_optional_fields_keeps_every_property_required_on_the_wire() -> None:
    assert _get_optional_properties(_get_wire_schema(WithOptionalField)) == []


def test_every_agents_structured_reply_keeps_every_property_required_on_the_wire() -> None:
    sent = {
        agent.name: _get_optional_properties(_get_wire_schema(agent.structured_reply.schema))
        for agent in _get_agents_with_a_structured_reply()
        if agent.structured_reply is not None
    }

    assert all(optional == [] for optional in sent.values()), sent


def test_the_rules_the_grammar_drops_reach_the_model_only_as_text_in_the_description() -> None:
    """The grammar cannot enforce a string length or a count of items, so a reply can break them and is asked for
    again."""
    properties = _get_wire_schema(WithRulesTheGrammarDrops)["properties"]

    assert "minLength" not in properties["label"]
    assert "minLength: 1" in properties["label"]["description"]
    assert "minItems" not in properties["marks"]
    assert "minItems: 2" in properties["marks"]["description"]
