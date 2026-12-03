# Design

## Worker ownership and publication

Each accepted run retains its frozen preview. A worker claim atomically increments `attempt_count` and assigns a random fencing token, owner ID, start time, and lease expiry. Expired RUNNING rows are reclaimable until `max_attempts`; after that they are finalized as FAILED with a recovery reason. A heartbeat thread renews the lease while a worker attempt is active. Final updates require the current fencing token and attempt number.

Each attempt writes under a distinct `runs/<run-id>.attempt-<n>` staging path. Only the current lease owner may make that immutable attempt directory the run's published `output_directory`; downloads resolve the directory stored in the result. Existing records without this field continue to resolve to `runs/<run-id>`. A stale attempt can never overwrite a later attempt's artifacts. Unreferenced attempt directories are safe to prune with a dedicated maintenance operation after confirming the owning run no longer references them.

Inference remains in the existing network-disabled, read-only, resource-limited Docker model container. The worker supervisor owns retries and deadlines; model, IQA, metric, and CSV semantics do not change. Default lease and attempt limits are environment-configurable and included in run diagnostics.

## Deployment and backup

Compose serves the built Vue application and Flask API through one loopback-only web service and a separate single worker. CPU is the default profile; CUDA is an explicit overlay requiring NVIDIA Container Toolkit. Model runner containers do not receive API credentials, database, data-root write access, Docker socket, or network access. Readiness checks verify configured roots, SQLite access, and the selected runtime without performing model inference.

Backups use SQLite's online backup API rather than copying a live WAL database file. The backup bundle contains a consistent database snapshot, referenced run output directories, and SHA-256 inventory. Restore refuses to overwrite a non-empty destination, verifies the inventory, initializes the copied database, and confirms historical downloads remain readable.

## Remote GPU workflow

The remote acceptance script is scoped to a selected host, user, and project directory. It first reports GPU/driver/runtime availability and probes write/read/delete only in a unique child of the user-authorized directory. Where Conda is usable, an environment and package/cache directories are created under that root and activated explicitly; otherwise an isolated Python venv is created there. GPU-sensitive libraries use the repository's pinned CUDA/PyTorch versions and the matching SegFormer compatibility environment if one unified set cannot satisfy the legacy MMCV stack.

No remote service is bound to a public address. If an interactive report endpoint is available, it binds to loopback and is accessed only through SSH local forwarding. SQLite WAL remains on local disk; NAS stores frozen input/weight snapshots and immutable result bundles. A remote no-Docker fallback is an explicit owner-run CLI only and does not execute untrusted model packages through the Flask worker.

## Compatibility

- SQLite schema migration adds nullable/defaulted lease columns without rewriting prior records.
- Existing `runs/<run-id>` output directories and archived history remain readable.
- Status responses gain attempt and recovery fields without changing existing field names or CSV schemas.
- Default Conda is preferred on the remote host; a local-prefix venv is the documented fallback.
