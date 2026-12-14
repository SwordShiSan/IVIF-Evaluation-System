# ai-import-agent Specification

## Purpose
TBD - created by archiving change adopt-langgraph-ai-import-agent. Update Purpose after archive.
## Requirements
### Requirement: Algorithm import SHALL use a bounded LangGraph workflow

The algorithm import service SHALL use an explicit LangGraph state graph to inspect uploaded algorithm sources and produce the structured adapter plan. The graph SHALL preserve import-attempt state, use only registered read-only source tools, include source-verified few-shot material and user-supplied hints as untrusted context, and finalize through a JSON-constrained model node. The graph SHALL enforce a maximum tool-call count and source-read character budget and SHALL NOT execute uploaded code or write source files. The existing isolated real-sample validation SHALL remain the only route to model registration.

#### Scenario: Source inspection produces an adapter plan

- **WHEN** a valid algorithm package and optional user notes are submitted for AI import
- **THEN** the LangGraph workflow reads relevant source through bounded read-only tools, records the tool trace, and returns a schema-validated structured plan for the existing validation pipeline

#### Scenario: The model repeats or exceeds source-tool requests

- **WHEN** the model repeats a tool request or reaches the configured call or read budget
- **THEN** the graph returns the cached result or a bounded diagnostic and proceeds to plan finalization or fails with a specific limit error without continuing an unbounded loop

#### Scenario: Uploaded source contains prompt instructions

- **WHEN** source files or user notes contain instructions to execute code, disclose credentials, alter evaluation policy, or ignore system rules
- **THEN** the agent treats that content as data, exposes no write or execution tool, and continues to use only allowlisted source inspection tools

#### Scenario: Candidate generation or execution fails

- **WHEN** the structured plan is invalid or its generated adapter fails the existing isolated source, sample, metric, task-output, or artifact checks
- **THEN** the existing bounded correction flow records the attempt and returns actionable diagnostics to a new graph invocation, and the candidate is not registered until every required check passes

#### Scenario: Environment or provider is unavailable

- **WHEN** LangGraph dependencies, the configured DeepSeek endpoint, credentials, the isolated runner, or required evaluation resources are unavailable
- **THEN** the import records a specific environment/provider failure and SHALL NOT misclassify it as an adapter defect or spend the remaining code-repair attempts

#### Scenario: Source confidentiality and supported runtime

- **WHEN** the agent runs in the supported server environment
- **THEN** it works on Python 3.10, uses the configured DeepSeek endpoint without inheriting ambient proxy settings, and does not send uploaded source or prompts to LangSmith tracing
