# dataset-release-import Specification

## Purpose

Let an operator stage heterogeneous image-fusion test data, map its layout and task protocol, inspect deterministic cleaning results, and publish a verified dataset version.

## ADDED Requirements

### Requirement: Import dataset layout and protocol

The dataset manager SHALL accept a controlled source directory, stable dataset identifier, human-readable name, one or more evaluation scopes/conditions, IR and visible image mappings, optional labels, task classes, ignore IDs, metric families, source terms, and lineage. The import process SHALL produce a versioned manifest using relative paths and SHA-256 hashes.

Every newly published release SHALL normalize referenced files into `managed/<dataset>/<version>/<scope>[/<condition>]/{infrared,visible,labels}/<sample>.<ext>`, regardless of the source archive layout. The manifest SHALL record a storage-layout version. Only files referenced by the selected evaluation manifest may be copied; source training/validation files and temporary mixed archives SHALL not be retained in the release.

Import acceptance SHALL validate the full declared evaluation scope and labels once, publish a content-addressed manifest, and run a real-sample smoke check. A complete metric run is required for representative evaluator/data paths, not for every newly imported dataset.

#### Scenario: Import a fusion-only dataset
- **GIVEN** a staged dataset contains paired IR and visible images and declares fusion and IQA metrics
- **WHEN** the operator validates the mapping
- **THEN** the manager creates deterministic sample keys and a manifest with source digests
- **AND** it reports the complete eligible sample count
- **AND** publication stores the pair in the canonical modality directories regardless of its source folder names

#### Scenario: Import a labelled downstream dataset
- **GIVEN** a staged dataset declares a supported label format, ordered classes, and labels for the selected scope
- **WHEN** the operator validates the mapping
- **THEN** the manager records label digests and task protocol metadata
- **AND** task metric availability is limited to a compatible registered evaluator

#### Scenario: Retain labels without enabling unavailable task metrics
- **GIVEN** a staged dataset has readable detection or segmentation labels but no compatible evaluator is registered
- **WHEN** the operator declares only fusion and IQA metric families
- **THEN** the importer validates and preserves the labels and class protocol in the manifest
- **AND** task metrics remain unavailable in sample eligibility and run preflight

### Requirement: Report cleaning and pairing issues

The importer SHALL report missing modalities, duplicate sample keys, dimension mismatches, unreadable files, invalid labels, invalid class IDs, split overlap, and source-lineage issues. It SHALL NOT silently discard invalid samples or change source bytes. Publication SHALL require an explicit operator decision for each issue that changes the usable denominator.

#### Scenario: Detect ambiguous pairing
- **GIVEN** two files in a scope normalize to the same sample key
- **WHEN** the importer validates that scope
- **THEN** the report identifies the duplicate paths and the scope
- **AND** the scope cannot be published until the mapping is corrected

#### Scenario: Record accepted exclusions
- **GIVEN** the validator identifies samples that cannot be used
- **WHEN** an operator explicitly excludes them from a release
- **THEN** the published manifest records the resulting sample set
- **AND** the cleaning report retains original counts, excluded keys, reasons, and final denominators

### Requirement: Acquire and retain test data only

Dataset intake SHALL prefer official test-only or benchmark-only files. The official evaluation split name (including `val` where that is the published benchmark protocol) SHALL be preserved in the manifest. Before downloading a mixed archive, the intake record SHALL capture its size, the official evaluation split, and a deterministic mapping from that split to archive members. A full archive that is tens of gigabytes or would materially consume the available project storage SHALL be marked skipped without downloading. A manageable mixed archive MAY be temporarily staged only when its evaluation members are reliably identifiable; the release process SHALL retain only the declared evaluation scope and SHALL remove the staged archive, training members, and temporary parts immediately after extraction. No training data may be uploaded to the shared evaluation server.

#### Scenario: Skip an oversized mixed archive
- **GIVEN** a source offers only a full archive that is tens of gigabytes or would materially consume the available project storage
- **WHEN** an operator evaluates the candidate for acquisition
- **THEN** the candidate is marked skipped with the archive size and reason
- **AND** the archive is not downloaded or staged

#### Scenario: Filter a manageable mixed archive
- **GIVEN** a source offers a manageable mixed archive and its official evaluation files map deterministically to archive members
- **WHEN** the operator stages and imports the dataset
- **THEN** only the declared evaluation scope is retained in the release
- **AND** the archive, training/validation files, and temporary parts are removed after extraction
- **AND** the manifest records the original split and the retained test sample count

### Requirement: Import through an operator workflow

The frontend SHALL provide separate dataset-management and algorithm-management pages with guided, ordered steps for source/details, protocol/provenance, validation, and publication. Advanced path mappings SHALL be separated from the default flow. The ordinary evaluation flow SHALL list only compatible published versions.

#### Scenario: Review a dataset before publication
- **GIVEN** an operator stages a new dataset
- **WHEN** validation completes
- **THEN** the management page shows the protocol, counts, and issues before publication
- **AND** the dataset is not selectable in new evaluations until it is published

#### Scenario: Import job is interrupted
- **GIVEN** a dataset validation or copy job is interrupted
- **WHEN** the manager is reopened
- **THEN** the partial version remains a draft with a retryable stage and does not appear in the evaluation catalog
