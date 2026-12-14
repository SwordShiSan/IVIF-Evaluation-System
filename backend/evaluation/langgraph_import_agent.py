"""Bounded LangGraph agent for inspecting native algorithm source packages."""
from __future__ import annotations

import ast
import json
import os
import re
import threading
from operator import add
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from langchain_core.exceptions import OutputParserException
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field, ValidationError

from .run_inputs import RunInputError, checked_path

MAX_TOOL_ROUNDS = 8
MAX_TOOL_CALLS = 20
MAX_SOURCE_CHARACTERS = 260_000
MAX_SOURCE_FILE_BYTES = 524_288
MAX_FILE_LIST_CHARACTERS = 12_000
MAX_SEARCH_CHARACTERS = 18_000
MAX_FILE_READ_CHARACTERS = 14_000
_REDACT = re.compile(
    r"(?i)(sk-[a-z0-9_-]{12,}|(?:api[_-]?key|password|secret)\s*[:=]\s*[^\s,;]+)"
)


class SourceEdit(BaseModel):
    path: str = Field(description="模型包内需要修改的源码相对路径")
    before: str = Field(description="原文件中唯一匹配的源码片段")
    after: str = Field(description="替换后的源码片段")


class ImportPlan(BaseModel):
    weight: str = Field(default="", description="主推理权重的包内相对路径")
    evidence: list[str] = Field(default_factory=list, description="入口、权重及推理行为的源码证据")
    dependencies: list[str] = Field(default_factory=list, description="适配器运行所需的额外依赖")
    adapter: str = Field(default="", description="实现 describe() 和 infer(request) 的 Python 源码")
    source_edits: list[SourceEdit] = Field(default_factory=list, description="必要的精确源码修复")
    questions: list[str] = Field(default_factory=list, description="只有用户才能回答的阻塞问题")


class ImportState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    rounds: int
    tool_calls: int
    tool_trace: Annotated[list[str], add]
    final_plan: dict


def _tracing_is_enabled() -> bool:
    truthy = {"1", "true", "yes", "on"}
    names = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")
    return any(os.getenv(name, "").strip().lower() in truthy for name in names)


def _safe_text(value: str) -> str:
    return _REDACT.sub("[redacted]", value)


