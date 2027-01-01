"""The schema each agent's structured reply is sent to a provider with: Anthropic refuses a native output schema with
too many optional fields, so every property must be required."""

from sparkth.lib.plugins import PluginAccess, get_plugin_loader
from sparkth.lib.testing import get_native_schema, get_optional_properties, get_wire_schema
from sparkth.plugins.compose.lib.hooks import Agent, enabled_agents


def _get_agents_with_a_structured_reply() -> list[Agent]:
    """Get every agent of the loaded plugins that replies with data."""
    # Loading the plugins registers their agents.
    get_plugin_loader().get_loaded_plugins()
    agents = enabled_agents(PluginAccess(frozenset(), None))
    return [agent for agent in agents if agent.structured_reply is not None]


def test_the_checker_finds_optional_properties_in_the_storyboard_reply_as_it_is_written() -> None:
    agent = next(agent for agent in _get_agents_with_a_structured_reply() if agent.name == "storyboard")
    assert agent.structured_reply is not None

    assert get_optional_properties(agent.structured_reply.schema.model_json_schema()) != []


def test_the_loaded_plugins_give_the_storyboard_and_the_section_selection_replies() -> None:
    names = {agent.name for agent in _get_agents_with_a_structured_reply()}

    assert {"storyboard", "rag"} <= names


def test_every_agents_structured_reply_is_sent_with_every_property_required() -> None:
    sent = {
        agent.name: get_optional_properties(get_native_schema(agent.structured_reply.schema))
        for agent in _get_agents_with_a_structured_reply()
        if agent.structured_reply is not None
    }

    assert all(optional == [] for optional in sent.values()), sent


def test_every_agents_structured_reply_keeps_every_property_required_on_the_wire() -> None:
    sent = {
        agent.name: get_optional_properties(get_wire_schema(agent.structured_reply.schema))
        for agent in _get_agents_with_a_structured_reply()
        if agent.structured_reply is not None
    }

    assert all(optional == [] for optional in sent.values()), sent
