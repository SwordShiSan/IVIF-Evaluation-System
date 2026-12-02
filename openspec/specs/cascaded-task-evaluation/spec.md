# cascaded-task-evaluation Specification

## Purpose
TBD - created by archiving change evaluate-cascaded-downstream-tasks. Update Purpose after archive.
## Requirements
### Requirement: Resolve dataset-compatible task providers
The system SHALL support automatic, native and cascaded task selection with exact ordered classes and frozen downstream model versions.

#### Scenario: Default cascade
- **WHEN** a fusion package lacks a compatible prediction and a dataset default is registered
- **THEN** the preview selects the downstream version for the requested task

#### Scenario: Explicit incompatible package
- **WHEN** a request explicitly selects a downstream package with incompatible classes
- **THEN** preflight reports the incompatibility

### Requirement: Evaluate cascades on the generated fusion images
The worker SHALL use each sample's generated fusion PNG for downstream prediction and score predictions with the dataset's task protocol.

#### Scenario: Trained SegFormer on FMB
- **WHEN** the FMB cascade completes
- **THEN** the worker exports class ID masks, a 15-class confusion matrix and an mIoU that excludes Bicycle from its denominator
