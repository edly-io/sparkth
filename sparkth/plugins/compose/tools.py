"""Compose's agents' MCP tools as LangChain tools, and the category each tool call is recorded under.

Converting an MCP tool definition into a LangChain tool is pure input-to-output work, so those steps
are plain module-level functions.
"""

import asyncio
import inspect
import json
from typing import Any, get_type_hints

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError, create_model

from sparkth.lib.audit.callbacks import AUDIT_AT_HANDLER_TAG
from sparkth.lib.log import get_logger
from sparkth.lib.mcp.hooks import Tool
from sparkth.plugins.compose.constants import (
    APPROVAL_REQUIRED_METADATA_KEY,
    CALL_APPROVAL_REQUIRED_DESCRIPTION,
    STATUS_AFTER_FAILURE_METADATA_KEY,
    STATUS_AFTER_METADATA_KEY,
    STATUS_METADATA_KEY,
    TOOL_FAILED_UNEXPECTEDLY,
    UNKNOWN_TOOL_CATEGORY,
)
from sparkth.plugins.compose.lib.hooks import COMPOSE_AGENTS

logger = get_logger(__name__)


def tool_category(tool_name: str) -> str:
    """The category of the agent's tool ``tool_name``: the one it was contributed under, or its agent's
    name when it has none. A name no agent has is in ``UNKNOWN_TOOL_CATEGORY``."""
    for _plugin, agent in COMPOSE_AGENTS.iter_items():
        for tool in agent.tools:
            if tool.name == tool_name:
                return tool.category or agent.name
    return UNKNOWN_TOOL_CATEGORY


def get_handler_type_hints(handler: Any) -> dict[str, Any]:
    """Extract type hints from the handler function."""
    try:
        func = handler.__func__ if hasattr(handler, "__func__") else handler
        hints = get_type_hints(func)
        hints.pop("return", None)
        hints.pop("self", None)
        return hints
    except (TypeError, NameError, AttributeError) as e:
        logger.debug("Could not get type hints: %s", e)
        return {}


def build_args_schema_from_handler(name: str, handler: Any, handler_hints: dict[str, Any]) -> type[BaseModel] | None:
    """
    Build an args_schema Pydantic model directly from the handler's type hints.

    When the handler takes a single Pydantic model parameter (e.g. ``payload: CreateCourseArgs``),
    the model itself is used as args_schema. This flattens the schema for the LLM so it sees
    fields like ``org``, ``auth``, etc. directly instead of a wrapper ``payload`` object.
    The corresponding ``convert_args_to_handler_types`` handles re-wrapping the flat
    kwargs back into the expected model.

    For handlers with multiple parameters, a dynamic model is built preserving
    original types (including nested Pydantic models).

    Falls back to None if hints are unavailable.
    """
    try:
        if not handler_hints:
            return None

        func = handler.__func__ if hasattr(handler, "__func__") else handler
        sig = inspect.signature(func)
        params = {k: v for k, v in sig.parameters.items() if k != "self"}

        # Single Pydantic model parameter → use the model directly as args_schema
        # so the LLM sees its fields as top-level tool parameters.
        if len(params) == 1:
            param_name = next(iter(params))
            param_type = handler_hints.get(param_name)
            if param_type and isinstance(param_type, type) and issubclass(param_type, BaseModel):
                return param_type

        # Multiple parameters → build a dynamic model preserving original types
        field_definitions: dict[str, Any] = {}

        for param_name, param in params.items():
            param_type = handler_hints.get(param_name)
            if param_type is None:
                continue

            if param.default is inspect.Parameter.empty:
                field_definitions[param_name] = (param_type, Field(...))
            else:
                field_definitions[param_name] = (param_type, Field(default=param.default))

        if not field_definitions:
            return None

        return create_model(name + "Input", **field_definitions)
    except (TypeError, ValueError, AttributeError) as e:
        logger.debug("Could not build args_schema from handler hints for '%s': %s", name, e)
        return None


def convert_mcp_to_langchain_tool(mcp_tool: Tool) -> BaseTool:
    """Convert an MCP tool definition to a LangChain tool.

    The tool's metadata keeps whether its calls require approval and the statuses the author reads, and the
    description of a tool whose calls require approval says so.
    """
    name = mcp_tool.name
    description = mcp_tool.description
    if mcp_tool.approval_required:
        description = f"{description}\n\n{CALL_APPROVAL_REQUIRED_DESCRIPTION}"
    handler = mcp_tool.handler
    input_schema = mcp_tool.input_schema

    logger.debug("Tool '%s' input schema: %s", name, json.dumps(input_schema, indent=2))

    handler_hints = get_handler_type_hints(handler)
    args_schema = build_args_schema_from_handler(name, handler, handler_hints) or json_schema_to_pydantic(
        name, input_schema
    )

    async def tool_func(**kwargs: Any) -> str:
        """Async wrapper for MCP tool handler.

        A handler's exception propagates: the chat agent's tool-call middleware turns it
        into the model-visible error and records the call as failed.
        """
        logger.debug("Tool '%s' received raw args: %s", name, kwargs)

        # Convert arguments to match handler's expected types
        converted_args = convert_args_to_handler_types(kwargs, handler_hints)
        logger.debug("Tool '%s' converted args: %s", name, converted_args)
        result = await handler(**converted_args)

        if isinstance(result, (dict, list)):
            return json.dumps(result, indent=2, default=str)
        if isinstance(result, BaseModel):
            return result.model_dump_json(indent=2)
        return str(result)

    def sync_tool_func(**kwargs: Any) -> str:
        """Sync wrapper for MCP tool handler."""
        try:
            logger.debug("Tool '%s' received raw args (sync): %s", name, kwargs)
            converted_args = convert_args_to_handler_types(kwargs, handler_hints)
            logger.debug("Tool '%s' converted args (sync): %s", name, converted_args)

            loop = asyncio.new_event_loop()
            try:
                result = loop.run_until_complete(handler(**converted_args))
            finally:
                loop.close()

            if isinstance(result, (dict, list)):
                return json.dumps(result, indent=2, default=str)
            if isinstance(result, BaseModel):
                return result.model_dump_json(indent=2)
            return str(result)
        except (ValidationError, ValueError, TypeError, RuntimeError) as e:
            logger.error("Error executing tool '%s': %s", name, e, exc_info=True)
            return TOOL_FAILED_UNEXPECTEDLY.format(name=name)

    # The handler is already audit-wrapped (a Tool wraps its handler when
    # it is built), so the tag tells the process-global LangChain audit callback
    # to skip these runs rather than record them a second time.
    return StructuredTool(
        name=name,
        description=description,
        func=sync_tool_func,
        coroutine=tool_func,
        args_schema=args_schema,
        tags=[AUDIT_AT_HANDLER_TAG],
        metadata={
            APPROVAL_REQUIRED_METADATA_KEY: mcp_tool.approval_required,
            STATUS_METADATA_KEY: mcp_tool.status,
            STATUS_AFTER_METADATA_KEY: mcp_tool.status_after,
            STATUS_AFTER_FAILURE_METADATA_KEY: mcp_tool.status_after_failure,
        },
    )