class _Inspection:
    """Per-import source reader with serialized, bounded and deduplicated tools."""

    def __init__(self, project: Path, paths: list[str]):
        self.project = project
        self.paths = tuple(paths)
        self._budget = MAX_SOURCE_CHARACTERS
        self._used = 0
        self._cache: dict[str, str] = {}
        self._lock = threading.RLock()
        self._tools: list[BaseTool] = self._make_tools()

    @property
    def used_characters(self) -> int:
        with self._lock:
            return self._used

    def _bounded_call(self, name: str, args: dict, limit: int, function) -> str:
        key = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
        with self._lock:
            if key in self._cache:
                return "相同的工具请求已执行，请使用前文结果并继续。"
            try:
                output = _safe_text(str(function()))
            except (KeyError, TypeError, ValueError, OSError, SyntaxError):
                output = "无效工具参数或文件不可读。"
            output = output[:limit]
            remaining = max(0, self._budget - self._used)
            if remaining == 0:
                output = "源码读取预算已用完，请根据已有材料生成方案。"
            elif len(output) > remaining:
                marker = "\n[源码读取预算已用完]"
                output = (output[:max(0, remaining - len(marker))] + marker
                          if remaining > len(marker) else output[:remaining])
            self._used += min(len(output), remaining)
            self._cache[key] = output
            return output

    def _make_tools(self) -> list[BaseTool]:
        @tool("list_files")
        def list_files(query: str) -> str:
            """按不区分大小写的路径片段列出包内文件。query 可为空。"""
            if len(query) > 240:
                raise ValueError("query too long")
            return self._bounded_call(
                "list_files", {"query": query}, MAX_FILE_LIST_CHARACTERS,
                lambda: "\n".join(path for path in self.paths if query.lower() in path.lower()),
            )

        @tool("list_symbols")
        def list_symbols(path: str) -> str:
            """列出一个 Python 文件中的函数、异步函数和类及其行号。"""
            def read_symbols():
                source_path = self._readable(path, python_only=True)
                source = source_path.read_text(encoding="utf-8", errors="replace")
                return "\n".join(
                    f"{node.lineno}-{node.end_lineno} {node.name}"
                    for node in ast.walk(ast.parse(source))
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                )[:10_000]

            return self._bounded_call("list_symbols", {"path": path}, 10_000, read_symbols)

        @tool("read_file")
        def read_file(path: str, line: int) -> str:
            """读取包内文本文件从 line 开始的最多 120 行。"""
            def read_lines():
                if type(line) is not int or not 1 <= line <= 50_000:
                    raise ValueError("invalid line")
                source_path = self._readable(path)
                lines = source_path.read_text(encoding="utf-8", errors="replace").splitlines()
                return "\n".join(
                    f"{number}: {value}"
                    for number, value in enumerate(lines[line - 1:line + 119], line)
                )

            return self._bounded_call("read_file", {"path": path, "line": line},
                                      MAX_FILE_READ_CHARACTERS, read_lines)

        @tool("search_source")
        def search_source(terms: str) -> str:
            """在包内全部 Python 文件中搜索逗号分隔的短词或算子名。"""
            def search():
                lowered_terms = [item.strip().lower() for item in terms.split(",") if item.strip()]
                if not lowered_terms or len(terms) > 240:
                    raise ValueError("invalid search terms")
                rows = []
                for name in self.paths:
                    if Path(name).suffix.lower() != ".py":
                        continue
                    try:
                        source_path = self._readable(name, python_only=True)
                        source = source_path.read_text(encoding="utf-8", errors="replace")
                    except (ValueError, OSError):
                        continue
                    for line_number, line_text in enumerate(source.splitlines(), 1):
                        if any(term in line_text.lower() for term in lowered_terms):
                            rows.append(f"{name}:{line_number}: {line_text.strip()[:360]}")
                            if len(rows) >= 80:
                                return "\n".join(rows)
                return "\n".join(rows)

            return self._bounded_call("search_source", {"terms": terms}, MAX_SEARCH_CHARACTERS, search)

        return [list_files, list_symbols, read_file, search_source]

    def _readable(self, name: str, *, python_only: bool = False) -> Path:
        if name not in self.paths:
            raise ValueError("file not in package")
        path = checked_path(self.project, name)
        if path.suffix.lower() not in {".py", ".md", ".json", ".txt", ".yaml", ".yml", ".toml", ".cfg", ".ini"}:
            raise ValueError("not a text source")
        if python_only and path.suffix.lower() != ".py":
            raise ValueError("not Python source")
        if path.stat().st_size > MAX_SOURCE_FILE_BYTES:
            raise ValueError("source file too large")
        return path


def _json_plan(value) -> dict:
    if isinstance(value, ImportPlan):
        plan = value
    elif isinstance(value, AIMessage):
        content = value.content
        if not isinstance(content, str):
            raise ValueError("final response has no text")
        plan = ImportPlan.model_validate_json(content)
    elif isinstance(value, str):
        plan = ImportPlan.model_validate_json(value)
    elif isinstance(value, dict):
        plan = ImportPlan.model_validate(value)
    else:
        raise ValueError("final response has an unsupported type")
    return plan.model_dump()


