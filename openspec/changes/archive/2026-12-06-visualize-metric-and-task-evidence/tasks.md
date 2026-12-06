## 1. Metric distribution visualization

- [x] 1.1 Extend the distribution response with a bounded finite-score density curve and cover constant/small/large samples.
- [x] 1.2 Add a reusable accessible SVG violin plot with median, IQR, score axis, and standalone SVG download.
- [x] 1.3 Add per-metric violin visualization to run details.
- [x] 1.4 Add compatible multi-run violin plots to result comparison and keep incompatible groups separate.

## 2. Task evidence browsing and exports

- [x] 2.1 Add a paginated task-sample review endpoint sourced from frozen run outputs.
- [x] 2.2 Place detection/segmentation evidence browsing near the top of run details with sample navigation.
- [x] 2.3 Add original-size task visualization PNGs for selected samples to result packages and their integrity index.
- [x] 2.4 Keep detector JSON, raw segmentation IDs, on-screen palette, and existing evidence behavior compatible.

## 3. Verification and delivery

- [x] 3.1 Add focused backend and frontend coverage for density, task browsing, overlays, and exports.
- [x] 3.2 Run the backend suite and frontend build/E2E checks that cover the affected flows.
- [x] 3.3 Update user documentation and validation notes; validate and archive the OpenSpec change.
- [x] 3.4 Deploy the reviewed release to the campus workbench and verify the tunnel entry point. Push the source change after OpenSpec archival.