def convert_args_to_handler_types(args: dict[str, Any], handler_hints: dict[str, Any]) -> dict[str, Any]:
    """
    Convert arguments to match the handler's expected types.

    Handles:
    - Flattened single-model params: when the handler expects one Pydantic model
      (e.g. ``payload: CreateCourseArgs``) but the LLM sent flat kwargs matching
      the model's fields, all kwargs are bundled into the model.
    - JSON strings -> dict -> Pydantic model
    - dict -> Pydantic model
    - Already correct type -> pass through
    """
    # Single-Pydantic-param with flattened kwargs: the LLM sent the model's
    # fields directly (because args_schema was the model itself).
    if len(handler_hints) == 1:
        param_name, expected_type = next(iter(handler_hints.items()))
        is_pydantic = isinstance(expected_type, type) and issubclass(expected_type, BaseModel)
        if is_pydantic and param_name not in args:
            return {param_name: convert_to_pydantic(args, expected_type)}

    converted = {}

    for arg_name, arg_value in args.items():
        expected_type = handler_hints.get(arg_name)

        if expected_type is None:
            converted[arg_name] = arg_value
            continue

        is_pydantic = isinstance(expected_type, type) and issubclass(expected_type, BaseModel)
        if is_pydantic:
            converted[arg_name] = convert_to_pydantic(arg_value, expected_type)
        else:
            converted[arg_name] = arg_value

    return converted


def convert_to_pydantic(value: Any, model_class: type[BaseModel]) -> BaseModel:
    """
    Convert a value to a Pydantic model instance.

    Handles:
    - Already a model instance -> return as-is
    - dict -> create model from dict
    - JSON string -> parse and create model
    """
    # Already the correct type
    if isinstance(value, model_class):
        return value

    # It's a dict, create model directly
    if isinstance(value, dict):
        return model_class(**value)

    # It's a string, try to parse as JSON
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                return model_class(**parsed)
            else:
                raise ValueError(f"Expected dict after JSON parsing, got {type(parsed)}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse JSON string: {e}")

    # Unknown type
    raise ValueError(f"Cannot convert {type(value)} to {model_class.__name__}")


def json_schema_to_pydantic(model_name: str, json_schema: dict[str, Any]) -> type[BaseModel]:
    """Convert JSON Schema to a Pydantic model."""
    properties = json_schema.get("properties", {})
    required = json_schema.get("required", [])
    defs = json_schema.get("$defs", {})

    field_definitions: dict[str, Any] = {}

    for field_name, field_schema in properties.items():
        # Resolve $ref if present
        resolved_schema = resolve_ref(field_schema, defs)
        field_type = get_python_type(resolved_schema)
        field_description = resolved_schema.get("description", "")
        is_required = field_name in required

        if is_required:
            field_definitions[field_name] = (
                field_type,
                Field(..., description=field_description),
            )
        else:
            default_value = resolved_schema.get("default")
            field_definitions[field_name] = (
                field_type | None,
                Field(default=default_value, description=field_description),
            )

    return create_model(model_name + "Input", **field_definitions)


def resolve_ref(schema: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """Resolve a $ref in a schema."""
    if not isinstance(schema, dict):
        return schema

    if "$ref" in schema:
        ref_path = schema["$ref"]
        if ref_path.startswith("#/$defs/"):
            def_name = ref_path.split("/")[-1]
            if def_name in defs:
                resolved: dict[str, Any] = defs[def_name].copy()
                for key, value in schema.items():
                    if key != "$ref":
                        resolved[key] = value
                return resolved

    return schema


def get_python_type(json_schema: dict[str, Any]) -> type:
    """Map JSON Schema type to Python type."""
    json_type = json_schema.get("type", "string")

    if "anyOf" in json_schema:
        types = [t.get("type") for t in json_schema["anyOf"] if t.get("type") and t.get("type") != "null"]
        if types:
            json_type = types[0]

    type_map = {
        "string": str,
        "integer": int,
        "number": float,
        "boolean": bool,
        "array": list,
        "object": dict,
        "null": type(None),
    }
    return type_map.get(json_type, str)
