## 1. Specification and code

- [x] 1.1 Validate the OpenSpec change and confirm migration and compatibility behavior.
- [x] 1.2 Add lease-fenced stage progress and additive SQLite migration; retain archived database read compatibility.
- [x] 1.3 Add timestamped GPU telemetry with a safe fallback and host-wide labeling.
- [x] 1.4 Add run purpose freezing, filters, and a historical default for old snapshots.
- [x] 1.5 Add finite-score distribution API and run-detail histogram/outlier navigation.
- [x] 1.6 Export dataset-level detection PR points to CSV and render the IoU 0.50 curve.
- [x] 1.7 Add raw segmentation ID download and detection JSON/original-size overlay downloads.
- [x] 1.8 Add a comparison CSV action preserving displayed compatibility explanations.
- [x] 1.9 Add unit and subprocess tests for changes, including retry/reclaim and stale worker fencing.
- [x] 1.10 Add operator/user instructions for model registration, CPU/GPU choices, sample selection, reports, and downloads.

## 2. Validation and delivery

- [x] 2.1 Run the complete backend test suite in the project Python 3.10 environment.
- [ ] 2.2 Run Vue type-check and production build, mocked Playwright selection/export tests, and applicable UI regression flows.
- [ ] 2.3 Run OpenSpec validation, read-only API and existing-result-package smoke checks.
- [ ] 2.4 Update the feature-completeness audit, operational record, and external usability study status.
- [ ] 2.5 Deploy an immutable server code release, verify authentication/readiness, history, and local campus access; preserve rollback release.
- [ ] 2.6 Commit and push the validated change after checking remote main divergence.
