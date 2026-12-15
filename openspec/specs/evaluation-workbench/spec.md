# evaluation-workbench Specification

## Purpose
TBD - created by archiving change build-evaluation-workbench. Update Purpose after archive.
## Requirements
### Requirement: Submit and browse evaluation runs
The workbench SHALL support model registration, preflight, submission and review across the primary and read-only history sources.

#### Scenario: A historical run has its own source
- **WHEN** a user opens a historical run
- **THEN** the workbench reads that source without changing its database or results

### Requirement: Review and export sample evidence
The workbench SHALL associate summaries and evidence with frozen sample keys and validate assets before serving them.

#### Scenario: Export selected sample evidence
- **WHEN** a user exports an HTML report with selected samples
- **THEN** the report includes the run summary, provenance and selected evidence for offline use

### Requirement: Rank compatible results
The system SHALL rank only complete finite results within the same sample and metric protocol group.

#### Scenario: Task prediction sources differ
- **WHEN** a user compares native and cascade task results
- **THEN** each source is ranked only within its compatible group

### Requirement: Operate a reproducible evaluation deployment

The system SHALL provide liveness and readiness checks, a loopback-only local Compose deployment with separate API and worker processes, and a backup/restore workflow that preserves database consistency and referenced evaluation artifacts.

#### Scenario: Readiness reports missing runtime

- GIVEN the API is live but the configured runtime image or required data root is unavailable
- WHEN readiness is requested
- THEN the endpoint SHALL return a non-ready status with a safe, actionable reason

#### Scenario: Back up and restore run history

- GIVEN API writes and worker claims are drained for a backup
- WHEN an operator creates and restores a backup bundle into an empty destination
- THEN the restored database and artifact inventory SHALL verify and prior reports and downloads SHALL remain readable

#### Scenario: Use a remote GPU without Docker

- GIVEN an authorized GPU host exposes CUDA but its Docker daemon is inaccessible
- WHEN an operator runs the scoped remote acceptance workflow
- THEN the workflow SHALL prefer a Conda environment under the authorized project root (with an isolated venv fallback), disable SQLite WAL for serialized checks on an authorized NFS root, and report verified GPU results or the specific access blocker

#### Scenario: Run a serialized check under an authorized NFS root

- GIVEN the authorized project root is mounted over NFS and no concurrent API/worker service will use its state database
- WHEN the frozen remote acceptance helper starts evaluation checks
- THEN it SHALL select SQLite DELETE journal mode and keep every new file under that authorized project root

### Requirement: Run a private campus workbench
The deployment SHALL serve the workbench and its API through one authenticated loopback listener and run one supervised worker with node-local SQLite state.

#### Scenario: Access through SSH
- GIVEN the owner has established a local SSH forward
- WHEN the browser supplies the workbench credentials
- THEN it SHALL load the frontend and the same-origin API
- AND requests without credentials SHALL receive HTTP 401

### Requirement: Restrict the deployed sample inventory
When configured, the workbench SHALL limit available samples and submissions to the staged sample keys and preserve the original manifest identity in frozen evaluations.

#### Scenario: Submit with a removed sample
- GIVEN previewed samples have been removed from the staged inventory
- WHEN a new run is submitted from that preview
- THEN the submission SHALL be rejected

### Requirement: Export a complete run package
The workbench SHALL offer a ZIP package for a published run containing its frozen configuration, summary, all available CSV results, an offline HTML report, and a manifest of packaged files. Users MAY select up to six sample keys for raw source, fused, and task-prediction evidence. Each packaged asset SHALL be resolved from the run snapshot or verified published output and SHALL be checked against its recorded digest. The archive SHALL use safe relative paths and enforce a bounded uncompressed size.

#### Scenario: Export all tables without sample images
- **WHEN** a user requests a package without sample keys
- **THEN** the archive SHALL contain the full available CSV results, frozen configuration, run summary, offline HTML report, and a digest manifest
- **AND** the report SHALL render without remote asset references

#### Scenario: Export selected image evidence
- **WHEN** a user requests a package with up to six unique sample keys from the run
- **THEN** the archive SHALL include their available original source, fused, and task-prediction assets
- **AND** the evidence index SHALL map archive paths back to sample keys and modalities

#### Scenario: Reject invalid evidence selection or oversized package
- **WHEN** the request contains a duplicate, unknown, or more than six sample keys, or exceeds the package size limit
- **THEN** the service SHALL reject it with a specific error without publishing a partial archive

