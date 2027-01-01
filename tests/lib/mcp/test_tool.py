from typing import Any

import pytest

from sparkth.lib.mcp.exceptions import ToolStatusPlaceholderUnknown
from sparkth.lib.mcp.hooks import Tool, generate_input_schema


class _Payload:
    pass


async def handler_with_doc(payload: str) -> dict[str, Any]:
    """Do a thing with the payload."""
    return {}


async def handler_without_doc(name: str, count: int = 0) -> dict[str, Any]:
    return {}


def test_name_is_handler_name() -> None:
    assert Tool(handler_with_doc).name == "handler_with_doc"


def test_description_is_stripped_docstring() -> None:
    assert Tool(handler_with_doc).description == "Do a thing with the payload."


def test_description_empty_without_docstring() -> None:
    assert Tool(handler_without_doc).description == ""


def test_input_schema_matches_generator() -> None:
    tool = Tool(handler_without_doc)
    assert tool.input_schema == generate_input_schema(handler_without_doc)


def test_category_defaults_none_and_is_stored() -> None:
    assert Tool(handler_with_doc).category is None
    assert Tool(handler_with_doc, category="things").category == "things"


def test_approval_required_defaults_false_and_is_stored() -> None:
    assert Tool(handler_with_doc).approval_required is False
    assert Tool(handler_with_doc, approval_required=True).approval_required is True


async def count_module(module_number: int, note: str) -> str:
    return note


STATUS_FIELDS = ("status", "status_after", "status_after_failure")


def _create_tool_with_status(field: str, status: str) -> Tool:
    fields: dict[str, Any] = {field: status}
    return Tool(count_module, **fields)


@pytest.mark.parametrize("field", STATUS_FIELDS)
def test_a_status_may_name_a_whole_number_parameter(field: str) -> None:
    status = "Writing module {module_number}…"

    assert getattr(_create_tool_with_status(field, status), field) == status


@pytest.mark.parametrize("field", STATUS_FIELDS)
@pytest.mark.parametrize(
    "placeholder", ["note", "module_count"], ids=["a_text_parameter", "a_name_that_is_no_parameter"]
)
def test_a_status_naming_an_unknown_or_text_parameter_is_refused(field: str, placeholder: str) -> None:
    with pytest.raises(ToolStatusPlaceholderUnknown) as raised:
        _create_tool_with_status(field, "Done with {" + placeholder + "}…")

    assert placeholder in str(raised.value)
    assert "count_module" in str(raised.value)
