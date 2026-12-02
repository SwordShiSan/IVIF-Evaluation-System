## Context

Phases two through four published immutable snapshots and results into separate local state roots.

## Goals / Non-Goals

Unify review and submission for a local workbench. Scheduling and recovery belong to the next phase.

## Decisions

- Resolve history through named, operator-configured SQLite read-only sources. Submit only to the primary store.
- Derive evidence from frozen samples and digest-checked assets. Normalize existing result schemas without rewriting them.
- Compare one metric and condition at a time. Rank complete results within equal sample and protocol groups.
- Render HTML on the server and embed up to six selected samples. Use the same reading layer for page and report.
