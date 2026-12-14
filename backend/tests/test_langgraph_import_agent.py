"""Deterministic contract tests for the source-inspection LangGraph."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.exceptions import OutputParserException

from evaluation.langgraph_import_agent import ImportPlan, run_import_graph
from evaluation.run_inputs import RunInputError


_PLAN = {
    "weight": "checkpoint.pth",
    "evidence": ["test.py:1 test entrypoint"],
    "dependencies": [],
    "adapter": "def describe(): return {}\ndef infer(request): return {'samples': []}\n",
    "source_edits": [],
    "questions": [],
}


class _StructuredResult:
    def __init__(self, rows):
        self.rows = rows
        self.messages = []

    def invoke(self, messages):
        self.messages.append(messages)
        value = self.rows.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class _FakeModel:
    model_name = "fake-deepseek"

    def __init__(self, replies, structured=None):
        self.replies = list(replies)
        self.structured = _StructuredResult(list(structured or [_PLAN]))
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    def with_structured_output(self, schema, *, method):
        assert schema is ImportPlan
        assert method == "json_mode"
        return self.structured

    def invoke(self, messages):
        self.replies_seen = getattr(self, "replies_seen", [])
        self.replies_seen.append(messages)
        return self.replies.pop(0)


def _tool_call(name, args, call_id="call-1"):
    return AIMessage(content="", tool_calls=[{
        "name": name,
        "args": args,
        "id": call_id,
        "type": "tool_call",
    }])


class LangGraphImportAgentTests(TestCase):
    def _project(self, folder):
        root = Path(folder)
        (root / "checkpoint.pth").write_bytes(b"weight")
        (root / "test.py").write_text("def test(): return 1\n", encoding="utf-8")
        return root

    def test_routes_source_tools_then_emits_typed_plan_and_trace(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([
                _tool_call("search_source", {"terms": "return 1"}),
                AIMessage(content="The source entry is verified."),
            ])
            plan, provider = run_import_graph(root, [HumanMessage(content="inspect")], model=model)

        self.assertEqual(plan["weight"], "checkpoint.pth")
        self.assertEqual(plan["_agent_tool_trace"], ["search_source"])
        self.assertEqual(plan["_agent_stats"]["graph_rounds"], 2)
        self.assertEqual(plan["_agent_stats"]["tool_calls"], 1)
        self.assertGreater(plan["_agent_stats"]["source_characters"], 0)
        self.assertEqual(provider, "fake-deepseek")
        messages = model.structured.messages[0]
        self.assertTrue(any(isinstance(message, ToolMessage) and "test.py:1" in message.content
                            for message in messages))

    def test_repeated_tool_calls_are_deduplicated_without_repeating_source_reads(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([
                _tool_call("search_source", {"terms": "return 1"}, "call-1"),
                _tool_call("search_source", {"terms": "return 1"}, "call-2"),
                AIMessage(content="done"),
            ])
            plan, _ = run_import_graph(root, [HumanMessage(content="inspect")], model=model)

        self.assertEqual(plan["_agent_tool_trace"], ["search_source", "search_source"])
        self.assertEqual(plan["_agent_stats"]["source_characters"], len("test.py:1: def test(): return 1"))
        tool_messages = [message for message in model.structured.messages[0]
                         if isinstance(message, ToolMessage)]
        self.assertIn("相同的工具请求已执行", tool_messages[-1].content)

    def test_tool_call_limit_closes_pending_calls_before_finalization(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([AIMessage(content="", tool_calls=[
                {"name": "search_source", "args": {"terms": "x"}, "id": "call-1", "type": "tool_call"},
                {"name": "read_file", "args": {"path": "test.py", "line": 1},
                 "id": "call-2", "type": "tool_call"},
            ])])
            plan, _ = run_import_graph(root, [HumanMessage(content="inspect")], model=model,
                                       max_tool_calls=1)

        self.assertEqual(plan["_agent_stats"]["tool_calls"], 2)
        self.assertEqual(plan["_agent_stats"]["source_characters"], 0)
        closed_calls = [message for message in model.structured.messages[0]
                        if isinstance(message, ToolMessage)]
        self.assertEqual(len(closed_calls), 2)
        self.assertTrue(all("调用上限" in message.content for message in closed_calls))

    def test_malformed_structured_output_retries_once_then_succeeds(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([AIMessage(content="done")], structured=["{", _PLAN])
            plan, _ = run_import_graph(root, [HumanMessage(content="inspect")], model=model)
        self.assertEqual(plan["weight"], "checkpoint.pth")
        self.assertEqual(len(model.structured.messages), 2)
        self.assertIn("重新输出完整方案", model.structured.messages[1][-1].content)

    def test_provider_error_is_not_hidden_as_a_schema_retry(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([AIMessage(content="done")], structured=[RuntimeError("HTTP 503")])
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                run_import_graph(root, [HumanMessage(content="inspect")], model=model)
        self.assertEqual(len(model.structured.messages), 1)

    def test_output_parser_exception_gets_one_bounded_schema_retry(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            model = _FakeModel([AIMessage(content="done")], structured=[
                OutputParserException("malformed JSON"), _PLAN,
            ])
            plan, _ = run_import_graph(root, [HumanMessage(content="inspect")], model=model)
        self.assertEqual(plan["weight"], "checkpoint.pth")
        self.assertEqual(len(model.structured.messages), 2)

    def test_deepseek_factory_uses_key_file_normalizes_endpoint_and_disables_env_proxy(self):
        from evaluation.deepseek import chat_model

        with TemporaryDirectory() as folder:
            key_file = Path(folder) / "deepseek.key"
            key_file.write_text("test-key", encoding="utf-8")
            values = {
                "IVIF_DEEPSEEK_KEY_FILE": str(key_file),
                "IVIF_DEEPSEEK_API_URL": "https://api.example.test/v1/chat/completions",
                "IVIF_DEEPSEEK_MODEL": "deepseek-test",
                "IVIF_DEEPSEEK_PROXY": "",
                "HTTP_PROXY": "http://127.0.0.1:9",
                "HTTPS_PROXY": "http://127.0.0.1:9",
            }
            with patch.dict(os.environ, values):
                with patch("httpx.Client") as client_factory:
                    with patch("langchain_openai.ChatOpenAI") as chat_factory:
                        model = chat_model()

        self.assertIs(model, chat_factory.return_value)
        client_factory.assert_called_once_with(trust_env=False, proxy=None, timeout=75.0)
        kwargs = chat_factory.call_args.kwargs
        self.assertEqual(kwargs["base_url"], "https://api.example.test/v1")
        self.assertEqual(kwargs["model"], "deepseek-test")
        self.assertEqual(kwargs["api_key"], "test-key")
        self.assertIs(kwargs["http_client"], client_factory.return_value)
        self.assertEqual(kwargs["extra_body"], {"thinking": {"type": "disabled"}})

    def test_source_characters_are_bounded_and_credentials_redacted(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            (root / "test.py").write_text('api_key = "sk-abcdef0123456789abcdef"\n' + "#" * 100,
                                          encoding="utf-8")
            model = _FakeModel([
                _tool_call("read_file", {"path": "test.py", "line": 1}),
                AIMessage(content="done"),
            ])
            with patch("evaluation.langgraph_import_agent.MAX_SOURCE_CHARACTERS", 40):
                plan, _ = run_import_graph(root, [HumanMessage(content="inspect")], model=model)
        self.assertLessEqual(plan["_agent_stats"]["source_characters"], 40)
        serialized = "\n".join(str(message.content) for message in model.structured.messages[0])
        self.assertNotIn("sk-abcdef0123456789abcdef", serialized)
        self.assertIn("[redacted]", serialized)

    def test_private_source_tracing_is_rejected(self):
        with TemporaryDirectory() as folder:
            root = self._project(folder)
            with patch.dict(os.environ, {"LANGSMITH_TRACING": "true"}):
                with self.assertRaisesRegex(RunInputError, "关闭 LANGSMITH_TRACING"):
                    run_import_graph(root, [HumanMessage(content="inspect")], model=_FakeModel([]))
