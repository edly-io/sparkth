from datetime import datetime

from sparkth.plugins.compose.constants import (
    CALL_APPROVAL_REQUIRED_DESCRIPTION,
    OFFERING_CHOICES,
    REFUSAL_MESSAGE,
    SYSTEM_PROMPT_SKELETON,
)
from sparkth.plugins.compose.lib.hooks import Agent


def render_system_prompt(agent: Agent) -> str:
    """Render the system prompt of an agent.

    The prompt is the skeleton, which holds the rules all agents share, with the agent's own prompt inserted.
    - Agent's prompt: Inserted as written, so a brace in it reaches the model unchanged.
    - Language: Not set here. The skeleton tells the model to write in the language of the author's latest message.
    - Refusal sentence: Inserted in English. The skeleton tells the model to send it in the conversation's language.

    Args:
        agent: The agent whose title and prompt are inserted.

    Returns:
        The system prompt, with the current date and time.
    """
    return SYSTEM_PROMPT_SKELETON.format(
        current_datetime=datetime.now(),
        refusal_message=REFUSAL_MESSAGE,
        call_approval_required_description=CALL_APPROVAL_REQUIRED_DESCRIPTION,
        work=f"## {agent.title}\n{agent.prompt}",
        offering_choices=OFFERING_CHOICES,
    )
