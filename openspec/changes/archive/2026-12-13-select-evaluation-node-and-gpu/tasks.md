## 1. OpenSpec and node configuration

- [x] 1.1 Define fixed node IDs, API ports, CORS origins, token configuration, and NAS runtime layout.
- [x] 1.2 Add node capability and GPU-inventory serialization with per-device failure handling.

## 2. Node APIs and durable runs

- [x] 2.1 Add short-lived node-scoped browser tokens, exact-origin CORS, and direct node API configuration.
- [x] 2.2 Recheck selected node/GPU capability during preview, submission, and worker start; record host and GPU UUID.
- [x] 2.3 Add one worker slot per healthy GPU and prevent same-GPU overlapping claims.
- [x] 2.4 Add queued-run cancellation and preserve node-local run ownership in result APIs.
- [x] 2.5 Add catalog metadata export/synchronization and gate routing on acknowledged catalog digests.

## 3. Workbench routing and visibility

- [x] 3.1 Add node/GPU recommendation, manual node/GPU choice, explicit CPU choice, telemetry freshness, and per-node queue display.
- [x] 3.2 Route preview, submit, cancel, history detail, evidence, and CSV requests to the owning node.
- [x] 3.3 Add cross-node protocol checks for result comparison and display hardware provenance.

## 4. NAS runtime and deployment

- [x] 4.1 Build the non-Conda shared Python runtime under NAS and configure all service caches/temp/log paths there.
- [x] 4.2 Back up, migrate, and verify 10358 state; create and seed node-local databases under NAS.
- [x] 4.3 Add per-node start/stop/status/log scripts and a Windows SSH tunnel launcher using the fixed ports.
- [x] 4.4 Deploy to 10358, 10343, and 10354; probe isolation and each GPU, excluding failed capabilities.

## 5. Verification and rollout

- [x] 5.1 Add API, SQLite lock/cancel, token/CORS, GPU inventory, and frontend routing tests.
- [x] 5.2 Run frontend build and backend regression suite; fix regressions introduced by this change.
- [x] 5.3 Run cross-node GPU smoke evaluations, queued cancellation, result viewing/export, and catalog sync checks.
- [x] 5.4 Validate and archive the OpenSpec change after acceptance; document any host capability exclusions.
