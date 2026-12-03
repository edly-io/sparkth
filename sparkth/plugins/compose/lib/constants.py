"""Constants for Compose agents."""

import re
from typing import Final

# The name of the tool Compose's planner refuses a message with.
REFUSAL_TOOL_NAME: Final = "refuse"

# The name of Compose's planner, which hands each message to an agent.
PLANNER_AGENT_NAME: Final = "compose"

# The planner's tool that shows the author its plan for a request of several steps.
SHOW_PLAN_TOOL_NAME: Final = "show_plan"

# The planner's tool that drops a plan from an earlier message when the author asks to stop it.
DROP_PLAN_TOOL_NAME: Final = "drop_plan"

# Names Compose keeps for itself.
RESERVED_AGENT_NAMES: Final = frozenset(
    {PLANNER_AGENT_NAME, SHOW_PLAN_TOOL_NAME, DROP_PLAN_TOOL_NAME, REFUSAL_TOOL_NAME}
)

# An agent's name is the tool name Compose calls it by.
AGENT_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*$")
