## ADDED Requirements

### Requirement: Compare metric distributions with exportable violin plots

The workbench SHALL provide finite-score density data for metric distributions and SHALL display a violin plot for compatible completed runs selected for comparison. The chart SHALL preserve the selected metric, condition, run names, score scale, and quartile markers, and SHALL be downloadable as an SVG.

#### Scenario: Compare compatible metric distributions

- **WHEN** two or more completed runs share the comparison protocol for a selected metric and condition
- **THEN** the comparison page shows one violin for each compatible run
- **AND** each violin represents finite per-sample scores and marks the median and interquartile range
- **AND** the chart identifies the metric direction and can be downloaded as SVG

#### Scenario: Selected runs have incompatible protocols

- **WHEN** selected runs cannot be ranked together under the frozen comparison protocol
- **THEN** their distributions are not presented as one comparable group
- **AND** the page retains the existing incompatibility explanations

#### Scenario: A metric has too few distinct finite values

- **WHEN** a distribution has fewer than two distinct finite score values
- **THEN** the chart shows its valid score marker or reports that a violin shape cannot be estimated
- **AND** failed, undefined, and infinite scores remain excluded from the density and visible in status counts

### Requirement: Make downstream task visual evidence directly discoverable

The run detail page SHALL show a paginated sample browser for completed detection and segmentation runs without requiring a metric drill-down. It SHALL display the selected sample's fused image with task outputs and provide original prediction downloads and exportable visualization images.

#### Scenario: Browse detection evidence

- **WHEN** a user opens a completed detection run
- **THEN** a visible task evidence section offers samples from that run
- **AND** the selected sample shows detection predictions and ground-truth boxes over its fused image
- **AND** the user can download prediction JSON and the original-size annotated image

#### Scenario: Browse segmentation evidence

- **WHEN** a user opens a completed segmentation run
- **THEN** a visible task evidence section offers samples from that run
- **AND** the selected sample shows its predicted class mask over the fused image and allows comparison with the ground-truth mask
- **AND** the user can download the class-ID mask and an annotated image

#### Scenario: Export selected task evidence

- **WHEN** selected sample evidence is added to a result package
- **THEN** the package contains the raw task prediction and a task visualization image for each selected sample
- **AND** its evidence index identifies the visualization by sample key, kind, byte count, and SHA-256
