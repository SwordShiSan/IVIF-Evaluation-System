## Why

The datasets now include expanded SAM input directories. MTFusion reruns need a trace from those files to the semantic-injection stages in the full checkpoint.

## What Changes

- Register SAM files from expanded dataset directories and preserve source paths and digests.
- Record that the verified visible and infrared SAM tensors reached every semantic-injection stage.

## Capabilities

### Modified Capabilities

- `native-task-evaluation` gains expanded SAM inputs and forward-pass evidence.

## Impact

SAM registration, the MTFusion adapter and the local CPU rerun.
