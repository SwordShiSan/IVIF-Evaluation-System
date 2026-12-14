# evaluation-dataset-registration Specification

## Purpose
TBD - created by archiving change register-evaluation-datasets. Update Purpose after archive.
## Requirements
### Requirement: Dataset and scope registration

The system SHALL support operator-published dataset versions with deterministic scope manifests. The existing fixed dataset definitions MAY seed legacy catalog entries, but the public dataset list and sample APIs SHALL resolve published manifests dynamically instead of requiring membership in a hard-coded Python tuple. Existing schema-v1 manifests and dataset IDs SHALL remain valid.

#### Scenario: Discover a newly published dataset
- **GIVEN** a dataset version is published with a valid manifest under the configured catalog
- **WHEN** a client requests the dataset catalog
- **THEN** the dataset and its scopes appear without adding a new Python `DatasetSpec`

#### Scenario: Reject an unpublished draft from evaluation
- **GIVEN** a valid-looking manifest exists for an unpublished dataset version
- **WHEN** the ordinary catalog or run-preview endpoint is requested
- **THEN** the draft is not exposed or accepted for evaluation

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

The application SHALL apply published dataset task eligibility consistently in catalog responses, sample responses, preflight, and run submission. LLVIP SHALL expose only fusion and IQA metrics regardless of deployment inventory. DDL-12 SHALL expose IQA only. Newly published task datasets SHALL expose task metrics only when an evaluator compatible with the ordered class and label protocol is registered.

#### Scenario: Dynamic dataset task compatibility
- **GIVEN** a published dataset has ordered classes and valid labels but no compatible evaluator
- **WHEN** a client requests eligible metrics
- **THEN** fusion and IQA remain available when declared
- **AND** detection or segmentation is omitted with an explanatory reason
