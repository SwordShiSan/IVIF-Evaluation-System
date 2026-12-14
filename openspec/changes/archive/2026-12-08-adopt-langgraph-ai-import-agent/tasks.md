## 1. Dependency and graph integration

- [x] 1.1 Select and pin a LangGraph/LangChain OpenAI dependency set that installs in Python 3.10 without changing Torch/CUDA packages
- [x] 1.2 Add an explicit DeepSeek ChatOpenAI factory using the key-file configuration, endpoint normalization, explicit-proxy setting, and environment-proxy isolation
- [x] 1.3 Implement the LangGraph inspection/tools/finalization state graph with call, source-read, recursion, tracing, and diagnostic bounds
- [x] 1.4 Replace the hand-written import chat/tool loop with the LangGraph agent while retaining the existing plan schema and repair pipeline

## 2. Regression and integration coverage

- [x] 2.1 Add deterministic graph tests for read-only tools, repeated calls, malformed output, source budgets, redaction, and disabled tracing
- [x] 2.2 Verify repair-attempt behavior still separates code errors from provider and environment failures and blocks registration until full acceptance
- [x] 2.3 Run the full backend suite, Python compilation, and frontend production build in supported environments
- [x] 2.4 Verify existing single-run and multi-run analysis, training declarations, model import UI, and FMB evaluation workflows remain operational

## 3. Real acceptance and deployment

- [x] 3.1 Run a real DeepSeek LangGraph import and isolated adapter acceptance for AdaFusion on frozen samples; record tool trace and model/provider provenance
- [x] 3.2 Run a real DeepSeek import for ReCoNet or DeFusion and verify its adapter against the established source/reference path
- [x] 3.3 Deploy an immutable campus release and verify authenticated readiness, browser import/analysis/evaluation flows, and worker continuation
- [x] 3.4 Update validation records and strictly validate this OpenSpec change; keep MTFusion-specific acceptance explicitly deferred