### Requirement: Provide sample-level metric and detection evidence in offline reports
The offline report SHALL include metric status and score rows for each selected sample. Detection evidence SHALL include sample-level TP/FP/FN matching details at the frozen IoU threshold, alongside its image overlay and the dataset-level class metrics. The report SHALL safely render match indices and class IDs read from CSV text fields, including absent or out-of-range indices.

#### Scenario: Inspect an exported detection sample
- **WHEN** a selected detection sample is included in an offline report
- **THEN** the report SHALL show its per-metric outcomes and matched, unmatched-prediction, and unmatched-target rows
- **AND** the displayed match protocol SHALL identify the IoU threshold
- **AND** string-form indices SHALL resolve to their corresponding prediction and target details

#### Scenario: Render missing or invalid match indices
- **WHEN** a detection match row contains a missing, empty, negative, or out-of-range index
- **THEN** the report SHALL render the row with a fallback value without failing the report export

### Requirement: Keep workbench navigation and result actions easy to find
The workbench SHALL provide one clear primary route for each top-level destination and SHALL avoid repeating the same navigation action in the application shell. A published run SHALL expose the complete result ZIP action beside the run title, show how many selected sample evidences it will include, and disable export until results are published. Section titles SHALL distinguish content from actions without relying on repeated decorative icon tiles.

#### Scenario: Navigate between workbench pages
- **WHEN** a user views a workbench page
- **THEN** each destination SHALL appear once in the primary navigation
- **AND** the application shell SHALL not duplicate a second link to the same destination

#### Scenario: Download a run package from the run heading
- **WHEN** a published run is open
- **THEN** the user SHALL be able to start a complete ZIP download beside the run title
- **AND** the control SHALL identify the selected evidence count and remain disabled while the run is not published

### Requirement: Long evaluation timeout configuration
The workbench SHALL allow the operator to configure the maximum duration of one model inference request and one complete evaluation run through environment variables, while preserving existing defaults when variables are absent.

#### Scenario: Full dataset evaluation exceeds default inference timeout
- **WHEN** the operator sets `IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS` to a valid positive integer for a full dataset run
- **THEN** the model runner allows an inference request to run for the configured number of seconds
- **AND** the worker continues to enforce its separately configured `IVIF_WORKER_RUN_TIMEOUT_SECONDS`

#### Scenario: Invalid model timeout configuration
- **WHEN** the operator sets `IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS` to a non-integer value
- **THEN** the application reports which configuration value is invalid
- **AND** it does not silently replace the value with an unrelated default

### Requirement: Show truthful run phase and host device status
The workbench SHALL expose the current lease-fenced worker phase and timestamped host GPU telemetry. It SHALL NOT present a sample-level percentage when inference is performed as a single bulk request.

#### Scenario: A queued or running evaluation is polled
- **WHEN** the run detail page refreshes a queued or running evaluation
- **THEN** it shows the current stage, localized stage label, phase progress, and update time when available
- **AND** it keeps polling until a terminal state

#### Scenario: GPU telemetry cannot be collected
- **WHEN** GPU telemetry tooling or driver access is unavailable
- **THEN** the device endpoint still returns CPU availability and the available CUDA device list
- **AND** it reports a timestamped, actionable telemetry issue without preventing CPU work

#### Scenario: A stale worker reports progress
- **GIVEN** a run has been reclaimed under a new lease token
- **WHEN** the old attempt attempts to update its phase
- **THEN** the update is rejected and the active attempt's progress remains unchanged

### Requirement: Classify run history by purpose
The workbench SHALL freeze each new run's purpose as `evaluation` or `acceptance` and allow filtering history by purpose. Runs without a purpose in older snapshots SHALL remain readable as historical.

#### Scenario: Filter formal evaluations
- **WHEN** the user selects the evaluation purpose filter
- **THEN** only evaluation-purpose records are returned

#### Scenario: Read older runs
- **WHEN** a historical run has no purpose or its archive lacks the progress column
- **THEN** it remains readable and is treated as historical without a schema write to the archive

### Requirement: Inspect metric score distribution
The workbench SHALL provide finite score distribution statistics, bounded histogram bins, and status counts for a selected metric and condition. Failed, undefined, and infinite scores SHALL remain separately identifiable.

