import inspect
import string
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, get_type_hints

from pydantic import BaseModel

from sparkth.lib.audit import audited_tool
from sparkth.lib.hooks import PluginCollectionHook
from sparkth.lib.log import get_logger
from sparkth.lib.mcp.exceptions import ToolStatusPlaceholderUnknown

logger = get_logger(__name__)


@dataclass
class Tool:
    """A tool a plugin contributes to the MCP server and to Compose's agents.

    The tool's name and description come from the handler (its name and docstring), and its input schema from the
    handler's signature. The handler is wrapped for audit at construction, so every consumer records the tool call
    without instrumenting itself.
    - A tool without a status leaves the status the user reads as it is, or returns it to the agent's after the tool.
    - A status may name parameters of the handler that are annotated ``int``, in braces, e.g. ``{module_number}``, and
      shows the values of the call. Any other name in braces is refused at construction.
    - The MCP server runs a tool that requires approval like any other, and ignores the statuses.

    Attributes:
        handler: The function the tool runs.
        category: The group the tool is listed under, or None for no group.
        approval_required: Whether a call waits for a person's approval in Compose.
        status: What the user reads while the tool runs in a Compose agent, marked for translation.
        status_after: What the user reads once a call has run, marked for translation.
        status_after_failure: What the user reads once a call has failed or was rejected, marked for translation.
    """

    handler: Callable[..., Any]
    category: str | None = None
    approval_required: bool = False
    status: str | None = None
    status_after: str | None = None
    status_after_failure: str | None = None

    def __post_init__(self) -> None:
        for status in (self.status, self.status_after, self.status_after_failure):
            _check_status_placeholders(self.handler, status)
        self.handler = audited_tool(self.handler)

    @property
    def name(self) -> str:
        return self.handler.__name__

    @property
    def description(self) -> str:
        return (self.handler.__doc__ or "").strip()

    @property
    def input_schema(self) -> dict[str, Any]:
        return generate_input_schema(self.handler)


def get_status_placeholders(status: str | None) -> list[str]:
    """Get the names in braces of a status, each once, in the order they first appear.

    Args:
        status: The status a tool gives, or None.

    Returns:
        The names, or an empty list when the status names nothing.
    """
    if not status:
        return []
    names = (name for _, name, _, _ in string.Formatter().parse(status) if name is not None)
    return list(dict.fromkeys(names))


def _check_status_placeholders(handler: Callable[..., Any], status: str | None) -> None:
    """Check that every name in braces of ``status`` is a parameter of ``handler`` annotated ``int``.

    Args:
        handler: The function the tool runs.
        status: The status a tool gives, or None.

    Raises:
        ToolStatusPlaceholderUnknown: A name in braces is not a parameter of the handler annotated ``int``.
    """
    placeholders = get_status_placeholders(status)
    if not placeholders:
        return
    hints = get_type_hints(handler)
    parameters = inspect.signature(handler).parameters
    for placeholder in placeholders:
        if placeholder not in parameters or hints.get(placeholder) is not int:
            raise ToolStatusPlaceholderUnknown(handler.__name__, placeholder)


# MCP tools contributed by plugins, consumed by the MCP server (sparkth/mcp/main.py).
MCP_TOOLS: PluginCollectionHook[Tool] = PluginCollectionHook()


def generate_input_schema(func: Callable[..., Any]) -> dict[str, Any]:
    """Auto-generate a JSON Schema from a function signature using type hints."""
    try:
        sig = inspect.signature(func)
        type_hints = get_type_hints(func)

        properties: dict[str, Any] = {}
        required: list[str] = []

        for param_name, param in sig.parameters.items():
            if param_name == "self":
                continue

            param_type = type_hints.get(param_name, str)
            properties[param_name] = type_to_json_schema(param_type)

            if param.default == inspect.Parameter.empty:
                required.append(param_name)

        schema: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return schema

    except (TypeError, NameError, AttributeError) as e:
        logger.warning("Failed to generate input schema for %s: %s. Using empty schema.", func.__name__, e)
        return {"type": "object", "properties": {}}


def type_to_json_schema(py_type: type[Any]) -> dict[str, Any]:
    """Convert a Python type to a JSON Schema type definition."""
    # Check if it's a Pydantic BaseModel
    if isinstance(py_type, type) and issubclass(py_type, BaseModel):
        model_schema = py_type.model_json_schema()
        defs = model_schema.get("$defs", {})
        properties = model_schema.get("properties", {})
        # Resolve all $ref references inline so the schema is self-contained
        resolved_properties = {k: resolve_schema_refs(v, defs) for k, v in properties.items()}
        return {
            "type": "object",
            "properties": resolved_properties,
            "required": model_schema.get("required", []),
        }

    type_map: dict[type[Any], dict[str, str]] = {
        int: {"type": "integer"},
        float: {"type": "number"},
        str: {"type": "string"},
        bool: {"type": "boolean"},
        list: {"type": "array"},
        dict: {"type": "object"},
    }

    if py_type in type_map:
        return type_map[py_type]

    origin = getattr(py_type, "__origin__", None)
    if origin is list:
        return {"type": "array"}
    elif origin is dict:
        return {"type": "object"}

    return {"type": "string"}


def resolve_schema_refs(schema: Any, defs: dict[str, Any]) -> Any:
    """Recursively resolve all $ref references inline within a JSON schema."""
    if not isinstance(schema, dict):
        return schema

    if "$ref" in schema:
        ref_path = schema["$ref"]
        if ref_path.startswith("#/$defs/"):
            def_name = ref_path.split("/")[-1]
            if def_name in defs:
                resolved = defs[def_name].copy()
                # Merge any extra keys (e.g. description) from the referencing schema
                for key, value in schema.items():
                    if key != "$ref":
                        resolved[key] = value
                return resolve_schema_refs(resolved, defs)
        return schema

    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "$defs":
            continue
        elif key == "properties" and isinstance(value, dict):
            result[key] = {k: resolve_schema_refs(v, defs) for k, v in value.items()}
        elif key == "items" and isinstance(value, dict):
            result[key] = resolve_schema_refs(value, defs)
        elif key == "anyOf" and isinstance(value, list):
            result[key] = [resolve_schema_refs(v, defs) if isinstance(v, dict) else v for v in value]
        elif key == "allOf" and isinstance(value, list):
            result[key] = [resolve_schema_refs(v, defs) if isinstance(v, dict) else v for v in value]
        else:
            result[key] = value
    return result
