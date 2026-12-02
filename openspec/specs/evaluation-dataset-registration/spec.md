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

The tool SHALL advertise fusion, IQA and detection for M3FD and LLVIP. It SHALL advertise fusion, IQA and segmentation for FMB and MSRS. It SHALL advertise IQA for DDL-12. It SHALL validate task annotations and retain availability at sample level.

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
