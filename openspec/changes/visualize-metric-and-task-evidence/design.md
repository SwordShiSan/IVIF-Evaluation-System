## Context

The workbench stores normalized per-sample score CSVs, prediction artifacts, labels, and a frozen run snapshot. `Review.distribution()` already returns summary statistics and histogram bins; task overlays already have a secure, digest-checked image endpoint and the Vue `ImageEvidence` component can render and download them. The gap is discoverability, comparative distribution shape, and packaging of ready-to-use overlays.

The reference `visual_fusion_metrics.py` uses per-method violin plots. The workbench comparison API already partitions runs by exact dataset, sample set, device, task protocol, and metric-library compatibility. Violin plots must follow those groups rather than imply comparability between incompatible runs.

## Decisions

- Extend metric distribution responses with a bounded Gaussian-kernel density curve computed only from successful finite scores. Existing histogram and status fields stay available to older clients.
- Add one reusable SVG violin component. Run details use it for a selected metric; the comparison page fetches distribution curves only for comparable groups with at least two valid runs. SVG download serializes the rendered chart with self-contained styling.
- Add a paginated `/api/runs/<id>/task-samples` endpoint sourced from the frozen task-results and sample snapshot. The run detail page places the task evidence browser near the top of completed run details and lets the existing `ImageEvidence` component render selected samples.
- Keep prediction generation and scoring independent from model-specific visualization directories. Build overlays from the persisted prediction, frozen label, and fused image so results remain linked by sample key and do not depend on a temporary Ultralytics `runs` directory or a SegFormer test output directory.
- Add generated overlay PNGs for selected task samples to the result ZIP and its evidence index. Keep the full-size source predictions and masks already included, and retain the existing size cap and six-sample limit.

## API and data shape

- `GET /distribution` adds `density: [{score, relative_density}]` with a bounded, fixed point count. Flat/constant series return an empty density and remain represented by quartiles and status counts.
- `GET /task-samples?offset=&limit=` returns a page of `{sample_key, sample_id, condition, status}` and total count for the task output family in that run. It does not expose filesystem paths.
- No database or frozen-snapshot migration is needed; existing completed runs have task samples in `task-results.json`.
- The package adds `evidence/<sample-hash>/task-overlay.png` for a selected detection or segmentation sample and indexes its SHA-256 and byte count.

## Frontend behavior

- Metric detail keeps the current histogram and adds a violin chart with score direction, range, quartile box, median, and export action.
- Comparison results display a chart per compatible group and keep incompatible-run notes in the existing table. Empty or single-run groups explain why a comparative chart is unavailable.
- Task evidence starts with the first available sample, supports previous/next paging and direct selection within the loaded page, and keeps the existing confidence, ground-truth, mask, opacity, zoom, and download controls.
- No chart package or new deployment dependency is introduced.

## Risks and mitigations

- KDE work could be expensive for large runs. The backend computes a fixed small grid, uses finite samples only, and returns normalized widths.
- Very small or constant score ranges do not support a meaningful violin. Return an empty density and show the score markers rather than fabricating a distribution.
- Generated overlays increase selected-evidence ZIP size. The existing 128 MiB package limit remains enforced.
- Historical runs without task outputs retain their existing page behavior and receive an empty task-sample response.
