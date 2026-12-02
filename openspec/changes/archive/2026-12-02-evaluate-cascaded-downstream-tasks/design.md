## Context

The existing planner already resolves producers by artifact. Native models and the worker share a versioned package and output contract.

## Goals / Non-Goals

Evaluate M3FD detection and FMB/MSRS segmentation on generated fusion images. Accept compatible user weights for LLVIP. Keep crowd counting reserved.

## Decisions

- Use model packages with a fused-image input and a dataset-specific output context for downstream providers. Resolve defaults from operator configuration.
- Stage only the fusion PNGs into downstream containers. Reuse host-side truth staging and scoring.
- Freeze provider, code, checkpoint, device and runtime in the preview. Include fusion input digests in the artifact index.
- Match SegFormer inference from test_palette.py and retain the dataset-specific class ID mask. FMB excludes Bicycle from its mean. MSRS uses its nine-class protocol.
