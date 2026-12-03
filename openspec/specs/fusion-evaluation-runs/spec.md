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

The API and worker SHALL preserve the verified dataset version, input and model digests, device, requested metrics and seed for each run. Worker attempts SHALL have a renewable lease and fencing token. An expired attempt SHALL be recoverable within a bounded retry policy, and only the current owner SHALL publish its output directory or terminal result.

#### Scenario: Recover a worker interruption

- GIVEN a run is RUNNING and its worker stops renewing the lease
- WHEN another worker claims the expired run within the retry limit
- THEN it SHALL use the same frozen snapshot, receive a new attempt number and fencing token, and write to an isolated attempt directory

#### Scenario: Reject a stale worker

- GIVEN a worker has lost its lease after another worker reclaimed the run
- WHEN the stale worker finishes inference
- THEN its artifacts and terminal status SHALL NOT replace or finalize the current attempt

#### Scenario: Exhaust retry attempts

- GIVEN every allowed attempt expires or fails before publishing
- WHEN recovery observes that the attempt limit is reached
- THEN the run SHALL reach a terminal FAILED state with its last recovery reason and attempt count

### Requirement: Publish complete metric coverage

The worker SHALL calculate eligible Python reference metrics and export per-sample and aggregate results with scope, device and result status. Each successful publication SHALL reference one immutable attempt output directory; older run records without an output-directory reference SHALL retain the legacy output path.

#### Scenario: Preserve earlier run downloads

- GIVEN a completed record from before lease-aware publication
- WHEN a user requests its CSV or image evidence
- THEN the service SHALL resolve the legacy `runs/<run-id>` path as before
