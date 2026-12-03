## ADDED Requirements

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
