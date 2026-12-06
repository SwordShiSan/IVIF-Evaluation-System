## ADDED Requirements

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
