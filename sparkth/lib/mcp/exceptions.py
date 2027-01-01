"""Exceptions a tool raises for the agent that called it, and for a tool that is defined wrongly."""


class ToolFailure(Exception):
    """A failure a tool reports on purpose, for the agent that called it to act on.

    ``str()`` is written for that agent: it says what was wrong with the work it submitted and what
    to change, and holds nothing about how the server works. A surface that runs tools for an agent
    hands it this text. Any other exception a tool raises is unplanned, and the agent is told only
    that the tool failed.
    """


class ToolStatusPlaceholderUnknown(Exception):
    """Raised when a tool's status names something other than a whole-number parameter of its handler.

    Attributes:
        tool_name: The name of the tool whose status is wrong.
        placeholder: The name in braces that is not a whole-number parameter.
    """

    def __init__(self, tool_name: str, placeholder: str) -> None:
        self.tool_name = tool_name
        self.placeholder = placeholder
        super().__init__(
            f"The status of tool '{tool_name}' names '{{{placeholder}}}', which is not a whole-number parameter "
            "of its handler."
        )
