## Context

The service currently keeps model package JSON in SQLite, dataset manifests as schema-v1 JSON under `IVIF_CATALOG_ROOT`, and dataset eligibility in `dataset_specs.DATASETS`. `workbench_blueprint` iterates that static tuple. AI import already creates and validates generated model packages, and run snapshots freeze model/data hashes. Existing code, generated AI-stage work, run history, manifests, and deployment assets may be uncommitted; this change must be additive and preserve them.

## Goals

- Allow authorized operators to manage immutable algorithm and dataset versions without changing the regular evaluation workflow.
- Make published manifest metadata authoritative for dataset availability and metrics, while retaining hard safety rules for LLVIP and DDL-12.
- Preserve stable IDs, existing schema-v1 manifests, old model records, frozen runs, and history links.
- Use existing AI import and task-provider planning rather than algorithm-name-specific branches.
- Keep raw assets and generated adapters outside Git and support a shared NAS asset root with existing roots as compatibility mappings.

## Architecture

### Registry and storage

- Add SQLite tables for versioned algorithm and dataset catalog entries. Rows carry stable logical ID, version, lifecycle status, relative storage references, content/manifest hashes, capabilities or protocol metadata, provenance, timestamps, and validation report references.
- Draft artifacts are written only beneath configured staging roots. Publication verifies all files and digests, writes an immutable versioned directory, then commits the published catalog record. A failed publication leaves the prior published version active.
- Algorithm versions resolve into the existing model package contract; dataset versions resolve into the existing manifest contract. Schema-v1 is readable unchanged; new optional fields are ignored by old snapshots. Public run APIs continue to freeze the resolved package and manifest.
- `IVIF_ASSET_ROOT` is optional and must be outside state/cache roots. Existing `IVIF_MODEL_ROOT`, `IVIF_DATA_ROOT`, and `IVIF_CATALOG_ROOT` remain supported. If no shared root is configured, the manager operates on explicitly configured staging/release subdirectories beneath the existing roots.

### Algorithm lifecycle

- The existing `/api/algorithm-imports` workflow remains the only route for AI-generated adapters. Add catalog lifecycle APIs around its accepted model IDs and around verified ordinary package registrations.
- Each version stores a capability document listing required inputs, produced artifacts, compatible dataset/task protocol IDs, and an explicit training declaration for every runnable weight digest. `describe()`/`infer()` stays the execution boundary.
- Lifecycle: `draft -> validating -> validated -> published -> retired`; only `published` versions appear in ordinary evaluation selection. Retiring prevents new previews but never deletes files referenced by a run.
- Management supports scanning a configured intake directory and uploading an archive. Intake is copied into a unique staging directory with path, file-count, expanded-size, symlink, and digest checks. Model code is not executed by catalog listing or validation metadata parsing.

### Dataset lifecycle

- Dataset import accepts dataset ID/name, source root under a configured staging directory, one or more scopes/conditions, paired modality directories, optional label directory and format, ordered classes, ignore IDs, and allowed metric families. Pairing is by exact normalized sample key unless the import configuration explicitly supplies a bounded index file.
- Import normalizes every new release to `managed/<dataset>/<version>/<scope>[/<condition>]/{infrared,visible,labels}/<sample>.<ext>`, independent of the archive's original folders. It copies only manifest-referenced official evaluation files; training/validation material and temporary source archives are not carried into the published release. The manifest records its storage-layout version, paths, sizes, hashes, source terms, original split, and lineage.
- Validate decoded IR/VIS dimensions, duplicates, missing pairs, label readability/size/IDs, source paths, split membership where available, and overlap lineage once during import/publication. Produce a deterministic schema-v1-compatible manifest plus a structured cleaning report. Invalid samples are not silently dropped; the report provides counts and reasons, and publication requires the operator to explicitly accept the resulting scope and denominator. Re-import or full metric evaluation is not part of an ordinary run.
- Task metrics are available only when the manifest contains a compatible task protocol and a registered native or cascade evaluator can serve that protocol. LLVIP is forced to fusion+IQA and DDL-12 to IQA, irrespective of submitted metadata. Crowd-counting metrics remain unsupported.

