## MODIFIED Requirements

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
