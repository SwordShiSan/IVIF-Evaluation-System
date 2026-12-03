## Why
Run the existing evaluation workbench on the validated CUDA host and provide access through the owner's campus SSH connection.

## What Changes
- Deploy the built Vue workbench, authenticated Flask service, and supervised GPU worker.
- Restore existing runs to node-local SQLite and restrict new runs to the staged samples.

## Impact
Supports owner-operated campus deployment with the existing API, metrics, and history formats.
