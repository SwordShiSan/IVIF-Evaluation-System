## Why

Published evaluation runs need a browser workflow for submission, review, comparison and offline reporting.

## What Changes

- Add a Vue workbench over the existing Flask execution API.
- Read historical run stores alongside the writable primary store.
- Publish structured review, evidence, comparison and export endpoints.

## Capabilities

### New Capabilities

- `evaluation-workbench`: Submit evaluations and review or export published results.

### Modified Capabilities

## Impact

Adds frontend build tooling and read APIs. Reuses existing run snapshots, CSV and SQLite records.
