## Why

Fusion-only models need the same dataset-level detection and segmentation evaluation offered by native models. The reference assets include trained M3FD YOLO and FMB/MSRS SegFormer checkpoints.

## What Changes

- Register downstream providers and resolve explicit or dataset-default versions.
- Execute each downstream provider on the frozen fusion PNGs and reuse shared task scoring.
- Verify reference predictions and scores on real CPU samples.

## Capabilities

### New Capabilities

- `cascaded-task-evaluation`: Evaluate detection and segmentation on generated fusion images.

### Modified Capabilities

## Impact

Model registration, run previews, the worker, downstream runtime images and result provenance gain cascade support.
