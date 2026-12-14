# ai-evaluation Specification

## Purpose
TBD - created by archiving change add-ai-algorithm-import-and-analysis. Update Purpose after archive.
## Requirements
### Requirement: AI algorithm import
The system SHALL validate generated adapters in an isolated runner before publishing them. The system prompt SHALL remain algorithm-agnostic, and optional user source guidance SHALL be sent separately from the structured training declaration.

#### Scenario: Import native model
- **WHEN** a user submits source, weights and training provenance
- **THEN** the job reports validation status and publishes a model only after a successful real-sample check

#### Scenario: Parse an algorithm with optional source guidance
- **WHEN** a user provides optional notes about the test entrypoint, inference path, config, or weight location
- **THEN** the system combines that user description with its generic parsing instructions in separate system and user messages
- **AND** the system passes the structured training declaration to the AI without inferring training provenance from free text

#### Scenario: Use retrieved cross-algorithm examples
- **WHEN** the importer has a source-verified example whose input, checkpoint, or entrypoint pattern matches the uploaded project
- **THEN** it sends no more than two examples with the user message, separately from the algorithm-agnostic system prompt
- **AND** it instructs the model to follow the uploaded source whenever an example differs

#### Scenario: Import with unknown training provenance
- **WHEN** a user explicitly marks a checkpoint's training source as unknown
- **THEN** the system may validate and register the model for standalone evaluation with that provenance status retained
- **AND** the comparison service rejects a fairness comparison until the training provenance is clarified

#### Scenario: Repair generated adapter after a failed test
- **WHEN** a generated adapter fails syntax, isolated interface, artifact, or real-sample metric validation
- **THEN** the system records the failed attempt, sends actionable diagnostics and the prior candidate back to DeepSeek, and automatically generates and retests a corrected candidate up to five times
- **AND** the user can see each attempt and its validation error while the job is running or after it finishes
- **AND** no model record is created unless every requested sample, metric, and declared task context passes validation

#### Scenario: Stop when validation infrastructure is unavailable
- **WHEN** the validation runner, requested metric resources, device, or frozen test inputs are unavailable
- **THEN** the system stops the repair loop, reports the environmental or input blocker, and leaves the candidate unregistered

### Requirement: Evidence-based analysis
The system SHALL retain training provenance and validate AI evidence references.

#### Scenario: Compare Ours against another run
- **WHEN** the user requests comparison analysis
- **THEN** the system identifies compatible ranks and reports protocol differences with evidence
