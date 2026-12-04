## ADDED Requirements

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
The offline report SHALL include metric status and score rows for each selected sample. Detection evidence SHALL include sample-level TP/FP/FN matching details at the frozen IoU threshold, alongside its image overlay and the dataset-level class metrics.

#### Scenario: Inspect an exported detection sample
- **WHEN** a selected detection sample is included in an offline report
- **THEN** the report SHALL show its per-metric outcomes and matched, unmatched-prediction, and unmatched-target rows
- **AND** the displayed match protocol SHALL identify the IoU threshold
