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
