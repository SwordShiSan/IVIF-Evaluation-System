## Context

The importer already has generic prompts, three source-verified few-shot adapters, read-only inspection tools, an explicit source-read budget, and a five-attempt isolated adapter validation/repair loop. The current `ask_agent()` manually implements DeepSeek tool calls and the follow-up JSON request. The campus worker runs Python 3.10 with a dedicated CUDA environment. Its API key and endpoint remain managed through the existing project configuration.

## Goals / Non-Goals

**Goals:**

- Use LangGraph for algorithm-source inspection, tool routing, final plan generation, and observable per-attempt state.
- Preserve deterministic, read-only tool semantics, generic prompts, few-shot selection, error classification, and validation-before-registration.
- Keep runtime dependencies compatible with Python 3.10 and prevent source tracing to external LangSmith services.
- Verify DeepSeek import and the rest of the phase workflows after deployment.

**Non-Goals:**

- Do not alter the browser conversational-evaluation placeholder, public API, adapter ABI, metric definitions, training fairness policy, or task evaluators.
- Do not replace the existing direct DeepSeek JSON client used by result analysis in this change.
- Do not retry MTFusion tests while the user has paused that acceptance.

## Decisions

1. **Build the import agent with LangGraph primitives.** Use a small `StateGraph` with an inspection node, a `ToolNode`, conditional routing, and a JSON finalization node. This provides explicit state and loop bounds without adopting the newer top-level `langchain` agent package, whose current release requires Python 3.11. `create_react_agent` is not used because the project's final output, privacy and retry gates need a dedicated graph topology.
2. **Use a LangChain OpenAI-compatible model integration for DeepSeek.** Construct `ChatOpenAI` from the existing key file, model name, and compatible API endpoint. Give it an `httpx.Client(trust_env=False)` unless an explicit `IVIF_DEEPSEEK_PROXY` is configured; do not rely on inherited `HTTP_PROXY` or global OpenAI environment credentials.
3. **Keep tool capabilities narrow.** Expose only `list_files`, `list_symbols`, `read_file`, and `search_source`. Bind these to an immutable per-attempt source-inspection context that validates project-relative paths, caps source reads, deduplicates requests, redacts credential-like text, and records tool calls. The graph state stores messages, attempt metadata and final output; there is no persistent agent memory or checkpoint.
4. **Separate source inspection from plan finalization.** The agent loops through tool calls until it yields a non-tool message. A graph node then requests the plan with JSON response mode and passes it through the existing schema and adapter-entrypoint checks. If finalization is malformed, the existing bounded correction/attempt mechanism controls the next model invocation.
5. **Keep analysis and evaluation unchanged.** `deepseek.chat()` remains the existing direct JSON interface for AI analysis. The import path alone moves to LangGraph, keeping the scope and rollback small.
6. **Pin a Python 3.10-compatible dependency set.** Pin `langgraph`, `langchain-openai`, `langchain-core` (only when required for an explicit compatible range), and `httpx` to tested versions. Keep the agent lock separate from `requirements-core.txt`; inference containers consume core/model dependencies without installing LangGraph. Install and run the server suite under the actual Python 3.10 CUDA prefix before rollout; do not upgrade the CUDA/PyTorch stack.
7. **Disable external tracing for source data.** The import graph SHALL not register LangSmith tracing or callbacks. If tracing is explicitly enabled by environment, reject the import with a clear configuration error instead of sending private source material to an unapproved destination.

## Risks / Trade-offs

- [Model tool-call behavior differs from the current raw client] → Run contract tests with deterministic fake models and a real DeepSeek import before switching the server release.
- [LangGraph dependency constraints conflict with inference dependencies] → Resolve and install in an isolated Python 3.10 copy of the production prefix; pin a compatible set and leave Torch/CUDA packages untouched.
- [Graph recursion can make model calls unbounded] → Cap tool calls, graph recursion and total source-read characters; classify environment failures before the repair loop.
- [LangChain client may inherit environment proxies or tracing] → Construct an explicit non-trusting HTTP client and fail closed when LangSmith tracing is enabled.
- [A generated plan may be syntactically valid but behaviorally wrong] → Preserve the current isolated real-sample checks, exact metric coverage, task-output checks, and author-reference comparisons; graph completion never registers a model by itself.

## Migration Plan

1. Add pinned agent dependencies and graph tests, then run the backend suite and frontend production build.
2. Run tool-flow and schema tests with deterministic fake models, followed by real DeepSeek imports for AdaFusion and at least one non-MTFusion reference algorithm.
3. Run isolated adapter acceptance and analysis/evaluation regressions; record outcomes without registering failed candidates in production.
4. Publish an immutable campus release, restart web and worker only after preflight checks, and verify readiness, AI import, analysis, and evaluation pages through SSH tunnel.
5. Roll back by atomically restoring the prior release symlink; keep model packages, state, datasets, and existing dependency prefix unchanged.

## Open Questions

None. MTFusion remains explicitly deferred by the user's prior instruction.
