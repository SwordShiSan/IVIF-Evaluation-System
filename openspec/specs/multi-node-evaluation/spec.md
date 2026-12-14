# multi-node-evaluation Specification

## Purpose
TBD - created by archiving change select-evaluation-node-and-gpu. Update Purpose after archive.
## Requirements
### Requirement: Browser discovers and selects evaluation nodes
The system SHALL expose each configured node's health, compatible execution capabilities, and per-device GPU status to the workbench. The browser SHALL poll nodes independently, mark stale nodes offline, and recommend an eligible device from current telemetry. Each evaluation SHALL execute on exactly one node. CPU SHALL be available only as an explicit selection.

#### Scenario: Recommend an available GPU
- **WHEN** multiple compatible nodes report fresh GPU telemetry
- **THEN** the workbench recommends a device using free memory, utilization, and the node's queued work, and shows the node and device identity

#### Scenario: Node telemetry becomes stale
- **WHEN** a node has not returned a successful device poll within 30 seconds
- **THEN** the workbench marks it offline and does not recommend or submit new runs to it

#### Scenario: Explicit CPU selection
- **WHEN** the user chooses CPU
- **THEN** preview and submission target the selected node's CPU worker without automatically switching to a GPU

### Requirement: Evaluation requests are routed directly to the selected node
The browser SHALL send preview, submission, cancellation, and result requests directly to the selected or owning node. Node services SHALL bind only to loopback interfaces and SHALL accept browser API requests only from configured workbench origins with a valid short-lived node-scoped token. Nodes SHALL NOT call one another to schedule, submit, or execute runs.

#### Scenario: Submit to a selected node
- **WHEN** the user confirms a valid preview for a node
- **THEN** the browser submits the frozen request directly to that node and stores the node identity with the run reference

#### Scenario: Node is unavailable at submission
- **WHEN** the selected node is offline or its token is invalid
- **THEN** submission fails visibly and the browser does not silently move the run to another node

#### Scenario: Untrusted origin or token
- **WHEN** a browser request uses an unconfigured origin or missing, expired, or wrong-node token
- **THEN** the node API rejects the request

### Requirement: Queued runs remain bound to one node and device
The system SHALL preserve the selected node and CUDA device for the lifetime of a queued or running task. A node worker SHALL recheck its assigned device before claiming work, and SHALL allow no more than one active evaluation per GPU. If the selected GPU is busy, work SHALL remain queued on that node until the GPU is available or the user cancels the queued run. The worker SHALL record the actual node and GPU UUID in the frozen run result.

#### Scenario: Selected GPU is busy
- **WHEN** the user submits a run to a compatible but currently busy GPU
- **THEN** the run remains queued on that node until the GPU can accept work

#### Scenario: Cancel queued run
- **WHEN** the user cancels a run whose status is QUEUED
- **THEN** the node marks that run CANCELLED and no worker executes it

#### Scenario: Reject cancellation after execution starts
- **WHEN** the user requests cancellation after a run is RUNNING
- **THEN** the node rejects the queued-only cancellation request and leaves the run status unchanged

#### Scenario: Prevent same-GPU overlap
- **WHEN** two worker slots attempt to start runs on the same GPU
- **THEN** the node permits only one run to claim that device while allowing runs on other GPUs to proceed

### Requirement: Node catalogs and run history remain attributable
All nodes SHALL reference the shared NAS model and dataset assets while maintaining node-local run state. Catalog metadata needed by a node SHALL be synchronized before that node is eligible for a catalog version. The workbench SHALL identify a run's owning node and route its detail, evidence, and exports to that node. Cross-node comparisons SHALL require matching dataset manifests, scopes, sample sets, and metric protocols.

#### Scenario: Catalog release is not synchronized
- **WHEN** a node has not acknowledged the selected catalog version
- **THEN** that node is excluded from recommendations for evaluations using that version

#### Scenario: Open a remote-node result
- **WHEN** the user opens a run stored by another node
- **THEN** the workbench requests its detail and exports from the owning node and displays its hardware provenance

#### Scenario: Compare incompatible runs
- **WHEN** selected runs differ in dataset manifest, scope, samples, or metric protocol
- **THEN** the workbench refuses to combine their scores and identifies the mismatched protocol field

### Requirement: Evaluation runtime state stays on the authorized NAS
The deployed Python environment, node state databases, runtime caches, temporary files, and application logs SHALL reside under the authorized NAS project directory. Migration of existing state SHALL preserve run records and outputs and SHALL pass SQLite integrity, locking, and restore checks before cutover. Each node SHALL use its own SQLite database.

#### Scenario: State migration is verified before cutover
- **WHEN** the existing server state is copied to the NAS location
- **THEN** the deployment verifies SQLite integrity, run and artifact hashes, locking behavior, and restoration before starting the NAS-backed service

#### Scenario: Shared NAS paths are unavailable
- **WHEN** a node cannot access required NAS runtime or asset directories
- **THEN** the node reports not-ready and does not accept new evaluations
