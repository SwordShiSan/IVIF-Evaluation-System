# Design: Complete workbench acceptance

## Runtime progress and device telemetry

Add a nullable JSON `progress` column to `runs` with an additive migration. A worker attempt updates it using both the run id and its lease token; an expired or reclaimed attempt cannot overwrite the active attempt's progress. Progress contains an enumerated stage, localized label, phase index/count, and UTC update time. It does not claim sample-level completion while the model adapter processes a batch as one request. The run detail polling API returns the live field. GPU telemetry is obtained from `nvidia-smi` when available and returned with a collection time, device identity, memory used/total, and utilization. Missing tooling or driver access yields an explicit issue and does not make CPU evaluation unavailable.

## Run purpose compatibility

Freeze `purpose` in the run snapshot (`evaluation`, `acceptance`, or `historical`). The new-run page defaults to evaluation. The history API filters on `json_extract(snapshot, '$.purpose')`; absent values are presented and filtered as historical. Read-only archives without the additive progress column are detected at query time.

## Metric distributions and detection curves

The review API derives finite score statistics from the published `samples.csv`: count, min/max, quartiles, median, and a bounded histogram. Non-finite and failed rows are returned as separate counts and are never put into bins. The UI requests a selected metric and condition on demand and renders a compact histogram plus high/low score sample links, with metric direction stated.

Detection evaluation already sorts dataset-wide predictions by confidence and computes AP from the interpolated precision envelope. Persist curve points from these same sorted arrays at the dataset IoU thresholds, including each prediction rank, score, precision, and recall. Add `pr-curves.csv` with class id/name, threshold, rank, score, precision, recall. AP calculation remains unchanged. The run page plots the IoU 0.50 curve and links to the complete point table CSV.

## Evidence and comparison exports

Keep asset serving rooted in the immutable run snapshot and published artifact index. A segmentation ID format returns the verified raw grayscale PNG; standard display remains palette-colored. Detection prediction JSON is downloadable with a stable filename. A generated overlay starts from the selected fused image and draws true boxes and predicted boxes with distinct labels at original pixel dimensions. These are generated on request and do not alter published outputs. Comparison CSV is serialized in the browser from the current visible API result, including run id, model, dataset/scope, metric, score, denominator, task protocol/weight, rank and comparability explanation.

## Validation and rollout

Unit tests cover old schema migration, lease fencing, stage transitions, telemetry fallback, score statistics, curve ordering, raw mask byte identity, overlay dimensions, content disposition, comparison serialization, and purpose filters. A subprocess integration test kills a first isolated worker attempt after it claims a run, expires/reclaims its lease, then finishes a retry and verifies only the current attempt is published. Full backend tests, frontend type/build, mocked Playwright flows and production-result read-only smoke checks run before deployment. Server deployment creates a new release and preserves the current release for rollback; it does not rerun the full datasets.
