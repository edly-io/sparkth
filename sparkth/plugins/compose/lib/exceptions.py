"""Domain exceptions raised when plugins contribute Compose agents or context sources.

Each is a programming error raised from a plugin's ``__init__``.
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


class DuplicateContextSource(Exception):
    """Raised when another context source already holds the name.

    The same source arriving again is accepted, so a plugin constructed more than once doesn't trip this.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Context source name '{name}' is already taken")


class ContextSourcesOverBudget(Exception):
    """Raised when a context source takes the sources' caps over Compose's context budget."""

    def __init__(self, total_token_cap: int, context_token_budget: int) -> None:
        self.total_token_cap = total_token_cap
        self.context_token_budget = context_token_budget
        super().__init__(
            f"The context sources' caps add up to {total_token_cap} tokens, more than "
            f"COMPOSE_CONTEXT_TOKEN_BUDGET={context_token_budget}"
        )
