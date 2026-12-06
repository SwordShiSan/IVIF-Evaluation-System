## MODIFIED Requirements

### Requirement: Preserve frozen run purpose and phase progress
Each submitted evaluation SHALL freeze its purpose in the run snapshot, and the run store SHALL expose lease-fenced phase progress without changing its frozen model, samples, metric protocol, or device.

#### Scenario: Submit a run
- **WHEN** a user submits a run without specifying its purpose
- **THEN** the run snapshot records `evaluation`
- **WHEN** a user submits an acceptance run
- **THEN** the run snapshot records `acceptance`

#### Scenario: Update a worker phase
- **WHEN** an active worker advances to another stage
- **THEN** its phase, phase index/count, and timestamp are persisted under its current lease token
- **AND** a stale token cannot update the run
