## MODIFIED Requirements

### Requirement: Dataset and scope registration

The system SHALL support operator-published dataset versions with deterministic scope manifests. The existing fixed dataset definitions MAY seed legacy catalog entries, but the public dataset list and sample APIs SHALL resolve published manifests dynamically instead of requiring membership in a hard-coded Python tuple. Existing schema-v1 manifests and dataset IDs SHALL remain valid.

#### Scenario: Discover a newly published dataset
- **GIVEN** a dataset version is published with a valid manifest under the configured catalog
- **WHEN** a client requests the dataset catalog
- **THEN** the dataset and its scopes appear without adding a new Python `DatasetSpec`

#### Scenario: Reject an unpublished draft from evaluation
- **GIVEN** a valid-looking manifest exists for an unpublished dataset version
- **WHEN** the ordinary catalog or run-preview endpoint is requested
- **THEN** the draft is not exposed or accepted for evaluation

### Requirement: Dataset task eligibility

The application SHALL apply published dataset task eligibility consistently in catalog responses, sample responses, preflight, and run submission. LLVIP SHALL expose only fusion and IQA metrics regardless of deployment inventory. DDL-12 SHALL expose IQA only. Newly published task datasets SHALL expose task metrics only when an evaluator compatible with the ordered class and label protocol is registered.

#### Scenario: Dynamic dataset task compatibility
- **GIVEN** a published dataset has ordered classes and valid labels but no compatible evaluator
- **WHEN** a client requests eligible metrics
- **THEN** fusion and IQA remain available when declared
- **AND** detection or segmentation is omitted with an explanatory reason
