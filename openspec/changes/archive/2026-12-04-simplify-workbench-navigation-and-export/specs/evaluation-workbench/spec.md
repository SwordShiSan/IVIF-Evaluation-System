## ADDED Requirements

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
