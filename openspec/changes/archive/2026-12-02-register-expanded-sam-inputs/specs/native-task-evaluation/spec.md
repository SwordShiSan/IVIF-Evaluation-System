## ADDED Requirements

### Requirement: Register expanded SAM assets and trace their consumption

The service SHALL support registering a catalog's SAM assets from expanded dataset directories and preserve each selected file's provenance. The MTFusion adapter SHALL record the verified bytes and semantic-injection stages for each successful sample.

#### Scenario: Run MTFusion with expanded SAM images

- GIVEN an expanded source-aligned SAM pair and a compatible MTFusion checkpoint
- WHEN the adapter performs a native forward pass
- THEN its sample evidence SHALL identify the digests of both consumed files and the semantic-injection stages that received the decoded tensors
