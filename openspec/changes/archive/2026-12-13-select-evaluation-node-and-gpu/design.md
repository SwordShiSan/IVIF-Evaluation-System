## Context

The workbench currently runs on 10358 at loopback port 18080. Its Flask API and one worker use a SQLite database and select CUDA devices from that host only. The three servers share the authorized NAS assets. The deployment must not depend on Conda, system-disk runtime files, or server-to-server application traffic.

## Goals / Non-Goals

**Goals:** Direct browser-to-node routing, fresh GPU recommendations, per-node durable queues, queued cancellation, retained 10358 history, and consistent shared assets.

**Non-Goals:** A central distributed scheduler, node agents, SSH tunnels between servers, splitting one evaluation across nodes, or automatic migration of an accepted job.

## Decisions

- Run the same backend release and shared NAS Python environment on each node. 10358 remains the workbench entry point; each node has its own API, worker, state database, and runtime subdirectories.
- Let the browser poll the three loopback APIs through local SSH forwards and submit directly to the selected API. Use exact CORS origins plus short-lived HMAC node tokens issued by the authenticated workbench. No node makes requests to another node.
- Keep each submitted run pinned to one node and one CUDA device. Frontend recommendations use fresh per-GPU telemetry and node queue counts; the target API and worker recheck availability. Start one worker slot per healthy GPU, allowing one active run per GPU. An optional deployment cap can reduce slots if host CPU or NAS load requires it.
- Persist a node identity and GPU UUID with each run. Keep per-node run databases separate on NAS, use SQLite DELETE journal mode there, and require actual cross-process lock and recovery tests before cutover.
- Seed each node with the same published model/dataset catalog snapshot. Catalog mutations are broadcast directly by the browser and each target node acknowledges the digest before it is eligible for that release.
- Use a self-contained Python 3.10 runtime installed under the authorized NAS project path with the existing resolved dependency locks; do not use Conda. Set caches and temporary paths explicitly to NAS subdirectories.
- Route only trusted model packages to nodes whose sandbox capability allows them. Match PyTorch logical CUDA devices to physical GPUs by UUID, mark 10354 physical GPU 7 unavailable from its observed driver failure, and probe each remaining card independently.

## Risks / Trade-offs

- [NAS locking differs by mount] → Test concurrent API/worker writes and crash recovery on every node before switching state; keep independent per-node databases and DELETE journal mode.
- [Browser token or origin misconfiguration] → Use short expirations, node audience claims, constant-time HMAC validation, exact allowlisted origins, and loopback listeners.
- [Telemetry changes between polling and submission] → Revalidate on the destination API and immediately before a worker claims a GPU; retain the job in its chosen node queue.
- [Portable Python or CUDA package incompatibility] → Validate the identical interpreter and locked packages on all three hosts, then probe GPUs individually and filter unsupported capabilities.
- [Catalog fanout partially fails] → Mark the affected node/version unsynchronized and route around it until explicit resynchronization.

## Migration Plan

1. Install the shared runtime and create per-node NAS state/log/cache directories.
2. Back up the current 10358 database and run outputs, copy to NAS, verify integrity, hashes, lock behavior, and restore into a clean directory.
3. Seed node catalog metadata, deploy identical code, and start node services on loopback (10358:18080, 10343:18080, 10354:18081).
4. Start three local SSH forwards (18080, 18081, 18082), verify health/auth/CORS, then switch the UI to node discovery.
5. If migration or runtime checks fail, stop the new services and restore the previous 10358 state and release; do not delete the old copy until acceptance passes.

## Open Questions

None. Node labels, ports, storage root, concurrency default, and capability exclusions are fixed by this change's rollout configuration.
