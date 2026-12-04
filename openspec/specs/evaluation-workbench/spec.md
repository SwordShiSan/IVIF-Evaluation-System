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

### Requirement: Export a complete run package
The workbench SHALL offer a ZIP package for a published run containing its frozen configuration, summary, all available CSV results, an offline HTML report, and a manifest of packaged files. Users MAY select up to six sample keys for raw source, fused, and task-prediction evidence. Each packaged asset SHALL be resolved from the run snapshot or verified published output and SHALL be checked against its recorded digest. The archive SHALL use safe relative paths and enforce a bounded uncompressed size.

#### Scenario: Export all tables without sample images
- **WHEN** a user requests a package without sample keys
- **THEN** the archive SHALL contain the full available CSV results, frozen configuration, run summary, offline HTML report, and a digest manifest
- **AND** the report SHALL render without remote asset references

#### Scenario: Export selected image evidence
- **WHEN** a user requests a package with up to six unique sample keys from the run
- **THEN** the archive SHALL include their available original source, fused, and task-prediction assets
- **AND** the evidence index SHALL map archive paths back to sample keys and modalities

#### Scenario: Reject invalid evidence selection or oversized package
- **WHEN** the request contains a duplicate, unknown, or more than six sample keys, or exceeds the package size limit
- **THEN** the service SHALL reject it with a specific error without publishing a partial archive

### Requirement: Provide sample-level metric and detection evidence in offline reports
The offline report SHALL include metric status and score rows for each selected sample. Detection evidence SHALL include sample-level TP/FP/FN matching details at the frozen IoU threshold, alongside its image overlay and the dataset-level class metrics. The report SHALL safely render match indices and class IDs read from CSV text fields, including absent or out-of-range indices.

#### Scenario: Inspect an exported detection sample
- **WHEN** a selected detection sample is included in an offline report
- **THEN** the report SHALL show its per-metric outcomes and matched, unmatched-prediction, and unmatched-target rows
- **AND** the displayed match protocol SHALL identify the IoU threshold
- **AND** string-form indices SHALL resolve to their corresponding prediction and target details

#### Scenario: Render missing or invalid match indices
- **WHEN** a detection match row contains a missing, empty, negative, or out-of-range index
- **THEN** the report SHALL render the row with a fallback value without failing the report export

### Requirement: Keep workbench navigation and result actions easy to find
The workbench SHALL provide one clear primary route for each top-level destination and SHALL avoid repeating the same navigation action in the application shell. A published run SHALL expose the complete result ZIP action beside the run title, show how many selected sample evidences it will include, and disable export until results are published. Section titles SHALL distinguish content from actions without relying on repeated decorative icon tiles.

#### Scenario: Navigate between workbench pages
- **WHEN** a user views a workbench page
- **THEN** each destination SHALL appear once in the primary navigation
- **AND** the application shell SHALL not duplicate a second link to the same destination

#### Scenario: Download a run package from the run heading
- **WHEN** a published run is open
- **THEN** the user SHALL be able to start a complete ZIP download beside the run title
- **AND** the control SHALL identify the selected evidence count and remain disabled while the run is not published

### Requirement: Long evaluation timeout configuration
The workbench SHALL allow the operator to configure the maximum duration of one model inference request and one complete evaluation run through environment variables, while preserving existing defaults when variables are absent.

#### Scenario: Full dataset evaluation exceeds default inference timeout
- **WHEN** the operator sets `IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS` to a valid positive integer for a full dataset run
- **THEN** the model runner allows an inference request to run for the configured number of seconds
- **AND** the worker continues to enforce its separately configured `IVIF_WORKER_RUN_TIMEOUT_SECONDS`

#### Scenario: Invalid model timeout configuration
- **WHEN** the operator sets `IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS` to a non-integer value
- **THEN** the application reports which configuration value is invalid
- **AND** it does not silently replace the value with an unrelated default
