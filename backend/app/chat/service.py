from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
import time
from typing import Any

from app.chat.documents.prompt_repository import MasterPromptRepository
from app.chat.documents.tool_config_repository import ToolCallingConfigRepository
from app.chat.ollama_tool_client import OllamaToolCallingClient, ToolSpec
from app.chat.session_cache import SessionConversationCache
from app.chat.tool_executor import ToolExecutor
from app.chat.tool_registry import ResolvedTool, ToolRegistry
from app.chat.tool_runtime import ExecutedToolCall, ToolExecutionContext
from app.chat.tool_router import ACTION_WORDS, has_action_intent, infer_domain, select_tools
from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChatServiceResult:
    content: str
    tool_calls: list[dict[str, Any]]
    executed_tool_calls: list[dict[str, Any]]


class IdempotencyConflict(ValueError):
    pass


class ChatService:
    def __init__(
        self,
        *,
        assets_dir: Path,
        session_cache: SessionConversationCache | None = None,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        self.assets_dir = assets_dir
        self.master_prompt_repository = MasterPromptRepository(assets_dir / "master_prompt.json")
        self.tool_config_repository = ToolCallingConfigRepository(assets_dir / "tool_calling.json")
        self.client = OllamaToolCallingClient(
            base_url=settings.ollama_base_url,
            default_model=settings.generation_model,
            temperature=settings.generation_temperature,
            timeout_seconds=settings.inference_timeout_seconds,
        )
        self.session_cache = session_cache or SessionConversationCache(
            ttl_seconds=settings.chat_session_ttl_seconds,
            max_messages=settings.chat_session_message_limit,
        )
        if tool_registry is None:
            from app.chat.tooling import build_tool_registry

            tool_registry = build_tool_registry()
        self.tool_registry = tool_registry
        self.tool_executor = ToolExecutor()
        self._master_prompt: str | None = None
        self._tool_config = None
        self._session_lock_guard = threading.Lock()
        self._session_locks: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()
        self._idempotency_lock = threading.Lock()
        # Process-local only: restart loses entries; session locking makes timed-out to_thread work serialize with retries.
        self._request_results: dict[tuple[int, str, str], tuple[float, str, ChatServiceResult]] = {}

    def clear_session(self, session_id: str) -> None:
        self.session_cache.clear(session_id)
        with self._idempotency_lock:
            self._request_results = {key: entry for key, entry in self._request_results.items() if key[1] != session_id}

    def chat(self, session_id: str, user_id: int, user_message: str, request_id: str | None = None) -> ChatServiceResult:
        # The lock also makes a retried request wait for an in-flight execution to finish.
        with self._session_lock_guard:
            lock = self._session_locks.setdefault(session_id, threading.RLock())
        with lock:
            now = time.monotonic()
            key = (user_id, session_id, request_id) if request_id else None
            fingerprint = " ".join(user_message.casefold().split())
            with self._idempotency_lock:
                self._request_results = {key_: entry for key_, entry in self._request_results.items() if now - entry[0] < 900}
                if key and key in self._request_results:
                    _, original, result = self._request_results[key]
                    if original != fingerprint:
                        raise IdempotencyConflict("Request id was already used with different content.")
                    return result
            result = self._chat(session_id, user_id, user_message)
            if key:
                with self._idempotency_lock:
                    self._request_results[key] = (time.monotonic(), fingerprint, result)
            return result

    def _chat(self, session_id: str, user_id: int, user_message: str) -> ChatServiceResult:
        context = self.session_cache.get_tool_context(session_id)
        all_tools = self._get_available_tools()
        available_tools = select_tools(
            user_message, all_tools, last_domain=context.get("domain"),
            last_entity_type=context.get("entity_type"),
        )
        logger.info("Chat tool routing selected=%d total=%d", len(available_tools), len(all_tools))
        messages = [
            {"role": "system", "content": self._build_system_prompt(user_message, available_tools, context)},
            *self.session_cache.get_messages(session_id)[-4:],
            {"role": "user", "content": user_message},
        ]
        tool_specs = self._build_tool_specs(available_tools)
        tool_calling_available = bool(tool_specs) and settings.tool_calling_enabled
        tool_calls: list[dict[str, Any]] = []
        executed_tool_calls: list[dict[str, Any]] = []

        if tool_calling_available:
            execution_context = ToolExecutionContext(session_id=session_id, user_id=user_id)
            available_tools_by_name = {tool.name: tool for tool in available_tools}

            # Additional rounds are only for dependent steps in a compound request.
            compound = self._is_compound_request(user_message)
            allow_repeated = bool(re.search(r"\b(twice|two times|two lists|duas vezes|duas listas|again|de novo|repita)\b", user_message.casefold()))
            max_rounds = min(2, max(1, settings.tool_calling_max_rounds)) if compound else 1
            seen_calls: set[tuple[str, str]] = set()
            inference_count = 0
            for round_index in range(max_rounds):
                inference_started = perf_counter()
                inference_count += 1
                try:
                    raw_result = self.client.chat(
                        messages,
                        tools=tool_specs,
                        model=settings.tool_calling_model,
                        temperature=settings.tool_calling_temperature,
                    )
                except Exception as exc:
                    logger.warning("Chat model inference failed count=%d error_type=%s", inference_count, type(exc).__name__)
                    if executed_tool_calls:
                        content = self._summarize_tool_calls(executed_tool_calls)
                        self.session_cache.append_exchange(session_id, user_message, content)
                        return ChatServiceResult(content, tool_calls, executed_tool_calls)
                    raise
                logger.info("Chat model inference completed count=%d duration_ms=%.0f tool_calls=%d", inference_count, (perf_counter() - inference_started) * 1000, len(raw_result.tool_calls))
                if not raw_result.tool_calls:
                    content = (
                        self._summarize_tool_calls(executed_tool_calls)
                        if executed_tool_calls
                        else self._no_tool_call_response(user_message, raw_result.content)
                    )
                    self.session_cache.append_exchange(session_id, user_message, content)
                    return ChatServiceResult(
                        content=content,
                        tool_calls=tool_calls,
                        executed_tool_calls=executed_tool_calls,
                    )

                messages.append(self._build_assistant_tool_call_message(raw_result.content, raw_result.tool_calls))

                unique_tool_calls = []
                for call in raw_result.tool_calls:
                    call = self._apply_tool_context(call, user_message, context, available_tools_by_name.get(call.name))
                    fingerprint = (call.name, json.dumps(call.arguments, sort_keys=True, ensure_ascii=True))
                    if allow_repeated or fingerprint not in seen_calls:
                        seen_calls.add(fingerprint)
                        unique_tool_calls.append(call)
                if len(executed_tool_calls) + len(unique_tool_calls) > 6:
                    unique_tool_calls = unique_tool_calls[: max(0, 6 - len(executed_tool_calls))]
                tool_calls.extend(self._serialize_tool_calls(unique_tool_calls))
                current_executions = self.tool_executor.execute(
                    unique_tool_calls,
                    available_tools=available_tools_by_name,
                    context=execution_context,
                    deduplicate=not allow_repeated,
                )
                executed_tool_calls.extend(
                    [executed_call.to_payload() for executed_call in current_executions]
                )
                for call in current_executions:
                    if call.success:
                        context = self._make_tool_context(call.name, call.data)
                        self.session_cache.set_tool_context(session_id, context)
                messages.extend(self._build_tool_result_messages(current_executions))
                if not compound or len(current_executions) != 1 or not all(call.success for call in current_executions):
                    content = self._summarize_tool_calls(executed_tool_calls)
                    self.session_cache.append_exchange(session_id, user_message, content)
                    return ChatServiceResult(content, tool_calls, executed_tool_calls)

            content = self._summarize_tool_calls(executed_tool_calls)
            self.session_cache.append_exchange(session_id, user_message, content)
            return ChatServiceResult(
                content=content,
                tool_calls=tool_calls,
                executed_tool_calls=executed_tool_calls,
            )

        inference_started = perf_counter()
        raw_result = self.client.chat(
            messages,
            tools=None,
            model=settings.generation_model,
        )
        logger.info("Chat text inference completed count=1 duration_ms=%.0f", (perf_counter() - inference_started) * 1000)
        content = self._no_tool_call_response(user_message, raw_result.content)
        self.session_cache.append_exchange(session_id, user_message, content)
        return ChatServiceResult(
            content=content,
            tool_calls=[],
            executed_tool_calls=[],
        )

    def _is_compound_request(self, message: str) -> bool:
        clauses = re.split(r"\s+(?:e|and|then|depois|also|também)\s+|[,;]", message.casefold())
        return sum(any(re.search(pattern, clause) for pattern in ACTION_WORDS.values()) for clause in clauses) > 1

    def _no_tool_call_response(self, message: str, model_text: str) -> str:
        if has_action_intent(message):
            return "Não consegui identificar os detalhes necessários para executar essa ação. Pode esclarecer?"
        return model_text or "Não consegui gerar uma resposta agora."

    def _build_system_prompt(self, user_message: str, available_tools: list[ResolvedTool], context: dict[str, Any]) -> str:
        master_prompt = self._get_master_prompt()
        tool_config = self._get_tool_config()
        if not settings.tool_calling_enabled:
            return master_prompt

        available_tool_names = ", ".join(tool.name for tool in available_tools) or "No callable tools are active."
        retrieval_guidance = (
            "Call tools for Cookwise actions or application data. For pronouns, use the compact previous entity context if it matches. "
            f"Currently available tools: {available_tool_names}."
            + (f" Previous entity context: {json.dumps(context, ensure_ascii=True)[:700]}." if context else "")
        )

        return tool_config.system_prompt_template.format(
            master_prompt=master_prompt,
            user_question="",
            current_context="No external retrieval context is injected in this mode.",
            retrieval_guidance=retrieval_guidance,
        )

    def _make_tool_context(self, name: str, data: dict[str, Any]) -> dict[str, Any]:
        # Keep only the selected entity identifiers and names; never retain full tool results.
        entity_key = next((key for key in ("list", "item", "event", "recipe") if isinstance(data.get(key), dict)), None)
        entity = data.get(entity_key) if entity_key else None
        if entity is None:
            for value in data.values():
                if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict) and "id" in value[0]:
                    entity = value[0]
                    entity_key = {"lists": "list", "events": "event", "recipes": "recipe"}.get(infer_domain(name))
                    break
        if entity is None and isinstance(data.get("recipe_id"), int):
            entity_key = "recipe"
            entity = {"id": data["recipe_id"], "name": data.get("recipe_name")}
        return {
            "domain": infer_domain(name),
            "tool": name,
            "entity_type": entity_key,
            "entity": {key: entity[key] for key in ("id", "name", "list_id", "item_id", "event_id", "recipe_id") if key in entity} if entity else {},
        }

    def _apply_tool_context(self, call: Any, message: str, context: dict[str, Any], target_tool: ResolvedTool | None = None) -> Any:
        has_reference = re.search(r"\b(it|this|that|there|her|him|ela|ele|isso|essa|esse|nela|nele|dela|dele|nesta|nessa)\b", message.casefold())
        compound_dependency = self._is_compound_request(message) and (
            context.get("domain") == "lists" and call.name == "create_list_item"
            or context.get("domain") == "events" and call.name == "add_lists_to_event"
        )
        if not context or (not has_reference and not compound_dependency):
            return call
        source_domain = context.get("domain")
        target_domain = infer_domain(call.name)
        if source_domain == "lists" and target_domain != "lists" or source_domain == "events" and target_domain != "events" or source_domain in {"recipes", "saved"} and target_domain not in {"recipes", "saved"}:
            return call
        entity = context.get("entity") or {}
        arguments = dict(call.arguments)
        allowed = set((target_tool.parameters.get("properties") or {}).keys()) if target_tool else set()
        if source_domain == "lists":
            if context.get("entity_type") == "item" and call.name in {"update_list_item", "delete_list_item"} and (not target_tool or "item_id" in allowed):
                arguments.setdefault("item_id", entity.get("id"))
            if call.name in {"create_list_item", "update_list_item", "delete_list_item", "add_recipe_to_list", "remove_recipe_from_list", "add_people_to_list"} and not arguments.get("list_name") and (not target_tool or "list_id" in allowed):
                arguments.setdefault("list_id", entity.get("list_id") or (entity.get("id") if context.get("entity_type") in {"list", "lists"} else None))
        elif source_domain == "events":
            if not target_tool or "event_id" in allowed:
                arguments.setdefault("event_id", entity.get("id"))
        elif source_domain in {"recipes", "saved"}:
            if not arguments.get("recipe_name") and (not target_tool or "recipe_id" in allowed):
                arguments.setdefault("recipe_id", entity.get("id"))
        return replace(call, arguments={key: value for key, value in arguments.items() if value is not None})

    def _summarize_tool_calls(self, calls: list[dict[str, Any]]) -> str:
        if not calls:
            return "I couldn't complete the requested action."
        messages = []
        for call in calls:
            message = call.get("message") or ("Done." if call.get("success") else "I couldn't complete that step.")
            messages.append(str(message))
        return " ".join(messages)

    def _build_tool_specs(self, available_tools: list[ResolvedTool]) -> list[ToolSpec]:
        if not settings.tool_calling_enabled:
            return []

        tool_specs: list[ToolSpec] = []
        for configured_tool in available_tools:
            tool_specs.append(
                ToolSpec(
                    name=configured_tool.name,
                    description=configured_tool.description,
                    parameters=configured_tool.parameters,
                )
            )
        return tool_specs

    def _get_master_prompt(self) -> str:
        if self._master_prompt is None:
            self._master_prompt = self.master_prompt_repository.load()
        return self._master_prompt

    def _get_available_tools(self) -> list[ResolvedTool]:
        config = self._get_tool_config()
        return self.tool_registry.list_available(config.tools)

    def _get_tool_config(self):
        if self._tool_config is None:
            self._tool_config = self.tool_config_repository.load()
        return self._tool_config

    def _serialize_tool_calls(self, tool_calls: list[Any]) -> list[dict[str, Any]]:
        return [
            {
                "id": tool_call.id,
                "name": tool_call.name,
                "arguments": tool_call.arguments,
            }
            for tool_call in tool_calls
        ]

    def _build_assistant_tool_call_message(self, content: str, tool_calls: list[Any]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": content or "",
            "tool_calls": [
                {
                    "id": tool_call.id,
                    "function": {
                        "name": tool_call.name,
                        "arguments": tool_call.arguments,
                    },
                }
                for tool_call in tool_calls
            ],
        }

    def _build_tool_result_messages(self, executed_calls: list[ExecutedToolCall]) -> list[dict[str, Any]]:
        messages = []
        for call in executed_calls:
            result = {"success": call.success, "message": call.message, "data": call.data, "error": call.error}
            content = json.dumps({"tool_call_id": call.id, "result": result}, ensure_ascii=True)
            if len(content) > 6000:
                result["data"] = {"truncated": True, "hint": "Repeat a narrower lookup to inspect details."}
                content = json.dumps({"tool_call_id": call.id, "result": result}, ensure_ascii=True)
            messages.append({"role": "tool", "name": call.name, "content": content})
        return messages
