import re

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import lazy_gettext

# The name the plugin registers under.
SLACK_PLUGIN_NAME = "slack"

# Slack OAuth endpoints
SLACK_AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"

# Bot user-facing error and status messages: lazy translations, rendered with
# str() where the reply is dispatched.
NO_AI_KEY_MESSAGE = lazy_gettext(
    "I'm not configured with an AI key yet. Please ask your instructor to add one in the bot settings."
)
AI_KEY_UNAVAILABLE_MESSAGE = lazy_gettext(
    "I couldn't connect to the AI service right now. Please try again in a moment."
)
NO_FILES_RESOLVED_MESSAGE = lazy_gettext(
    "I don't have any documents available to answer that. "
    "Please ask your instructor to add documents to my reference list."
)
PLUGIN_DISABLED_MESSAGE = lazy_gettext("The TA Bot is currently disabled by your instructor.")
RAG_NOT_READY_MESSAGE = lazy_gettext("I'm still indexing the course documents. Please try again in a few minutes.")
DRIVE_FILE_NOT_FOUND_MESSAGE = lazy_gettext(
    "I couldn't access one of my reference documents. Please ask your instructor to check the bot's configured sources."
)
RETRIEVAL_ERROR_MESSAGE = lazy_gettext("Something went wrong while looking that up. Please try again in a moment.")

# What a caller is told when connecting a workspace while one is already connected.
WORKSPACE_ALREADY_CONNECTED_MESSAGE = lazy_gettext(
    "A Slack workspace is already connected. Disconnect it first before connecting a new one."
)

# Greeting detection pattern
GREETING_PATTERN = re.compile(
    r"^\s*(hi|hello|hey(\s+there)?|howdy|greetings|sup|yo|hiya|good\s+(morning|afternoon|evening))[^\w]*\s*$",
    re.IGNORECASE,
)

# LLM synthesis system prompt
SYNTHESIS_SYSTEM_PROMPT = read_asset(__file__, "synthesis_system_prompt.txt")
