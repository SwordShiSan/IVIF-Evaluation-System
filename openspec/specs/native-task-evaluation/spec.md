# native-task-evaluation Specification

## Purpose
Evaluate compatible native detection and segmentation outputs alongside fused images using frozen input and scoring protocols.
## Requirements
### Requirement: Execute compatible native model contexts

The evaluation service SHALL bind native predictions to a dataset and its ordered classes. It SHALL run a context once per sample when image and task metrics share that context.

#### Scenario: Native MTFusion for M3FD or FMB

- GIVEN the model version exposes the matching task context
- WHEN the requested metrics require fused images and task predictions
- THEN the worker SHALL run the native context with both outputs and keep the results linked by sample key

### Requirement: Verify task assets

The service SHALL freeze and verify the selected SAM maps, ground truth, weights, runtime and task protocol. The model invocation SHALL receive declared model inputs.

#### Scenario: SAM or ground truth changes

- GIVEN the selected context and metrics require a file with a frozen digest
- WHEN the required file is missing or its bytes change
- THEN the service SHALL report the reason and prevent evaluation of that input

### Requirement: Export dataset-level task scores

The worker SHALL compute detection AP from ranked predictions over the selected scope and segmentation IoU from an accumulated confusion matrix. It SHALL preserve per-class and per-sample evidence and score coverage.

#### Scenario: Empty detection prediction

- GIVEN a sample has ground-truth boxes and a valid empty prediction
- WHEN the worker evaluates the detection scope
- THEN the boxes SHALL count as misses and the sample SHALL count as evaluated

#### Scenario: FMB Bicycle class

- GIVEN a prediction or label includes Bicycle ID 13
- WHEN the worker calculates FMB native segmentation results
- THEN the matrix and class rows SHALL include Bicycle and the reference mIoU mean SHALL exclude it

### Requirement: Register expanded SAM assets and trace their consumption

The service SHALL support registering a catalog's SAM assets from expanded dataset directories and preserve each selected file's provenance. The MTFusion adapter SHALL record the verified bytes and semantic-injection stages for each successful sample.

#### Scenario: Run MTFusion with expanded SAM images

- GIVEN an expanded source-aligned SAM pair and a compatible MTFusion checkpoint
- WHEN the adapter performs a native forward pass
- THEN its sample evidence SHALL identify the digests of both consumed files and the semantic-injection stages that received the decoded tensors
