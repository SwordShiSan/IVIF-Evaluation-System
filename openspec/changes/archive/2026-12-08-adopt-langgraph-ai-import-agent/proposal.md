## Why

Algorithm import currently performs tool calling and repair with a hand-written DeepSeek request loop. Its conversation state, tool budget, and final structured-generation step are spread across imperative code, making the workflow harder to extend and validate. A LangGraph workflow will make source inspection, bounded tool use, plan generation, and failure routing explicit while preserving the existing tested import contract.

## What Changes

- Replace the algorithm-import request loop with a LangGraph state graph backed by the existing DeepSeek-compatible endpoint.
- Keep source inspection tools read-only and bounded; retain source evidence, few-shot examples, user hints, structured training declarations, and the isolated real-sample acceptance gate.
- Generate the final adapter plan through the graph's JSON-constrained finalization node; preserve automatic repair only for candidate-code failures.
- Pin dependencies that work in the current Python 3.10 server environment, disable implicit proxy inheritance and reject external LangSmith tracing for uploaded source.
- Verify the existing AI analysis, evaluation, visualization, and export workflows remain operational after the agent migration. MTFusion-specific model acceptance stays paused.

## Capabilities

### New Capabilities

- `ai-import-agent`: LangGraph orchestration for source-grounded, bounded, structured algorithm-import analysis.

### Modified Capabilities

None. Existing import and evaluation behavior is retained; this change replaces internal orchestration and strengthens its explicit bounds.

## Impact

- `backend/evaluation/ai_import.py`, a new LangGraph agent module, DeepSeek model construction, backend dependency pins, and focused tests.
- No public API, run schema, generated model-package interface, training declaration, UI workflow, or evaluation protocol changes.
- Campus deployment uses a new immutable release and the existing Python 3.10 environment after dependency compatibility is verified.
