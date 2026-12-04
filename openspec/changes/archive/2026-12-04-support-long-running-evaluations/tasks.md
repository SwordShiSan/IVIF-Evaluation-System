## 1. Timeout configuration

- [x] 1.1 Make model inference timeout configurable and retain the 1,800-second default.
- [x] 1.2 Add regression coverage for long, non-positive, and invalid timeout values.
- [x] 1.3 Document model and worker timeout configuration for full-dataset runs.
- [x] 1.4 Validate OpenSpec and run backend/frontend regression checks.
- [x] 1.5 Deploy a longer timeout configuration, rerun LLVIP val, and record complete results.

### Acceptance evidence

- Server timeout configuration: model inference 21,600 seconds; worker run 28,800 seconds.
- LLVIP full `val`: 3,463/3,463 samples; 62,334/62,334 metric rows `ok`; 18 metrics; run `840723e7545143208a15cac55d3ccbc5`; elapsed about 7 h 28 min.
- Latest backend regression: 79 tests passed in the server Python 3.10 environment.
- NAS backup and empty-directory restore were verified; the backup contains 8,583 files and the restored SQLite/LLVIP outputs match the live state.
