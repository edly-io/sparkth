"""Tests for how an agent's structured reply is asked for: natively as text, or by a tool call."""

from langchain.agents.structured_output import ToolStrategy
from pydantic import BaseModel, Field

from sparkth.lib.llm import create_structured_reply_format
from sparkth.lib.testing import get_native_schema, get_optional_properties, get_wire_schema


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


def test_the_checker_finds_an_optional_property_at_every_level() -> None:
    optional = get_optional_properties(WithOptionalField.model_json_schema())

    assert sorted(optional) == [".nested", "/$defs/Nested.note"]


def test_a_provider_without_native_structured_output_is_asked_by_a_tool_call() -> None:
    strategy = create_structured_reply_format(WithOptionalField, False)

    assert isinstance(strategy, ToolStrategy)
    assert strategy.schema is WithOptionalField


def test_a_reply_with_optional_fields_is_sent_with_every_property_required() -> None:
    assert get_optional_properties(get_native_schema(WithOptionalField)) == []


def test_a_field_named_like_a_schema_keyword_is_required_and_is_not_read_as_a_schema() -> None:
    native_schema = get_native_schema(WithFieldsNamedLikeKeywords)

    assert native_schema["required"] == ["properties", "items"]
    assert "required" not in native_schema["properties"]
    assert native_schema["$defs"]["Nested"]["required"] == ["default"]


def test_a_reply_with_optional_fields_keeps_every_property_required_on_the_wire() -> None:
    assert get_optional_properties(get_wire_schema(WithOptionalField)) == []


def test_the_rules_the_grammar_drops_reach_the_model_only_as_text_in_the_description() -> None:
    """The grammar cannot enforce a string length or a count of items, so a reply can break them and is asked for
    again."""
    properties = get_wire_schema(WithRulesTheGrammarDrops)["properties"]

    assert "minLength" not in properties["label"]
    assert "minLength: 1" in properties["label"]["description"]
    assert "minItems" not in properties["marks"]
    assert "minItems: 2" in properties["marks"]["description"]
