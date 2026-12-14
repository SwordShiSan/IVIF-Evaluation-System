# fusion-evaluation-runs Specification

## Purpose
TBD - created by archiving change run-fusion-evaluations. Update Purpose after archive.
## Requirements
### Requirement: Register and resolve model outputs

The service SHALL register immutable model package versions and resolve only published versions for new evaluation previews. It SHALL select providers from declared required inputs and produced artifacts, compatible dataset/task protocols, and ordered class IDs without algorithm-name-specific branching. Existing registered model IDs SHALL continue to resolve for historical runs.

#### Scenario: Use a published capability version
- **GIVEN** a published package declares its inputs, outputs, and compatible task protocols
- **WHEN** a run requests image or task artifacts
- **THEN** the planner selects a compatible provider chain and records the package version and digests

#### Scenario: Preserve a retired model in history
- **GIVEN** a model package version is retired after a run completed
- **WHEN** the historical run is opened
- **THEN** its frozen package metadata and evidence remain readable
- **AND** new previews cannot select that retired version

### Requirement: Execute a frozen run

The API and worker SHALL preserve the verified dataset version, input and model digests, device, requested metrics and seed for each run. Worker attempts SHALL have a renewable lease and fencing token. An expired attempt SHALL be recoverable within a bounded retry policy, and only the current owner SHALL publish its output directory or terminal result.

#### Scenario: Recover a worker interruption

- GIVEN a run is RUNNING and its worker stops renewing the lease
- WHEN another worker claims the expired run within the retry limit
- THEN it SHALL use the same frozen snapshot, receive a new attempt number and fencing token, and write to an isolated attempt directory

#### Scenario: Reject a stale worker

- GIVEN a worker has lost its lease after another worker reclaimed the run
- WHEN the stale worker finishes inference
- THEN its artifacts and terminal status SHALL NOT replace or finalize the current attempt

#### Scenario: Exhaust retry attempts

- GIVEN every allowed attempt expires or fails before publishing
- WHEN recovery observes that the attempt limit is reached
- THEN the run SHALL reach a terminal FAILED state with its last recovery reason and attempt count

### Requirement: Publish complete metric coverage

The worker SHALL calculate eligible Python reference metrics and export per-sample and aggregate results with scope, device and result status. Each successful publication SHALL reference one immutable attempt output directory; older run records without an output-directory reference SHALL retain the legacy output path.

#### Scenario: Preserve earlier run downloads

- GIVEN a completed record from before lease-aware publication
- WHEN a user requests its CSV or image evidence
- THEN the service SHALL resolve the legacy `runs/<run-id>` path as before

### Requirement: Explicit sample selection
The run preflight API SHALL distinguish selecting all eligible samples in a scope from selecting an explicit subset. An explicit selection SHALL contain at least one unique sample identifier belonging to the chosen scope and condition. Legacy requests without an explicit selection mode SHALL retain their existing interpretation.

#### Scenario: Evaluate the entire selected scope
- **WHEN** a preflight request selects `all`
- **THEN** the preview SHALL include all eligible samples in the chosen scope and condition
- **AND** cached explicit selections from the user interface SHALL not affect the preview

#### Scenario: Evaluate a user-selected subset
- **WHEN** a preflight request selects `selected` with valid sample identifiers
- **THEN** the frozen preview SHALL contain exactly those samples

#### Scenario: Empty or stale subset
- **WHEN** a selected-mode request omits all identifiers or includes an identifier outside the selected scope/condition
- **THEN** preflight SHALL reject the request with a specific validation error

#### Scenario: Cancel subset mode
- **WHEN** the user changes from selected samples to the full scope
- **THEN** the next preview SHALL contain the full scope and SHALL discard stale selected identifiers

### Requirement: Sample image previews
The workbench SHALL provide read-only source-image previews by sample key and modality. The endpoint SHALL resolve the key through the active dataset manifest and deployment inventory, verify the asset digest, and reject unknown or undeployed samples.

#### Scenario: Preview an available source image
- **WHEN** a user opens a listed sample's infrared or visible preview
- **THEN** the service SHALL return the matching image for that sample key and scope

#### Scenario: Preview an unavailable asset
- **WHEN** the requested sample or source image is not in the active verified inventory
- **THEN** the service SHALL return a typed error and SHALL NOT read an arbitrary filesystem path

### Requirement: User-selectable runtime devices
The workbench SHALL offer CPU and the CUDA devices visible to the configured inference runtime. Device discovery SHALL not delay dataset and model loading. Preflight SHALL continue to verify the selected device and report a specific reason if it becomes unavailable.

#### Scenario: Choose a visible GPU
- **WHEN** the configured runtime reports one or more CUDA devices
- **THEN** the new-run form SHALL list each device with its index and name
- **AND** the selected device SHALL be frozen in the preview

#### Scenario: No CUDA device is available
- **WHEN** the runtime has no usable CUDA device
- **THEN** CPU SHALL remain selectable and the interface SHALL explain that GPU evaluation is unavailable

### Requirement: Task evidence in reports
The HTML report SHALL include the run's metric summary and per-class task results. Segmentation runs SHALL include the full confusion matrix. Selected sample evidence SHALL render source and fused images with detection overlays or segmentation truth/prediction masks. CSV exports SHALL remain available for per-sample metrics and task-specific tables.

#### Scenario: Export segmentation results
- **WHEN** a user downloads the report for a segmentation run
- **THEN** the report SHALL include per-class IoU, the full confusion matrix, and selected image evidence with both truth and prediction masks

#### Scenario: Export detection results
- **WHEN** a user downloads the report for a detection run
- **THEN** the report SHALL include per-class AP and selected image evidence with both truth and predicted boxes

### Requirement: Preserve frozen run purpose and phase progress
Each submitted evaluation SHALL freeze its purpose in the run snapshot, and the run store SHALL expose lease-fenced phase progress without changing its frozen model, samples, metric protocol, or device.

#### Scenario: Submit a run
- **WHEN** a user submits a run without specifying its purpose
- **THEN** the run snapshot records `evaluation`
- **WHEN** a user submits an acceptance run
- **THEN** the run snapshot records `acceptance`

#### Scenario: Update a worker phase
- **WHEN** an active worker advances to another stage
- **THEN** its phase, phase index/count, and timestamp are persisted under its current lease token
- **AND** a stale token cannot update the run
