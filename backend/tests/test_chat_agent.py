import unittest
import sys
import threading
import types
import io
from unittest.mock import Mock
from unittest.mock import patch

from app.chat.ollama_tool_client import ToolCall
from app.chat.tool_executor import ToolExecutor
from app.chat.tool_registry import ResolvedTool
from app.chat.tool_router import select_tools
from app.chat.tool_runtime import ToolExecutionContext, ToolExecutionResult


def tool(name, schema=None, handler=None):
    return ResolvedTool(name, name, schema or {"type": "object", "properties": {}, "additionalProperties": False}, name, handler or (lambda *_: ToolExecutionResult(True, "ok")))


def import_chat_service():
    try:
        import dotenv  # noqa: F401
    except ImportError:
        sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda *_args, **_kwargs: None)
    from app.chat.service import ChatService
    return ChatService


class ChatAgentTests(unittest.TestCase):
    def test_domain_selection_and_compound_request(self):
        tools = [tool("create_list"), tool("create_list_item"), tool("search_recipes"), tool("create_event"), tool("get_saved_recipes"), tool("get_events")]
        self.assertEqual({item.name for item in select_tools("crie uma lista e busque receitas", tools)}, {"create_list", "search_recipes"})
        self.assertEqual({item.name for item in select_tools("create a list and add milk", tools)}, {"create_list", "create_list_item"})

    def test_routes_read_actions_by_explicit_domains(self):
        tools = [tool(name) for name in ("get_lists", "get_events", "search_recipes", "get_saved_recipes", "save_recipe")]
        self.assertEqual([t.name for t in select_tools("mostre minhas listas", tools)], ["get_lists"])
        self.assertEqual([t.name for t in select_tools("find recipes", tools)], ["search_recipes"])
        self.assertEqual([t.name for t in select_tools("quais eventos tenho?", tools)], ["get_events"])
        self.assertEqual([t.name for t in select_tools("minhas receitas favoritas", tools)], ["get_saved_recipes"])
        self.assertEqual([t.name for t in select_tools("suggest a dessert", tools)], ["search_recipes"])
        self.assertEqual(select_tools("faça algo para mim", tools), [])

    def test_distinguishes_create_update_delete_and_share(self):
        tools = [tool(name) for name in ("get_lists", "create_list", "update_list", "delete_list", "add_people_to_list")]
        self.assertEqual([t.name for t in select_tools("crie uma lista", tools)], ["create_list"])
        self.assertEqual([t.name for t in select_tools("rename a shopping list", tools)], ["update_list"])
        self.assertEqual([t.name for t in select_tools("delete my list", tools)], ["delete_list"])
        self.assertEqual([t.name for t in select_tools("compartilhe minha lista com @ana", tools)], ["add_people_to_list"])

    def test_routes_common_portuguese_list_and_recipe_intents(self):
        tools = [tool(name) for name in ("create_list", "create_list_item", "delete_list", "delete_list_item", "add_people_to_list", "save_recipe", "get_saved_recipes", "search_recipes")]
        cases = {
            "Crie uma lista chamada Mercado": "create_list",
            "Adicione arroz na lista Mercado": "create_list_item",
            "Coloque 2 kg de feijão na lista": "create_list_item",
            "Salve a receita de lasanha": "save_recipe",
            "Mostre minhas receitas salvas": "get_saved_recipes",
            "Me recomenda algo pro jantar": "search_recipes",
            "Busque sobremesas rápidas": "search_recipes",
            "Compartilhe a lista com @ana": "add_people_to_list",
            "Remova o arroz da lista": "delete_list_item",
            "Exclua a lista Mercado": "delete_list",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual([t.name for t in select_tools(message, tools)], [expected])

    def test_contextual_list_item_is_selected_after_list(self):
        tools = [tool(name) for name in ("create_list", "create_list_item", "search_recipes")]
        self.assertEqual([t.name for t in select_tools("Adicione leite nela", tools, last_domain="lists", last_entity_type="list")], ["create_list_item"])

    def test_does_not_cross_apply_actions_between_domains(self):
        tools = [tool(name) for name in ("create_list", "get_events", "create_event", "get_lists")]
        self.assertEqual({t.name for t in select_tools("crie uma lista e consulte eventos", tools)}, {"create_list", "get_events"})

    def test_contextual_pronoun_reuses_last_domain(self):
        tools = [tool("create_list"), tool("create_list_item"), tool("create_event"), tool("search_recipes")]
        self.assertEqual([item.name for item in select_tools("adicione leite nela", tools, last_domain="lists")], ["create_list_item"])

    def test_contextual_entity_type_narrows_followup_tools(self):
        tools = [tool(name) for name in ("delete_list", "delete_list_item", "update_list", "update_list_item", "get_events")]
        self.assertEqual([t.name for t in select_tools("remova isso", tools, last_domain="lists", last_entity_type="item")], ["delete_list_item"])
        self.assertEqual([t.name for t in select_tools("delete it", tools, last_domain="lists", last_entity_type="list")], ["delete_list"])

    def test_followup_uses_real_entity_id(self):
        ChatService = import_chat_service()
        service = object.__new__(ChatService)
        context = service._make_tool_context("create_list", {"type": "shopping_list", "list": {"id": 42, "name": "Groceries"}})
        call = service._apply_tool_context(ToolCall("1", "create_list_item", {"item_name": "milk"}), "add milk to it", context)
        self.assertEqual(call.arguments["list_id"], 42)

    def test_context_is_schema_and_domain_scoped(self):
        ChatService = import_chat_service()
        service = object.__new__(ChatService)
        list_context = {"domain": "lists", "entity_type": "list", "entity": {"id": 42}}
        search_tool = tool("search_recipes", {"type": "object", "properties": {"query": {"type": "string"}}})
        search = service._apply_tool_context(ToolCall("1", "search_recipes", {"query": "dinner"}), "search recipes and add rice to it", list_context, search_tool)
        self.assertEqual(search.arguments, {"query": "dinner"})
        item_tool = tool("create_list_item", {"type": "object", "properties": {"list_id": {"type": "integer"}, "item_name": {"type": "string"}}})
        item = service._apply_tool_context(ToolCall("2", "create_list_item", {"item_name": "rice", "list_id": 99}), "add rice to it", list_context, item_tool)
        self.assertEqual(item.arguments["list_id"], 99)
        event_context = {"domain": "events", "entity_type": "event", "entity": {"id": 9}}
        list_tool = tool("create_list_item", {"type": "object", "properties": {"list_id": {"type": "integer"}, "item_name": {"type": "string"}}})
        result = service._apply_tool_context(ToolCall("3", "create_list_item", {"item_name": "rice"}), "add rice to it", event_context, list_tool)
        self.assertNotIn("event_id", result.arguments)
        recipe_context = {"domain": "saved", "entity_type": "recipe", "entity": {"id": 17}}
        save_tool = tool("save_recipe", {"type": "object", "properties": {"recipe_id": {"type": "integer"}}})
        saved = service._apply_tool_context(ToolCall("4", "save_recipe", {}), "save it", recipe_context, save_tool)
        self.assertEqual(saved.arguments, {"recipe_id": 17})
        named = service._apply_tool_context(ToolCall("6", "save_recipe", {"recipe_name": "Lasagna"}), "save lasagna", recipe_context, save_tool)
        self.assertEqual(named.arguments, {"recipe_name": "Lasagna"})
        ambiguous = {"domain": "lists", "entity_type": "list", "entity": {}}
        unresolved = service._apply_tool_context(ToolCall("5", "create_list_item", {"item_name": "rice"}), "add rice to it", ambiguous, item_tool)
        self.assertEqual(unresolved.arguments, {"item_name": "rice"})
        self.assertEqual(service._make_tool_context("search_recipes", {"recipes": [{"id": 1}, {"id": 2}]})["entity"], {})

    def test_request_id_conflict_and_new_id_behavior(self):
        ChatService = import_chat_service()
        from app.chat.service import ChatServiceResult, IdempotencyConflict
        service = object.__new__(ChatService)
        service._session_lock_guard = threading.Lock()
        service._session_locks = {}
        service._idempotency_lock = threading.Lock()
        service._request_results = {}
        executions = []
        service._chat = lambda *_: executions.append(1) or ChatServiceResult("done", [], [])
        first = service.chat("s", 7, "  Create   list ", "same")
        self.assertEqual(service.chat("s", 7, "create list", "same"), first)
        with self.assertRaises(IdempotencyConflict):
            service.chat("s", 7, "delete list", "same")
        service.chat("s", 7, "create list", "new-id")
        self.assertEqual(len(executions), 2)

    def test_simple_greeting_does_not_send_tools(self):
        self.assertEqual(select_tools("Oi!", [tool("create_list")]), [])

    def test_invalid_arguments_never_reach_handler(self):
        invoked = []
        target = tool("create_list", {"type": "object", "properties": {"name": {"type": "string", "minLength": 1}}, "required": ["name"], "additionalProperties": False}, lambda *_: invoked.append(True) or ToolExecutionResult(True, "ok"))
        result = ToolExecutor().execute([ToolCall("1", "create_list", {"name": "", "extra": 1})], available_tools={"create_list": target}, context=ToolExecutionContext("s", 7))[0]
        self.assertFalse(result.success)
        self.assertEqual(invoked, [])

    def test_valid_arguments_execute(self):
        target = tool("create_list", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False})
        result = ToolExecutor().execute([ToolCall("1", "create_list", {"name": "Compras"})], available_tools={"create_list": target}, context=ToolExecutionContext("s", 7))[0]
        self.assertTrue(result.success)

    def test_authorization_failure_is_not_reported_as_success(self):
        target = tool("delete_list", handler=lambda *_: ToolExecutionResult(False, "Only the owner can delete this list.", error="forbidden"))
        result = ToolExecutor().execute([ToolCall("1", "delete_list", {})], available_tools={"delete_list": target}, context=ToolExecutionContext("s", 7))[0]
        self.assertFalse(result.success)
        self.assertIn("owner", result.message)

    def test_ollama_malformed_response_and_timeout_are_reported(self):
        from app.chat.ollama_tool_client import OllamaToolCallingClient

        client = OllamaToolCallingClient(base_url="http://ollama", default_model="llama3.2:3b", temperature=0.1)
        with patch("app.chat.ollama_tool_client.request.urlopen", return_value=io.BytesIO(b"{")):
            with self.assertRaisesRegex(RuntimeError, "malformed"):
                client.chat([])
        with patch("app.chat.ollama_tool_client.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                client.chat([])

    def test_simple_mutation_uses_one_inference_and_real_result(self):
        from app.chat.ollama_tool_client import ChatResult, ToolSpec
        ChatService = import_chat_service()
        from app.chat.session_cache import SessionConversationCache

        target = tool("create_list", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                      lambda *_: ToolExecutionResult(True, "Created list 'Groceries'.", {"type": "shopping_list", "list": {"id": 42, "name": "Groceries"}}))
        service = object.__new__(ChatService)
        service.session_cache = SessionConversationCache(ttl_seconds=60, max_messages=10)
        service.tool_executor = ToolExecutor()
        service._get_available_tools = lambda: [target]
        service._build_system_prompt = lambda *_: "system"
        service._build_tool_specs = lambda tools: [ToolSpec(name=tools[0].name, description="", parameters={})]
        service._build_tool_result_messages = lambda _: []
        service.client = Mock()
        service.client.chat.return_value = ChatResult("", [ToolCall("1", "create_list", {"name": "Groceries"})])
        result = service._chat("s", 7, "crie uma lista")
        self.assertEqual(service.client.chat.call_count, 1)
        self.assertLessEqual(service.client.chat.call_args.kwargs["temperature"], 0.2)
        self.assertEqual(result.content, "Created list 'Groceries'.")

    def test_dependent_compound_request_reuses_created_list_id(self):
        from app.chat.ollama_tool_client import ChatResult, ToolSpec
        ChatService = import_chat_service()
        from app.chat.session_cache import SessionConversationCache

        item_arguments = []
        list_tool = tool("create_list", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                         lambda *_: ToolExecutionResult(True, "Created list.", {"type": "shopping_list", "list": {"id": 42, "name": "Groceries"}}))
        item_tool = tool("create_list_item", {"type": "object", "properties": {"list_id": {"type": "integer"}, "item_name": {"type": "string"}}, "required": ["item_name"]},
                         lambda _context, args: item_arguments.append(args.copy()) or ToolExecutionResult(True, "Added milk."))
        service = object.__new__(ChatService)
        service.session_cache = SessionConversationCache(ttl_seconds=60, max_messages=10)
        service.tool_executor = ToolExecutor()
        service._get_available_tools = lambda: [list_tool, item_tool]
        service._build_system_prompt = lambda *_: "system"
        service._build_tool_specs = lambda tools: [ToolSpec(name=t.name, description="", parameters=t.parameters) for t in tools]
        service._build_tool_result_messages = lambda _: []
        service.client = Mock()
        service.client.chat.side_effect = [
            ChatResult("", [ToolCall("1", "create_list", {"name": "Groceries"})]),
            ChatResult("", [ToolCall("2", "create_list_item", {"item_name": "milk"})]),
        ]
        result = service._chat("s", 7, "create a list and add milk")
        self.assertEqual(service.client.chat.call_count, 2)
        self.assertEqual(item_arguments, [{"item_name": "milk", "list_id": 42}])
        self.assertEqual(len(result.executed_tool_calls), 2)

    def test_independent_compound_tools_run_without_context_leak(self):
        from app.chat.ollama_tool_client import ChatResult, ToolSpec
        ChatService = import_chat_service()
        from app.chat.session_cache import SessionConversationCache

        observed = []
        list_tool = tool("create_list", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                         lambda *_: ToolExecutionResult(True, "Created list.", {"type": "shopping_list", "list": {"id": 42, "name": "Market"}}))
        recipe_tool = tool("search_recipes", {"type": "object", "properties": {"query": {"type": "string"}}},
                           lambda _context, args: observed.append(args.copy()) or ToolExecutionResult(False, "Recipe search failed.", error="unavailable"))
        service = object.__new__(ChatService)
        service.session_cache = SessionConversationCache(ttl_seconds=60, max_messages=10)
        service.tool_executor = ToolExecutor()
        service._get_available_tools = lambda: [list_tool, recipe_tool]
        service._build_system_prompt = lambda *_: "system"
        service._build_tool_specs = lambda tools: [ToolSpec(name=t.name, description="", parameters=t.parameters) for t in tools]
        service._build_tool_result_messages = lambda _: []
        service.client = Mock()
        service.client.chat.return_value = ChatResult("", [ToolCall("1", "create_list", {"name": "Market"}), ToolCall("2", "search_recipes", {"query": "dinner"})])
        result = service._chat("s", 7, "Create a list and search recipes")
        self.assertEqual(service.client.chat.call_count, 1)
        self.assertEqual(observed, [{"query": "dinner"}])
        self.assertEqual(len(result.executed_tool_calls), 2)
        self.assertTrue(result.executed_tool_calls[0]["success"])
        self.assertFalse(result.executed_tool_calls[1]["success"])
        self.assertIn("Created list.", result.content)
        self.assertIn("Recipe search failed.", result.content)

    def test_text_claim_without_tool_call_is_not_success(self):
        from app.chat.ollama_tool_client import ChatResult, ToolSpec
        ChatService = import_chat_service()
        from app.chat.session_cache import SessionConversationCache

        service = object.__new__(ChatService)
        service.session_cache = SessionConversationCache(ttl_seconds=60, max_messages=10)
        service._get_available_tools = lambda: [tool("create_list")]
        service._build_system_prompt = lambda *_: "system"
        service._build_tool_specs = lambda _: [ToolSpec(name="create_list", description="", parameters={})]
        service.client = Mock()
        service.client.chat.return_value = ChatResult("Lista criada!", [])
        result = service._chat("s", 7, "crie uma lista")
        self.assertIn("esclarecer", result.content)
        self.assertEqual(result.executed_tool_calls, [])

    def test_repeated_request_id_returns_cached_result(self):
        ChatService = import_chat_service()
        from app.chat.service import ChatServiceResult

        service = object.__new__(ChatService)
        service._session_lock_guard = threading.Lock()
        service._session_locks = {}
        service._idempotency_lock = threading.Lock()
        service._request_results = {}
        executions = []
        service._chat = lambda *_: executions.append(1) or ChatServiceResult("done", [], [])
        first = service.chat("s", 7, "create list", "request-1")
        second = service.chat("s", 7, "create list", "request-1")
        self.assertEqual(first, second)
        self.assertEqual(len(executions), 1)

    def test_simultaneous_retry_executes_once(self):
        ChatService = import_chat_service()
        from app.chat.service import ChatServiceResult

        service = object.__new__(ChatService)
        service._session_lock_guard = threading.Lock()
        service._session_locks = {}
        service._idempotency_lock = threading.Lock()
        service._request_results = {}
        started, release = threading.Event(), threading.Event()
        executions = []

        def run_once(*_):
            executions.append(1)
            started.set()
            release.wait(timeout=1)
            return ChatServiceResult("done", [], [])

        service._chat = run_once
        results = []
        first = threading.Thread(target=lambda: results.append(service.chat("s", 7, "create list", "same-id")))
        second = threading.Thread(target=lambda: results.append(service.chat("s", 7, "create list", "same-id")))
        first.start()
        self.assertTrue(started.wait(timeout=1))
        second.start()
        release.set()
        first.join(timeout=1)
        second.join(timeout=1)
        self.assertEqual(len(executions), 1)
        self.assertEqual(results, [ChatServiceResult("done", [], [])] * 2)

    def test_equivalent_mutation_calls_execute_once(self):
        invoked = []
        target = tool("create_list", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                      lambda *_: invoked.append("created") or ToolExecutionResult(True, "Created"))
        results = ToolExecutor().execute(
            [ToolCall("1", "create_list", {"name": "Groceries"}), ToolCall("2", "create_list", {"name": "Groceries"})],
            available_tools={"create_list": target}, context=ToolExecutionContext("s", 7))
        self.assertEqual(invoked, ["created"])
        self.assertTrue(all(result.success for result in results))

if __name__ == "__main__":
    unittest.main()
