# fusion-evaluation-runs Specification

## Purpose
TBD - created by archiving change run-fusion-evaluations. Update Purpose after archive.
## Requirements
### Requirement: Register and resolve model outputs

The service SHALL register local model packages and select compatible providers for requested outputs.

#### Scenario: Native outputs satisfy multiple metrics

- GIVEN a package produces a fused image and a compatible native prediction
- WHEN the applicable metrics request those outputs in the same context
- THEN the plan SHALL request both outputs from one invocation

### Requirement: Execute a frozen run

The API and worker SHALL preserve the verified dataset version, input and model digests, device, requested metrics and seed for each run.

#### Scenario: Retry a submission

- GIVEN a submission has already been accepted with an idempotency key
- WHEN the same request is submitted again
- THEN the service SHALL return the existing run identifier

#### Scenario: A requested input changes

- GIVEN a run has frozen the digest of a source image
- WHEN its actual bytes differ
- THEN the worker SHALL report the discrepancy without evaluating the changed image

### Requirement: Publish complete metric coverage

The worker SHALL calculate eligible Python reference metrics and export per-sample and aggregate results with scope, device and result status.

#### Scenario: Evaluate a degradation group

- GIVEN an IQA-only DDL-12 scope with a selected condition
- WHEN its fused images are available
- THEN the worker SHALL evaluate the six requested IQA metrics and preserve the condition in the CSV

#### Scenario: An output or metric resource is unavailable

- GIVEN a planned metric cannot receive its input or initialize its resource
- WHEN the service detects the failure
- THEN it SHALL report the reason and retain the planned denominator