### Public APIs and UI

- Add `/api/admin/algorithms` and `/api/admin/datasets` lifecycle endpoints, including list/detail/create, validate, publish, and retire operations. Admin responses include status, version, provenance, hashes, capability/protocol summary, and validation issues.
- Existing `/api/model-packages` and `/api/datasets` list only published entries. Existing sample listing, preview, run preview, and run submission continue to resolve the same logical IDs and frozen hashes.
- Add separate `/algorithms` and `/datasets` management pages. Each uses a short stepper: source/details, protocol/provenance, validation, publish. Full paths and advanced layout mapping stay behind an advanced section. Empty, running, invalid, and published states are distinct and keyboard accessible.

### Dataset release target

- Target about six to eight commonly used, non-duplicate additions. At least three paired fusion/IQA sets and two sets retaining downstream annotations provide coverage beyond the built-in catalog. The existing FMB/MSRS datasets continue to cover segmentation; DDL-12 continues to cover degradation. Add new segmentation or degradation sets only when their source terms, official evaluation split, labels, and lineage are clear.
- A dataset counts after its official test/benchmark scope is mapped, source terms and lineage are recorded, the entire selected scope passes the importer and cleaning report, and its immutable manifest is published to an isolated or production catalog. It does not require a full metric run for every sample. Run a representative full evaluation per distinct evaluator/data path and a lightweight real-sample run for each newly imported dataset. No mirror, parent subset, or alternate condition is counted as an independent dataset.
- Current representative candidates are RoadScene, TNO, VIFB, NII-CU MAPD, AIRST-CS, and FLC-Rural. KAIST's 36.3 GB full-only package is skipped under the user's storage constraint. Candidates with unclear image rights, split mapping, or materially large mixed archives remain deferred without downloading.
- Use only approved evaluation/test data and keep it in the shared project asset store; do not package raw data in Git. If no compatible downstream evaluator exists, publish the dataset as fusion/IQA-only and do not claim downstream metrics until one is registered.

## Fairness and compatibility

- Preview snapshots record algorithm ID/version, code and weight digest, weight-specific training datasets/splits, source of the declaration, dataset ID/version, exact test scope, metric protocol, and evaluator version.
- Unknown training provenance permits a standalone run but is marked non-comparable for strict same-training comparisons. Same-domain, cross-dataset generalization, and same-source degradation remain separate comparison groups.
- Existing registered package and manifest data are lazily represented as legacy published versions; no bulk move occurs until an operator validates the hash mapping. Existing removed evaluation history is not restored.

## Security and failure handling

- Reject archive traversal, links/junctions, duplicate paths, unsupported file types, over-limit archives, and paths outside configured staging roots.
- Dataset publication is atomic. Interrupted import/validation jobs remain drafts and can be retried; no partial catalog entry becomes visible to run APIs.
- Training provenance and license/source records are versioned with the asset; credentials are never part of package metadata or model context.

## Rollout and rollback

- Deploy as an additive release after backing up SQLite and catalog manifests. First enable registry read-through for the five existing datasets and current models, then enable management routes, then publish one dataset per category and expand in batches.
- Rollback disables management routes and restores the previous application version plus database/catalog backup. Published asset folders remain immutable and are not deleted by rollback.

## Verification

- Unit and API tests cover catalog lifecycle, digest/path validation, generic manifests, hard LLVIP/DDL-12 restrictions, status filtering, and snapshot compatibility.
- Frontend typecheck/build and browser-flow checks cover separated management pages and ordinary evaluation selection.
- Integration acceptance covers existing catalog/history preservation, AI onboarding of ready algorithms from local intake, representative capability planning, full-scope manifest/label validation plus a real-sample run for each new dataset, representative full metric runs, and server backup/restore/deployment when remote access is available.
