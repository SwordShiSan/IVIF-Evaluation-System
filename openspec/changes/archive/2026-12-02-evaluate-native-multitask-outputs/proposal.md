## Why

MTFusion produces a fused image and native task predictions from the same forward pass. The evaluation service needs to run the matching task protocol and compare its predictions against the registered ground truth.

## What Changes

- Register task contexts and verify SAM inputs, class protocols and ground truth in frozen runs.
- Integrate MTFusion for M3FD detection and FMB segmentation with the original inference protocol.
- Publish reusable batch-level detection and segmentation scores and per-sample evidence.

## Capabilities

### New Capabilities

- `native-task-evaluation` covers compatible task contexts, auxiliary assets, and evaluation of saved predictions.

## Impact

Flask registration and preflight, the isolated model runner, worker evaluation and exports. Existing fusion packages and run records remain readable.
