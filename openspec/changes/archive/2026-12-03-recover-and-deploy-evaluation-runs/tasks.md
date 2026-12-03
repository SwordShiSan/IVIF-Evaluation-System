## 1. Recoverable worker attempts

- [x] 1.1 Add backwards-compatible SQLite migration for attempt, owner, fencing token, lease, and terminal reason fields.
- [x] 1.2 Implement atomic claims for queued/expired runs, lease renewal, max-attempt finalization, and token-fenced publication.
- [x] 1.3 Isolate attempt output directories and retain compatibility with existing report/download lookup.
- [x] 1.4 Add worker heartbeat, attempt timeout, and safe handling of stale worker completion.
- [x] 1.5 Expose attempt count, owner state, and last recovery reason in run status.
- [x] 1.6 Cover recovery, fencing, retry exhaustion, legacy database migration, and duplicate submission behavior.

## 2. Deployment and operations

- [x] 2.1 Add health live/ready endpoints and correct Compose health dependencies.
- [x] 2.2 Add local CPU Compose and explicit CUDA overlay, loopback-only binding, separate API/worker, and safe volumes.
- [x] 2.3 Add consistent SQLite online-backup bundle, checksum manifest, restore verification, and no-overwrite behavior.
- [x] 2.4 Document local Windows CPU use, CUDA requirements, backup/restore, and shutdown/recovery operations.

## 3. Remote GPU acceptance

- [x] 3.1 Add scoped remote environment/acceptance helper preferring Conda prefix and falling back to a project-local venv.
- [x] 3.2 Confirm write permissions using a unique probe strictly inside the authorized project root before any upload or install.
- [x] 3.3 Stage only frozen minimal inputs and required weights with SHA-256; keep remote SQLite WAL off NFS.
- [x] 3.4 Run the feasible frozen CUDA sample matrix, capture version/device/score/evidence records, and import verified run bundles locally.
- [x] 3.5 Record explicit reasons for cases blocked by permissions, inaccessible GPU runtime, missing weights, or unavailable dependencies.

## 4. Verification and delivery

- [x] 4.1 Run backend unit/regression tests and frontend type/build/browser acceptance.
- [x] 4.2 Perform backup/restore and local real-sample CPU acceptance across dataset/task families.
- [x] 4.3 Perform remote CUDA acceptance after authorized directory write and environment prerequisites succeed.
- [x] 4.4 Validate this OpenSpec change; archive only requirements actually implemented and verified.
- [x] 4.5 Sync the latest `origin/main`, commit and push implementation, generic operational docs, and verification records; keep private endpoint/key details and model/data/cache artifacts out of Git.
