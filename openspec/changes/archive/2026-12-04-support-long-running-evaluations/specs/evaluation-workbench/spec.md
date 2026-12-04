## ADDED Requirements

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
