## ADDED Requirements

### Requirement: Publish algorithm versions independently of training provenance
The evaluation workbench SHALL allow each registered fusion algorithm version to be selected with every dataset whose input and metric protocol it supports. Training datasets, split, and generalization profile SHALL be displayed as descriptive provenance and SHALL NOT restrict run preview, submission, or comparison.

#### Scenario: Compare a generalization method on a supported dataset
- GIVEN an algorithm is marked as a generalization method or has unknown training provenance
- WHEN a user selects it with a published dataset supported by its inference protocol
- THEN preview and submission SHALL be governed by dataset assets, model capability, task protocol, and runtime availability
- AND SHALL NOT be rejected because of training provenance

#### Scenario: Use separate checkpoint versions for training sources
- GIVEN an algorithm has checkpoints trained on different datasets
- WHEN each checkpoint is registered as a separate model version
- THEN each version SHALL expose its declared training source in run results
- AND each version SHALL remain selectable on all otherwise compatible evaluation datasets

### Requirement: Compose optional degradation preprocessing with fusion inference
The workbench SHALL support a registered single-modality preprocessor as an optional step before a fusion model. A frozen run SHALL bind the preprocessor version, modality, dataset, supported degradation condition, execution image, device, and output artifact. Evaluation metrics SHALL continue to use the original source assets unless a metric explicitly declares otherwise.

#### Scenario: Apply a compatible visible-light restoration model
- GIVEN a preprocessor declares visible input, enhanced-visible output, a dataset, and supported conditions
- WHEN the user selects a compatible dataset condition and a fusion model
- THEN the worker SHALL run the preprocessor before fusion, pass the enhanced visible image and original infrared image to fusion, and preserve both the enhanced and fused image assets
- AND source-reference fusion metrics SHALL use the original visible and infrared assets

#### Scenario: Select the infrared source for degradation preprocessing

- GIVEN a preprocessor declares infrared and visible input contexts for a degradation dataset
- WHEN the user selects automatic modality selection or explicitly selects a source modality
- THEN the frozen run SHALL record the chosen modality and degradation prompt
- AND the worker SHALL preserve the enhanced source and fused output while retaining original sources for reference metrics

#### Scenario: Reject an unsupported degradation condition
- GIVEN a preprocessor does not declare the selected dataset condition
- WHEN a user requests a preview with that preprocessor
- THEN preview SHALL explain that the selected condition is unsupported
- AND no run SHALL be queued

#### Scenario: Leave preprocessing unused
- GIVEN a dataset has an optional compatible preprocessor
- WHEN a user submits a run without selecting it
- THEN the fusion model SHALL receive the original source assets and the run SHALL proceed under the normal protocol

### Requirement: Keep full test-only dataset acceptance auditable
The workbench SHALL allow an operator to execute and report a complete published test scope without staging training data. For large scopes, results SHALL record planned, successful, failed, and undefined metric counts so a run can be audited and resumed or split into explicitly frozen batches where appropriate.

#### Scenario: Evaluate the complete FLC-Rural test scope
- GIVEN the published FLC-Rural test manifest contains 4,173 samples
- WHEN the operator submits all test samples with the selected fusion and IQA metrics
- THEN the result SHALL retain the frozen manifest digest and sample inventory
- AND exported reports SHALL show the actual sample denominator, failures, and device throughput

### Requirement: Bind SegMiF auxiliary inputs to published samples

The workbench SHALL bind SegMiF Mask2 inputs to the published FMB and MSRS sample keys and verify their hashes and dimensions before inference.

#### Scenario: Evaluate a published SegMiF version

- GIVEN a compatible SegMiF checkpoint and the corresponding Mask2 manifest
- WHEN a user previews or executes a published test sample
- THEN the worker SHALL use the matching mask and reject missing or modified assets

### Requirement: Publish BTIFD test pairs

The workbench SHALL expose the 30 published BTIFD LWIR/VIS test pairs for fusion and IQA evaluation.

#### Scenario: Evaluate the complete BTIFD test scope

- GIVEN the published BTIFD test manifest
- WHEN a user selects the complete test scope
- THEN the worker SHALL evaluate the 30 paired samples and export per-sample metrics and images