#### Scenario: Inspect a metric distribution
- **WHEN** the user opens distribution details for a metric and condition
- **THEN** the page shows sample count, quartiles, range, histogram, and score direction
- **AND** a selected outlier can open its existing sample evidence

### Requirement: Export detector curves and evidence
Detection results SHALL provide dataset-level precision-recall points at each configured IoU threshold and an exportable prediction JSON and original-size annotated fusion image for a selected sample.

#### Scenario: Inspect and export a detection curve
- **WHEN** a user reviews a completed detection run
- **THEN** the run detail shows its IoU 0.50 precision-recall curve and exposes the complete `pr-curves.csv`
- **AND** the reported curve points use the same dataset-wide confidence ordering as AP calculation

#### Scenario: Download detection evidence
- **WHEN** a user downloads evidence for a selected detection sample
- **THEN** prediction JSON and annotated fused image retain the original image dimensions and sample-key association

### Requirement: Download raw segmentation predictions
The workbench SHALL make the predicted class-ID mask downloadable as a single-channel image while preserving palette rendering for on-screen review.

#### Scenario: Download a segmentation ID mask
- **WHEN** a user downloads a segmentation prediction
- **THEN** the image contains raw class IDs with original dimensions and no display palette or overlay colors
- **AND** the result page states ignored ground-truth IDs and mean-excluded classes

### Requirement: Export result comparisons
The workbench SHALL allow users to export the currently displayed compatible comparison table as CSV, including the comparison metric, score, denominator, protocol, rank, and incompatibility reason.

#### Scenario: Download a comparison
- **WHEN** a comparison result is visible
- **THEN** the user can download a UTF-8 CSV representing those exact visible rows and explanations

### Requirement: Recover an interrupted isolated run
The worker SHALL reclaim a run after an attempt lease expires, fence writes and publication from the stale attempt, and permit a later attempt to publish the completed result once.

#### Scenario: Restart during an isolated evaluation
- **GIVEN** a worker process has claimed a queued test run and then exits before publishing
- **WHEN** the lease expires and another worker claims the run
- **THEN** the retry can complete, the run becomes terminal, and only the current lease's output is referenced

### Requirement: Compare metric distributions with exportable violin plots

The workbench SHALL provide finite-score density data for metric distributions and SHALL display a violin plot for compatible completed runs selected for comparison. The chart SHALL preserve the selected metric, condition, run names, score scale, and quartile markers, and SHALL be downloadable as an SVG.

#### Scenario: Compare compatible metric distributions

- **WHEN** two or more completed runs share the comparison protocol for a selected metric and condition
- **THEN** the comparison page shows one violin for each compatible run
- **AND** each violin represents finite per-sample scores and marks the median and interquartile range
- **AND** the chart identifies the metric direction and can be downloaded as SVG

#### Scenario: Selected runs have incompatible protocols

- **WHEN** selected runs cannot be ranked together under the frozen comparison protocol
- **THEN** their distributions are not presented as one comparable group
- **AND** the page retains the existing incompatibility explanations

#### Scenario: A metric has too few distinct finite values

- **WHEN** a distribution has fewer than two distinct finite score values
- **THEN** the chart shows its valid score marker or reports that a violin shape cannot be estimated
- **AND** failed, undefined, and infinite scores remain excluded from the density and visible in status counts

### Requirement: Make downstream task visual evidence directly discoverable

The run detail page SHALL show a paginated sample browser for completed detection and segmentation runs without requiring a metric drill-down. It SHALL display the selected sample's fused image with task outputs and provide original prediction downloads and exportable visualization images.

#### Scenario: Browse detection evidence

- **WHEN** a user opens a completed detection run
- **THEN** a visible task evidence section offers samples from that run
- **AND** the selected sample shows detection predictions and ground-truth boxes over its fused image
- **AND** the user can download prediction JSON and the original-size annotated image

#### Scenario: Browse segmentation evidence

- **WHEN** a user opens a completed segmentation run
- **THEN** a visible task evidence section offers samples from that run
- **AND** the selected sample shows its predicted class mask over the fused image and allows comparison with the ground-truth mask
- **AND** the user can download the class-ID mask and an annotated image

#### Scenario: Export selected task evidence

- **WHEN** selected sample evidence is added to a result package
- **THEN** the package contains the raw task prediction and a task visualization image for each selected sample
- **AND** its evidence index identifies the visualization by sample key, kind, byte count, and SHA-256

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
