## 1. OpenSpec and compatibility baseline

- [x] 1.1 Record existing routes, schema-v1 manifests, five published dataset IDs, registered model IDs, and history compatibility tests.
- [x] 1.2 Implement additive SQLite tables and migration-safe legacy catalog resolution.

## 2. Asset storage and catalog services

- [x] 2.1 Add validated configurable asset/staging roots and safe immutable versioned paths.
- [x] 2.2 Add algorithm/dataset catalog tables, lifecycle transitions, digest checks, and atomic publish/retire services.
- [x] 2.3 Expose management API list/detail/create/validate/publish/retire operations without changing existing evaluation routes.
- [x] 2.4 Ensure regular model and dataset lists include only published compatible versions.

## 3. Dataset release import

- [x] 3.1 Implement configurable scope/layout mapping and deterministic manifest generation.
- [x] 3.2 Validate image pairing, dimensions, labels, classes, scope membership, lineage, and source records.
- [x] 3.3 Produce cleaning reports and require explicit handling of denominator-changing exclusions.
- [x] 3.4 Preserve LLVIP and DDL-12 restrictions and legacy SAM/deployed-catalog support.
- [x] 3.5 Document evaluation-scope-only acquisition, deterministic split-to-archive mapping, oversized full-archive skip criteria, and immediate cleanup of temporary mixed archives.

## 4. Algorithm catalog and management UI

- [x] 4.1 Bind the existing AI import result and ordinary model registration to versioned catalog entries and weight-specific provenance.
- [x] 4.2 Add guided algorithm management, validation status, version detail, publish, and retire flows.
- [x] 4.3 Add guided dataset management with simple defaults, advanced mapping, validation report, publish, and retire flows.
- [x] 4.4 Keep ordinary evaluation selection limited to published assets and preserve current navigation and visual style.

## 5. Dataset and model rollout

- [x] 5.1 Inventory local algorithm/evaluator directories and publish ready packages in batches, starting with AI-accepted algorithms.
  - [x] 5.1.1 Inventory AdaFusion, MTFusion, MMIF-CDDFuse, MMIF-EMMA, Text-IF, SegMiF, SeAFusion, SHIP, ControlFusion, DecompositionForFusion, DFPIR, ReCoNet, and FMB/MSRS SegFormer plus the M3FD detector. Record checkpoint provenance and acceptance boundaries.
  - [x] 5.1.2 Publish the three retained fusion algorithm versions (AdaFusion, MTFusion, Pixel Average). Their legacy checkpoint training provenance remains `unknown`, so they are not presented as same-source comparisons. Unaccepted third-party checkpoints remain unpublished; default YOLO/SegFormer task evaluators remain separate.
- [x] 5.2 Import and standardize about six to eight commonly used, non-duplicate official evaluation sets; verify terms, lineage, the full selected manifest/labels, and a real-sample run. Three fusion/IQA sets and two annotation-bearing sets are the target; existing FMB/MSRS and DDL-12 cover segmentation and degradation. Do not require full metric runs per dataset.
  - [x] 5.2.1 Normalize new releases into `paired-modalities-v1`, retain only manifest-referenced assets, reject training scope names, and verify paired/label paths in the asset-catalog tests.
  - [x] 5.2.2 Publish six selected test-only dataset releases (FLC-Rural, RoadScene, TNO, VIFB, AIRST-CS, NII-CU MAPD) as canonical versions, verify source records and sample denominators, and keep existing immutable versions unchanged. Production catalog contains 11 datasets total.
- [x] 5.3 Run representative existing and newly imported evaluations and verify result exports/visual evidence. Completed isolated 18-metric GPU runs for TNO, VIFB, RoadScene, NII-CU MAPD, and AIRST-CS; checked CSV coverage/status and retained fused PNGs, with per-image PNG hash/dimension verification for AIRST-CS. FLC-Rural API/IQA smoke and first 25-sample CPU batch passed; no full CPU sweep is required for import acceptance.
- [x] 5.4 Deploy dataset catalog r2 to the single-server/NAS workbench after a SQLite backup; verify restore integrity, authenticated campus-tunnel access, all published scope counts, and rollback targets. The prior data release remains available for rollback.

## 6. Verification and archive

- [x] 6.1 Add backend tests for lifecycle, path/hash safety, dynamic catalog, task compatibility, and legacy history.
- [x] 6.2 Add frontend tests or build-time checks for admin workflows and published-only selection.
- [x] 6.3 Run the full backend regression suite, frontend build, and strict OpenSpec validation; record environment-gated acceptance work. Backend: 162/162; frontend `npm run build`: passed; OpenSpec `--strict`: valid (telemetry flush warning from unavailable `edge.openspec.dev` did not affect exit status).
- [x] 6.4 Validate with strict OpenSpec checks and archive after production catalog deployment, campus access verification, and recovery smoke complete. Validation passed 2026-12-13; see `backend/ASSET-CATALOG-ACCEPTANCE.md` and `backend/STAGE7-OPERATIONS.md`.
