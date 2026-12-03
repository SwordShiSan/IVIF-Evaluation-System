# Recoverable evaluation runs and deployment

## Why

Long model and IQA evaluations can outlive a worker process. The current queue records only `RUNNING`, so an interrupted run is stranded and an overlapping worker can publish stale output. Operators also need a reproducible local deployment, safe backup/restore, and a supported route to use a remote GPU host that cannot run Docker.

## What changes

- Add leased, fenced worker attempts with heartbeats, deadlines, bounded retries, isolated output directories, and visible attempt diagnostics while preserving frozen run inputs and idempotency.
- Provide health endpoints, local Docker Compose CPU/CUDA profiles, and backup/restore commands for the SQLite database and immutable run artifacts.
- Add a documented remote GPU acceptance workflow that uses a project-local Conda environment when available, or a project-local venv fallback, and executes only the already-isolated model runner through Docker when available. A trusted single-user direct runner is opt-in for the owner-operated server and is never exposed to the web API.
- Verify representative CPU workflows across M3FD, FMB, MSRS, LLVIP, and DDL-12, then attempt the frozen GPU matrix on the authorized NAS path and report any access or resource blockers accurately.

## Non-goals

- No public internet deployment, multi-tenant model-code execution, crowd counting, new metrics, or new datasets.
- Do not place the SQLite WAL database on NFS or write outside the explicitly authorized remote project directory.
- Do not claim GPU acceptance for a run that did not complete and produce verified artifacts.

## Validation

- Exercise lease renewal, expiry recovery, stale-owner fencing, repeated crashes/deadlines, and backward-compatible reads.
- Run existing backend and frontend acceptance checks, restore a backup into an empty local state directory, and replay a real CPU sample matrix.
- On the selected remote GPU host, check write access only with a uniquely named probe under the authorized project directory, then create a scoped Conda/venv environment and run the feasible frozen CUDA acceptance cases.
- Validate this OpenSpec change before archive and synchronize the completed change with `origin/main`.
