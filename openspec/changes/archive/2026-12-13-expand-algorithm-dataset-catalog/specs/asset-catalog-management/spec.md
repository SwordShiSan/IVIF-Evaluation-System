# asset-catalog-management Specification

## Purpose

Provide a versioned, auditable catalog for algorithm packages and dataset releases, and expose simple management workflows without changing the ordinary evaluation contract.

## ADDED Requirements

### Requirement: Version and publish algorithm assets

The system SHALL maintain immutable algorithm versions with source and weight digests, declared capabilities, per-weight training provenance, validation status, and publication status. Only published versions SHALL be offered to ordinary evaluation requests. Retiring a version SHALL prevent new selections while preserving files and metadata referenced by existing runs.

#### Scenario: Publish an accepted AI-generated version
- **GIVEN** an AI import candidate has passed the configured schema and real-sample acceptance checks
- **WHEN** an operator publishes that candidate
- **THEN** the catalog records its immutable version, digests, capabilities, and weight-specific training declarations
- **AND** the existing model-package list exposes it for evaluation

#### Scenario: Keep a failed candidate out of evaluation
- **GIVEN** an imported or uploaded algorithm version has a failed validation report
- **WHEN** the algorithm catalog is queried by the evaluation flow
- **THEN** the candidate remains visible to administrators with its failure reason
- **AND** it is absent from ordinary model selection and cannot be used in run preflight

#### Scenario: Retire a version referenced by run history
- **GIVEN** a published algorithm version is referenced by a completed run
- **WHEN** an operator retires it
- **THEN** no new run can select it
- **AND** the prior run snapshot and downloadable evidence remain readable

### Requirement: Resolve capabilities through declarations

The system SHALL plan providers from declared inputs and produced artifacts instead of branching on an algorithm type or name. It SHALL support fusion-only, fusion with detection, fusion with segmentation, and fusion with both task predictions.

#### Scenario: Select providers for declared artifacts
- **GIVEN** registered providers declare compatible inputs, outputs, dataset IDs, and ordered class protocols
- **WHEN** an evaluation request asks for fusion and one or more task metrics
- **THEN** the planner selects the compatible provider chain
- **AND** each provider runs only when its declared outputs are needed

### Requirement: Manage dataset versions

The system SHALL record dataset source, use terms, lineage, scopes, ordered task protocol, manifest digest, cleaning report, and lifecycle state for each immutable version. Only published versions SHALL be selectable for evaluation. A retired dataset version SHALL remain readable by historical runs.

#### Scenario: Publish a validated dataset release
- **GIVEN** a dataset version has an accepted manifest, source record, and cleaning report
- **WHEN** an operator publishes it
- **THEN** the version becomes visible through the existing dataset list and sample APIs
- **AND** run preflight freezes its version and manifest digest

#### Scenario: Reject an unverified dataset release
- **GIVEN** the manifest has missing paired images, unreadable labels, invalid class IDs, or unresolved source terms
- **WHEN** an operator requests publication
- **THEN** publication is rejected with the affected sample/scope and reason
- **AND** no incomplete dataset is visible to evaluation requests

### Requirement: Preserve strict dataset protocols

The system SHALL enforce LLVIP as fusion+IQA only and DDL-12 as IQA only regardless of administrator-supplied metadata. It SHALL expose task metrics only when the dataset protocol and a registered evaluator are compatible. Crowd counting SHALL remain unsupported.

#### Scenario: Attempt to add task metrics to LLVIP
- **GIVEN** an administrator submits a dataset configuration that includes LLVIP task metrics
- **WHEN** the dataset is validated or selected for evaluation
- **THEN** the service exposes only fusion and IQA metrics

#### Scenario: Task labels exist without a compatible evaluator
- **GIVEN** a dataset release contains valid task labels but no registered compatible evaluator
- **WHEN** the release is published
- **THEN** its fusion/IQA evaluation remains available
- **AND** the unavailable task metrics are explained and cannot enter preflight

### Requirement: Store catalog assets safely

The system SHALL store staged and published assets only below configured roots, reject traversal and linked paths, verify content hashes before publication, and publish catalog records atomically. Existing schema-v1 manifests, registered model IDs, and frozen run snapshots SHALL remain readable.

#### Scenario: Reject a path outside staging
- **GIVEN** an import request contains a relative path with traversal or a link to an external directory
- **WHEN** the request is validated
- **THEN** the import is rejected before any asset is published

#### Scenario: Read a legacy run after catalog expansion
- **GIVEN** a historical run references an existing model ID and schema-v1 dataset manifest
- **WHEN** the catalog tables are migrated and the run is opened
- **THEN** its configuration, result evidence, and exports remain available
