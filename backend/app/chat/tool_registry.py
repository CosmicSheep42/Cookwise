from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.chat.documents.tool_config_repository import ToolDefinition
from app.chat.tool_runtime import ToolHandler


@dataclass(frozen=True)
class ResolvedTool:
    name: str
    description: str
    parameters: dict[str, Any]
    executor: str
    handler: ToolHandler


class ToolRegistry:
    def __init__(self) -> None:
        self._executors: dict[str, ToolHandler] = {}

    def register(self, executor_name: str, handler: ToolHandler) -> None:
        self._executors[executor_name] = handler

    def resolve(self, definition: ToolDefinition) -> ResolvedTool | None:
        handler = self._executors.get(definition.executor)
        if handler is None:
            return None
        return ResolvedTool(
            name=definition.name,
            description=definition.description,
            parameters=definition.parameters,
            executor=definition.executor,
            handler=handler,
        )

    def list_available(self, definitions: list[ToolDefinition]) -> list[ResolvedTool]:
        return [resolved_tool for definition in definitions if (resolved_tool := self.resolve(definition)) is not None]

    def validate_arguments(self, tool: ResolvedTool, arguments: Any) -> str | None:
        if not isinstance(arguments, dict):
            return "Tool arguments must be an object."
        schema = tool.parameters
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            return "Tool has an invalid argument schema."
        for field in schema.get("required", []):
            if isinstance(field, str) and field not in arguments:
                return f"Missing required argument '{field}'."
        if schema.get("additionalProperties") is False:
            unknown = next((field for field in arguments if field not in properties), None)
            if unknown is not None:
                return f"Unknown argument '{unknown}'."
        for field, value in arguments.items():
            spec = properties.get(field)
            if not isinstance(spec, dict):
                continue
            expected = spec.get("type")
            types = expected if isinstance(expected, list) else [expected]
            if expected and not any(self._matches_type(value, item) for item in types):
                return f"Argument '{field}' has an invalid type."
            if isinstance(value, str) and len(value) < spec.get("minLength", 0):
                return f"Argument '{field}' is too short."
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if value < spec.get("minimum", value) or value > spec.get("maximum", value):
                    return f"Argument '{field}' is outside the allowed range."
            if isinstance(value, list) and isinstance(spec.get("items"), dict):
                item_type = spec["items"].get("type")
                if item_type and any(not self._matches_type(item, item_type) for item in value):
                    return f"Argument '{field}' contains an invalid value."
        return None

    def _matches_type(self, value: Any, expected: Any) -> bool:
        return {
            "string": lambda: isinstance(value, str),
            "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
            "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": lambda: isinstance(value, bool),
            "object": lambda: isinstance(value, dict),
            "array": lambda: isinstance(value, list),
            "null": lambda: value is None,
        }.get(expected, lambda: True)()
