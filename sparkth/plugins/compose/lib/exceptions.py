"""Domain exceptions of what Compose offers other plugins.

Those about agents are programming errors raised from a plugin's ``__init__``.
"""


class ChangeSetNotFound(Exception):
    """Raised when a user has no reply with a stored change set under the given conversation and message.

    One exception for an unknown conversation, someone else's, a message of another conversation
    and a reply that stored no change set: telling them apart would confirm what the caller may not see.
    """


class InvalidAgentName(Exception):
    """Raised when an agent's name can't be used as a tool name."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(
            f"Agent name '{name}' must start with a letter and use only lowercase letters, digits and underscores"
        )


class ReservedAgentName(Exception):
    """Raised when an agent claims a name Compose keeps for itself."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Agent name '{name}' is reserved")


class DuplicateAgentName(Exception):
    """Raised when another agent, another plugin or a registered MCP tool already holds the name.

    An equal agent from the same plugin is accepted, so a plugin constructed more than once doesn't
    trip this.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Agent name '{name}' is already taken")


class DuplicateAgentTool(Exception):
    """Raised when two of an agent's tools share a name."""

    def __init__(self, agent_name: str, tool_name: str) -> None:
        self.agent_name = agent_name
        self.tool_name = tool_name
        super().__init__(f"Agent '{agent_name}' has more than one tool named '{tool_name}'")
