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
