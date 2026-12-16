from datetime import datetime

from sparkth.plugins.compose.constants import (
    REFUSAL_MESSAGE,
    STUDIO_COURSE_SECTION,
    STUDIO_NEVER_CHANGED_RULE,
    STUDIO_OUTLINE_WRITING_RULE,
    STUDIO_POINTED_BLOCK_RULE,
    STUDIO_SETTINGS_WRITING_RULE,
    STUDIO_UNIT_WRITING_RULE,
    SYSTEM_PROMPT_SKELETON,
)
from sparkth.plugins.compose.lib.enums import OptionsFence, StudioSurface
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.lib.studio import StudioTurnContext


def _get_studio_writing_rule(context: StudioTurnContext) -> str:
    """Return what a model is told it may write from the Studio page a turn was sent from.

    Args:
        context: Where in the course the author is.

    Returns:
        The rule of the page. On the outline page it also says to work at the block the author
        pointed at, when they pointed at one.
    """
    match context.surface:
        case StudioSurface.UNIT:
            return f"{STUDIO_UNIT_WRITING_RULE}\n{STUDIO_NEVER_CHANGED_RULE}"
        case StudioSurface.OUTLINE if context.block_key is not None:
            return f"{STUDIO_OUTLINE_WRITING_RULE}\n{STUDIO_NEVER_CHANGED_RULE}\n{STUDIO_POINTED_BLOCK_RULE}"
        case StudioSurface.OUTLINE:
            return f"{STUDIO_OUTLINE_WRITING_RULE}\n{STUDIO_NEVER_CHANGED_RULE}"
        case StudioSurface.SETTINGS:
            return STUDIO_SETTINGS_WRITING_RULE


def render_studio_course_section(context: StudioTurnContext) -> str:
    """Render what a model is told about the Open edX course a turn was sent from.

    The section names the course, the Studio page, the block that page shows and the blocks the
    author selected, then gives the rules of writing from Studio and what that page may write.

    Args:
        context: Where in the course the author is.

    Returns:
        The section, ending without a blank line.
    """
    return STUDIO_COURSE_SECTION.format(
        course_key=context.course_key,
        surface=context.surface.value,
        block_key=context.block_key or "none",
        selected_block_keys=", ".join(context.selected_block_keys) or "none",
        writing_rule=_get_studio_writing_rule(context),
    ).rstrip()


def render_system_prompt(agent: Agent, studio_context: StudioTurnContext | None = None) -> str:
    """Render ``agent``'s system prompt: Compose's skeleton with the agent's prompt under its title.

    With ``studio_context``, the prompt ends with the Open edX course the turn was sent from.

    The skeleton holds every rule the agents share: the date, the assistant's identity, the
    output language, the response boundaries and the offering-choices format. The agent's prompt is
    inserted as a value, never formatted, so a brace in it reaches the model as written.

    No language is injected. The skeleton tells the model to write in the language of the
    user's most recent message and to switch when the user does. The date is the only
    substitution that varies per request. The refusal sentence is the English source constant,
    which the model is told to send in the conversation's language.
    """
    prompt = SYSTEM_PROMPT_SKELETON.format(
        current_datetime=datetime.now(),
        refusal_message=REFUSAL_MESSAGE,
        work=f"## {agent.title}\n{agent.prompt}",
        options_tag=OptionsFence.MULTIPLE,
        single_options_tag=OptionsFence.SINGLE,
    )
    if studio_context is not None:
        prompt = f"{prompt.rstrip()}\n\n{render_studio_course_section(studio_context)}"
    return prompt
