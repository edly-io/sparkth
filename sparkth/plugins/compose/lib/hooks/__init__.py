"""Hooks through which a plugin gives Compose an agent and sources of context."""

from sparkth.plugins.compose.lib.hooks.agents import (
    COMPOSE_AGENTS,
    Agent,
    AgentStructuredReply,
    enabled_agents,
    register_agent,
)
from sparkth.plugins.compose.lib.hooks.context_sources import (
    COMPOSE_CONTEXT_SOURCES,
    get_available_context_sources,
    register_context_source,
)

__all__ = [
    "COMPOSE_AGENTS",
    "COMPOSE_CONTEXT_SOURCES",
    "Agent",
    "AgentStructuredReply",
    "enabled_agents",
    "get_available_context_sources",
    "register_agent",
    "register_context_source",
]
