# evaluation-dataset-registration Specification

## Purpose
TBD - created by archiving change register-evaluation-datasets. Update Purpose after archive.
## Requirements
### Requirement: Dataset and scope registration

The tool SHALL register M3FD, LLVIP, FMB and MSRS with separate indexed validation and test-directory scopes. It SHALL register DDL-12 as test pairs grouped by condition.

#### Scenario: Distinct LLVIP scopes

- **WHEN** the bundled LLVIP data is registered
- **THEN** the manifest contains 3463 indexed validation pairs and a 100-pair test scope, and the report records the overlap

#### Scenario: Recurring filename across conditions

- **WHEN** two DDL-12 conditions contain the same stem
- **THEN** both condition-specific samples keep separate keys

### Requirement: Task availability and annotations
The tool SHALL advertise fusion, IQA and detection for M3FD. It SHALL advertise fusion, IQA and segmentation for FMB and MSRS. LLVIP source-pair availability SHALL not make detection or crowd counting eligible. It SHALL advertise IQA for DDL-12. It SHALL validate task annotations and retain availability at sample level.

#### Scenario: Detection truth
- **WHEN** a detection label has valid normalized YOLO boxes
- **THEN** each box can be read as pixel `xyxy` using the registered image dimensions

#### Scenario: Empty or missing label
- **WHEN** a valid pair has an empty detection label
- **THEN** it is eligible for detection as a zero-target sample
- **AND** a pair with a missing label retains image metric eligibility and reports a detection annotation issue

#### Scenario: Segmentation mask
- **WHEN** a paired segmentation sample has a mask encoded with indexed classes
- **THEN** the raw class IDs are validated against the mapped class range and configured ignore values
- **AND** invalid IDs or image dimensions are identified in the report

### Requirement: Traceable deterministic output

The CLI SHALL emit one versioned JSON manifest per dataset and a validation report. It SHALL preserve stable keys, relative asset paths, content hashes and applicable dimensions, and preserve planned counts when samples have issues.

#### Scenario: Dataset diagnostics

- **WHEN** registration encounters a repeated key, a single-modality sample, a corrupt image, a size mismatch, an invalid annotation or a train/validation overlap
- **THEN** the report identifies the affected dataset, scope and sample with a reason

#### Scenario: Repeat registration

- **WHEN** registration is repeated with the same inputs
- **THEN** each manifest retains the same sample order and digest

### Requirement: Evaluation sample availability
The service SHALL expose only samples present in the active verified deployment inventory. It SHALL support inventories constructed from dataset manifests and declared task assets without requiring a prior successful run. Legacy inventories containing only `sample_keys` SHALL remain readable. Published inventory metadata SHALL distinguish complete dataset ranges from intentionally staged subsets.

#### Scenario: Complete inventory from verified manifests
- **WHEN** an operator builds an inventory for all configured datasets
- **THEN** the inventory SHALL include every sample key in each supported scope and degradation condition
- **AND** it SHALL record counts and asset verification for the declared protocol

#### Scenario: Incomplete task assets
- **WHEN** any sample required by a task protocol is missing or has a mismatched digest
- **THEN** the inventory build SHALL identify the dataset, scope, condition, sample, and asset
- **AND** it SHALL NOT label the affected range complete

#### Scenario: Legacy inventory
- **WHEN** the active inventory has only the prior manifest digest and sample key fields
- **THEN** the workbench SHALL expose those samples using existing behavior

#### Scenario: Atomic asset publication
- **WHEN** a new asset bundle is transferred to the server
- **THEN** it SHALL be verified in an isolated version directory before the active inventory changes
- **AND** the previous published inventory SHALL remain available for rollback

### Requirement: Dataset task eligibility
The application SHALL apply dataset task eligibility consistently in catalog responses, sample responses, preflight, and run submission. LLVIP SHALL expose only fusion and IQA metrics regardless of deployment inventory. DDL-12 SHALL expose IQA only.

#### Scenario: LLVIP fusion-only task policy
- **WHEN** a user queries LLVIP through either a full manifest or a deployed subset
- **THEN** detection and crowd-counting metrics SHALL not be selectable or submit-able
- **AND** fusion and IQA metrics SHALL remain available when their inputs are present

#### Scenario: DDL-12 degradation policy
- **WHEN** a user selects DDL-12 and any available condition scope
- **THEN** only IQA metrics SHALL be exposed and accepted
