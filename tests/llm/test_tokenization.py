"""Tests for counting a text's tokens and cutting a text to its first tokens."""

from sparkth.lib.llm import count_tokens, truncate_to_tokens

LONG_TEXT = "The cell membrane controls what enters and leaves the cell. " * 50


def test_text_is_counted_in_tokens() -> None:
    assert count_tokens("") == 0
    assert count_tokens("hello world") == 2


def test_text_is_cut_to_its_first_tokens() -> None:
    cut = truncate_to_tokens(LONG_TEXT, 10)

    assert count_tokens(cut) == 10
    assert LONG_TEXT.startswith(cut)


def test_text_within_the_limit_is_returned_whole() -> None:
    assert truncate_to_tokens("hello world", 2) == "hello world"
    assert truncate_to_tokens("hello world", 100) == "hello world"


def test_text_in_a_dense_script_is_cut_without_a_broken_character() -> None:
    dense = "汉字" * 500

    cut = truncate_to_tokens(dense, 7)

    assert 0 < count_tokens(cut) <= 7
    assert dense.startswith(cut)


def test_a_limit_of_no_tokens_keeps_nothing() -> None:
    assert truncate_to_tokens(LONG_TEXT, 0) == ""
