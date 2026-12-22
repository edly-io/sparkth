"""Reading a plugin's text assets."""

from pathlib import Path

import pytest

import sparkth
from sparkth.lib.assets import read_asset

PACKAGE = Path(sparkth.__file__).parent
PROMPT_FILES = sorted(path for path in PACKAGE.rglob("*.md") if "assets" in path.relative_to(PACKAGE).parts)
MAX_LINE_CHARS = 120
MAX_FILE_CHARS = 10_000


def test_it_reads_the_asset_beside_the_module_without_surrounding_whitespace(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "prompt.txt").write_text("\n  Answer briefly.\n\n", encoding="utf-8")

    assert read_asset(str(tmp_path / "constants.py"), "prompt.txt") == "Answer briefly."


def test_a_missing_asset_is_not_swallowed(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_asset(str(tmp_path / "constants.py"), "missing.txt")


@pytest.mark.parametrize("path", PROMPT_FILES, ids=lambda path: str(path.relative_to(PACKAGE)))
class TestPromptFile:
    def test_its_lines_fit_the_line_limit(self, path: Path) -> None:
        lines = path.read_text(encoding="utf-8").splitlines()

        assert [(number, len(line)) for number, line in enumerate(lines, 1) if len(line) > MAX_LINE_CHARS] == []

    def test_it_fits_the_file_limit(self, path: Path) -> None:
        assert len(path.read_text(encoding="utf-8")) <= MAX_FILE_CHARS

    def test_its_lines_have_no_trailing_whitespace(self, path: Path) -> None:
        lines = path.read_text(encoding="utf-8").splitlines()

        assert [number for number, line in enumerate(lines, 1) if line != line.rstrip()] == []

    def test_it_ends_with_one_newline(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8")

        assert text.endswith("\n") and not text.endswith("\n\n")
