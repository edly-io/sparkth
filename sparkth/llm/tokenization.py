"""Counting a text's tokens, and cutting a text to its first tokens.

Counts are an estimate: every provider splits text its own way, and one encoding stands in for them all.
"""

import tiktoken

from sparkth.core.config import get_settings

_ENCODING = tiktoken.get_encoding(get_settings().LLM_TOKEN_ENCODING)


def count_tokens(text: str) -> int:
    """Count the tokens in a text.

    Args:
        text: The text to count.

    Returns:
        The number of tokens.
    """
    return len(_ENCODING.encode(text))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Cut a text to its first tokens.

    Args:
        text: The text to cut.
        max_tokens: The most tokens to keep.

    Returns:
        The start of the text, at most ``max_tokens`` tokens long, or the whole text when it fits. A character
        split by the cut is dropped, so the result always starts the text.
    """
    tokens = _ENCODING.encode(text)
    if len(tokens) <= max_tokens:
        return text
    return _ENCODING.decode(tokens[:max_tokens], errors="ignore")
