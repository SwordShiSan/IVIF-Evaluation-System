## ADDED Requirements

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
