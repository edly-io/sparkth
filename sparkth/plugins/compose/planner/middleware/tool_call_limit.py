"""The limit on the tool calls an agent makes in one run."""

from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain_core.messages import ToolCall
from pydantic import BaseModel

from sparkth.plugins.compose.planner.callbacks import get_structured_reply_tool_name


class AgentToolCallLimiter(ToolCallLimitMiddleware):
    """Blocks the tool calls an agent makes past its limit for a run, and does not count the call that gives its
    structured reply.
    """

    def __init__(self, run_limit: int, structured_reply_schema: type[BaseModel] | None) -> None:
        """Create a limiter that blocks the calls an agent makes past ``run_limit`` in one run.

        Args:
            run_limit: The most tool calls the agent may make in one run.
            structured_reply_schema: The shape of the agent's structured reply, if it has one.
        """
        super().__init__(run_limit=run_limit, exit_behavior="continue")
        self._structured_reply_tool_name = (
            get_structured_reply_tool_name(structured_reply_schema) if structured_reply_schema is not None else None
        )

    def _matches_tool_filter(self, tool_call: ToolCall) -> bool:
        """Say whether ``tool_call`` counts against the limit, which every call does but the structured reply's.

        This overrides a private hook of the library's limiter, which has no public way to leave a call out.

        Args:
            tool_call: The tool call to check.

        Returns:
            Whether the call counts.
        """
        return tool_call["name"] != self._structured_reply_tool_name
