## Why

Run details currently make downstream visual evidence difficult to discover: users must first drill into a metric table to open one sample, even though detection and segmentation outputs are a primary result. Metric distributions are limited to histograms, while the supplied plotting reference compares methods with violin plots.

## What Changes

- Add finite-score density data for violin plots and show downloadable, method-level violin charts when runs share a compatible comparison protocol.
- Put a paginated task-evidence browser directly in run details so users can inspect detection boxes or segmentation predictions without first choosing a metric.
- Include reproducible task overlays and display masks for selected samples in downloadable result packages.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `evaluation-workbench`: Add metric violin visualizations, a discoverable task evidence gallery, and exportable task visualization images.

## Impact

- Backend review and workbench APIs, result-package generation, Vue run detail and comparison views, shared SVG visualization component, frontend and backend tests, and workbench documentation.
- No new runtime dependency. Task images are rendered from frozen predictions and labels already stored with each run; transient model-runner directories are not required.
