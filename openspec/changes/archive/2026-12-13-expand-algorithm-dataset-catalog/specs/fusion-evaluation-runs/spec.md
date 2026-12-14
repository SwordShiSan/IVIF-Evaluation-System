## MODIFIED Requirements

### Requirement: Register and resolve model outputs

The service SHALL register immutable model package versions and resolve only published versions for new evaluation previews. It SHALL select providers from declared required inputs and produced artifacts, compatible dataset/task protocols, and ordered class IDs without algorithm-name-specific branching. Existing registered model IDs SHALL continue to resolve for historical runs.

#### Scenario: Use a published capability version
- **GIVEN** a published package declares its inputs, outputs, and compatible task protocols
- **WHEN** a run requests image or task artifacts
- **THEN** the planner selects a compatible provider chain and records the package version and digests

#### Scenario: Preserve a retired model in history
- **GIVEN** a model package version is retired after a run completed
- **WHEN** the historical run is opened
- **THEN** its frozen package metadata and evidence remain readable
- **AND** new previews cannot select that retired version
