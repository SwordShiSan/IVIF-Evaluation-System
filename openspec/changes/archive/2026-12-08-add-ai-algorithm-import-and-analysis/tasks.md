## Implementation

- [x] 1. Checkpoint training declarations and comparison
- [x] 2. Implement AI model import and isolated sample validation
- [x] 2.1 Retry generated adapters up to five times, feeding test failures back to DeepSeek
- [x] 2.2 Require exact sample and metric coverage, valid fused artifacts, and all declared task contexts before registration
- [x] 2.3 Persist attempt reports and show live repair/validation progress in the import UI
- [x] 2.4 Cover failed first attempt, successful repair, partial metrics, and missing sample cases with regression tests
- [x] 3. Result analysis, Ours selection and export
- [x] 4. Close the agreed first-phase AI import and analysis scope with accepted evidence; record excluded work for later phases
  - [x] 4.1 Keep the system prompt algorithm-agnostic; combine optional user source guidance and structured training provenance in the user message
  - [x] 4.1.1 Use DeepSeek native tool calls as a bounded ReAct source-inspection loop; keep file access read-only and evidence-backed
  - [x] 4.1.2 Add feature-matched cross-algorithm few-shot examples to the user message, with source code overriding examples
  - [x] 4.1.3 Permit an explicit unknown training source for standalone runs while preserving comparison rejection
  - [x] 4.2 Record MTFusion-specific import repair and M3FD/FMB evaluation as deferred; no MTFusion run is claimed in this phase
  - [x] 4.3 Complete AdaFusion native evaluation paths and campus rollout (MTFusion remains explicitly deferred)
    - [x] 4.3.1 Add a public-API acceptance harness for AdaFusion import, smoke evaluation, cascade runs, and author-output comparison
    - [x] 4.3.2 Run DeepSeek imports for ReCoNet and a second non-MTFusion algorithm; validate passing adapters before adding them to the few-shot catalog (ReCoNet and DeFusion both passed real source checks; DeFusion was pixel-exact to its independent source reference)
    - [x] 4.3.3 Run the AdaFusion import, all frozen fusion/IQA scopes, cascade paths, and author-output comparison (cuda:7; five AI smoke ranges, 156 fusion/IQA rows; M3FD detection, FMB/MSRS SegFormer, LLVIP and both DDL-12 conditions; 10/10 author PNGs pixel-exact)
    - [x] 4.3.4 Publish the accepted AI workflow to the campus workbench and verify it in-browser (initial release `workbench-ai-import-2026-12-08-r1`, subsequently upgraded to `workbench-ai-import-langgraph-2026-12-08-r1`; authenticated readiness, import form, history, report visualizations/exports, and single-/multi-run analysis verified through the SSH tunnel)
    - [x] 4.3.5 Re-run the FMB `val` browser preflight for Pixel average samples `00043/00048` on CPU; confirm cascade/default-weight selection and 19 requested metrics
    - [x] 4.3.6 Complete matching Pixel average evaluation (`f6c72856130b48eba9768a81855baa9e`), compare it with AdaFusion on the same sample set, and verify persisted DeepSeek Ours analysis (`9ffa69cd19ec838418c50397212026d8ea1c6bbed538fa2529c1a07689eac2fe`); training provenance remains explicitly unverified for these historical runs
  - [x] 4.4 Preserve remaining acceptance and future-scope items below without representing them as completed functionality

## Follow-up backlog (outside this phase's accepted scope)

- Exercise a real browser ZIP upload through progress updates to successful model registration in an isolated state.
- Test best/latest weight selection with a package containing multiple plausible checkpoints; verify ambiguous cases request user input.
- Submit one controlled post-release job and verify the deployed Supervisor worker processes it; use isolated or disposable state.
- Implement the conversational evaluation interface and natural-language orchestration as a later capability.
- Resume MTFusion integration and native M3FD/FMB acceptance only when explicitly scheduled; current SAM-specific attempts are not accepted results.
