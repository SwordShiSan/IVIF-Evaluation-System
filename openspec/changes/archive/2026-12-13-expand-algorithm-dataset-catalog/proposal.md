## Why

算法登记与数据集协议目前仍需要依赖受控文件夹和静态 Python 表，无法让管理者通过工作台安全地登记新版本、检查数据质量并发布可评测资产。第二阶段将已有 AI 导入、指标与运行流程接到版本化资产目录，使新增算法和测试数据可以复核后进入正常评测，同时保留公平比较所需的训练来源。

## What Changes

- Add a versioned asset catalog for algorithm packages and dataset releases, with draft, validated, published, and retired states.
- Add management APIs and separated algorithm and dataset administration pages.
- Generalize dataset registration from the fixed Python dataset tuple to validated, content-addressed manifests while preserving existing dataset IDs, schema-v1 manifests, and run snapshots.
- Reuse the existing AI import and real-sample acceptance workflow for new algorithm packages; register declared capabilities and per-weight training provenance.
- Add secure dataset staging, layout mapping, pairing/label validation, cleaning reports, and atomic publication.
- Establish a focused catalog of about six to eight commonly used, non-duplicate test datasets. Prefer clear official evaluation splits and common paired IR/VIS formats; keep the existing FMB/MSRS segmentation and DDL-12 degradation coverage, and expand those categories when a suitable, permitted source is available.
- Normalize each imported release to one storage layout and validate its selected evaluation scope once. Require full metric runs for representative paths, not repeated full model evaluations for every dataset import.

## Capabilities

### New Capabilities
- `asset-catalog-management`: Versioned algorithm and dataset lifecycle, provenance, capability declarations, and management APIs.
- `dataset-release-import`: Staging, mapping, validation, and publication of dataset manifests and cleaning reports.

### Modified Capabilities
- `evaluation-dataset-registration`: Published dataset versions and their declared task eligibility drive the public catalog, sample selection, preflight, and submission.
- `fusion-evaluation-runs`: Evaluation resolves only published algorithm versions while historical snapshots remain readable.

## Impact

- Backend: SQLite additive catalog tables, asset staging/publishing services, manifest loading, model and dataset catalog APIs.
- Frontend: algorithm and dataset management routes; the existing evaluation flow continues to list only published compatible assets.
- Storage: configurable shared asset root and staging root; no raw datasets, model checkpoints, credentials, or generated run images enter Git.
- Deployment: compatible with the existing single-server worker and NAS layout. Multi-node dispatch remains out of scope. Backup and rollback use the existing state backup process.
