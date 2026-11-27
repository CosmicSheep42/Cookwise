from __future__ import annotations

import logging
import json
from time import perf_counter

from app.chat.ollama_tool_client import ToolCall
from app.chat.tool_registry import ResolvedTool
from app.chat.tool_runtime import ExecutedToolCall, ToolExecutionContext, ToolExecutionResult

logger = logging.getLogger(__name__)


class ToolExecutor:
    def execute(
        self,
        tool_calls: list[ToolCall],
        *,
        available_tools: dict[str, ResolvedTool],
        context: ToolExecutionContext,
        deduplicate: bool = True,
    ) -> list[ExecutedToolCall]:
        executed_calls: list[ExecutedToolCall] = []
        results_by_arguments: dict[tuple[str, str], ExecutedToolCall] = {}
        for tool_call in tool_calls:
            fingerprint = (tool_call.name, json.dumps(tool_call.arguments, sort_keys=True, ensure_ascii=True))
            if deduplicate and fingerprint in results_by_arguments:
                previous = results_by_arguments[fingerprint]
                executed_calls.append(ExecutedToolCall(
                    id=tool_call.id, name=tool_call.name, arguments=tool_call.arguments,
                    success=previous.success,
                    message="Equivalent operation already handled in this request.",
                    data=previous.data, error=previous.error,
                ))
                continue
            resolved_tool = available_tools.get(tool_call.name)
            if resolved_tool is None:
                executed_calls.append(
                    ExecutedToolCall(
                        id=tool_call.id,
                        name=tool_call.name,
                        arguments=tool_call.arguments,
                        success=False,
                        message="The requested tool is not available.",
                        error=f"Unknown tool '{tool_call.name}'.",
                    )
                )
                if deduplicate:
                    results_by_arguments[fingerprint] = executed_calls[-1]
                continue

            validation_error = self._validate(resolved_tool, tool_call.arguments)
            if validation_error:
                logger.warning("Chat tool validation rejected tool=%s reason=%s", tool_call.name, validation_error)
                executed_calls.append(ExecutedToolCall(
                    id=tool_call.id, name=tool_call.name, arguments=tool_call.arguments,
                    success=False, message="I need valid details before I can do that.", error=validation_error,
                ))
                if deduplicate:
                    results_by_arguments[fingerprint] = executed_calls[-1]
                continue

            try:
                started = perf_counter()
                result = resolved_tool.handler(context, tool_call.arguments)
                logger.info("Chat tool completed tool=%s success=%s duration_ms=%.0f", tool_call.name, result.success, (perf_counter() - started) * 1000)
            except Exception as exc:
                logger.error("Chat tool failed tool=%s error_type=%s", tool_call.name, type(exc).__name__)
                result = ToolExecutionResult(
                    success=False,
                    message="The tool execution failed.",
                    error="Unexpected tool execution error.",
                )

            executed_calls.append(
                ExecutedToolCall(
                    id=tool_call.id,
                    name=tool_call.name,
                    arguments=tool_call.arguments,
                    success=result.success,
                    message=result.message,
                    data=result.data,
                    error=result.error,
                )
            )
            if deduplicate:
                results_by_arguments[fingerprint] = executed_calls[-1]

        return executed_calls

    def _validate(self, tool: ResolvedTool, arguments: dict) -> str | None:
        # Schemas are already the source of truth for Ollama; reuse them at the execution boundary.
        from app.chat.tool_registry import ToolRegistry
        return ToolRegistry().validate_arguments(tool, arguments)