def run_import_graph(project, messages, *, model=None, max_rounds=MAX_TOOL_ROUNDS,
                     max_tool_calls=MAX_TOOL_CALLS):
    """Inspect source with a bounded ReAct graph, then request a typed JSON plan."""
    if _tracing_is_enabled():
        raise RunInputError(
            "算法源码包含私有内容；请关闭 LANGSMITH_TRACING/LANGCHAIN_TRACING 后再导入"
        )
    project = Path(project).resolve()
    paths = sorted(path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_file())
    if not any(Path(path).suffix.lower() in {".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".bin"}
               for path in paths):
        raise RunInputError("未找到推理权重")
    if model is None:
        from .deepseek import chat_model
        model = chat_model()

    inspection = _Inspection(project, paths)
    bound_model = model.bind_tools(inspection._tools)
    structured_model = model.with_structured_output(ImportPlan, method="json_mode")
    provider = getattr(model, "model_name", None) or getattr(model, "model", None) or "deepseek"

    def inspect(state: ImportState):
        response = bound_model.invoke(state["messages"])
        if not isinstance(response, AIMessage):
            raise RunInputError("LangGraph 模型未返回有效的 assistant 消息")
        calls = response.tool_calls or []
        return {
            "messages": [response],
            "rounds": state["rounds"] + 1,
            "tool_calls": state["tool_calls"] + len(calls),
            "tool_trace": [str(call.get("name", "unknown"))[:80] for call in calls],
        }

    def route_after_inspection(state: ImportState):
        last = state["messages"][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        if not calls:
            return "finalize"
        if state["rounds"] >= max_rounds or state["tool_calls"] > max_tool_calls:
            return "close_pending_calls"
        return "tools"

    def close_pending_calls(state: ImportState):
        last = state["messages"][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        return {"messages": [ToolMessage(
            tool_call_id=call["id"],
            content="源码检索调用上限已达到。请仅依据已返回的证据生成最终 JSON。",
        ) for call in calls]}

    def finalize(state: ImportState):
        query = HumanMessage(content=(
            "源码检索阶段已结束。现在只返回符合约定字段的完整结构化 JSON 适配方案；"
            "如果证据不足且必须由用户决定，只填 questions。"
        ))
        errors = []
        for attempt in range(2):
            try:
                result = structured_model.invoke([*state["messages"], query])
            except (ValueError, ValidationError, OutputParserException) as error:
                errors.append(type(error).__name__)
                query = HumanMessage(content=(
                    "上次最终方案未通过 JSON 字段解析（"
                    + errors[-1]
                    + "）。请重新输出完整方案，adapter 为 Python 源码字符串，"
                    "source_edits 为 path/before/after 对象数组。"
                ))
                continue
            except Exception:
                # Network, authentication and provider failures must reach the
                # existing retry/error classifier unchanged.
                raise
            try:
                return {"final_plan": _json_plan(result)}
            except (ValueError, ValidationError, OutputParserException) as error:
                errors.append(type(error).__name__)
                query = HumanMessage(content=(
                    "上次最终方案未满足结构化 JSON 字段校验（"
                    + errors[-1]
                    + "）。请重新输出完整方案；adapter 必须是 Python 源码字符串，"
                    "source_edits 必须是 path/before/after 对象数组。"
                ))
        raise RunInputError("LangGraph 最终适配方案两次未通过结构化 JSON 校验")

    graph = StateGraph(ImportState)
    graph.add_node("inspect_source", inspect)
    graph.add_node("execute_source_tools", ToolNode(inspection._tools, handle_tool_errors=True))
    graph.add_node("close_pending_calls", close_pending_calls)
    graph.add_node("finalize_plan", finalize)
    graph.add_edge(START, "inspect_source")
    graph.add_conditional_edges("inspect_source", route_after_inspection, {
        "tools": "execute_source_tools",
        "close_pending_calls": "close_pending_calls",
        "finalize": "finalize_plan",
    })
    graph.add_edge("execute_source_tools", "inspect_source")
    graph.add_edge("close_pending_calls", "finalize_plan")
    graph.add_edge("finalize_plan", END)

    try:
        result = graph.compile().invoke(
            {"messages": messages, "rounds": 0, "tool_calls": 0, "tool_trace": [], "final_plan": {}},
            config={"recursion_limit": 2 * max_rounds + 8, "max_concurrency": 1},
        )
    finally:
        http_client = getattr(model, "http_client", None)
        if http_client is not None and hasattr(http_client, "close"):
            http_client.close()
    plan = result.get("final_plan")
    if not isinstance(plan, dict):
        raise RunInputError("LangGraph 未生成结构化算法方案")
    plan["_agent_tool_trace"] = result.get("tool_trace", [])
    plan["_agent_stats"] = {
        "graph_rounds": int(result.get("rounds", 0)),
        "tool_calls": int(result.get("tool_calls", 0)),
        "source_characters": inspection.used_characters,
        "tool_limits": {"rounds": max_rounds, "calls": max_tool_calls,
                        "source_characters": MAX_SOURCE_CHARACTERS},
    }
    return plan, str(provider)
