# MMIF-EMMA few-shot reference

This directory is a source-verified example for the AI import agent. It is not a
published evaluation package. The checkpoint is intentionally not included; users
must provide the selected weight and its training provenance when importing it.

The example was parsed from the provided MMIF-EMMA source and tested on M3FD
`val/00048`. The official test script's M3FD checkpoint is `model/EMMA.pth`
(SHA-256 `04e8f2cbc5cab7ae7c5c84303109b7c8ac3bf031d861a6b2d4819eee7ed94e1f`).
The provided README does not establish its exact training split, so this import
was declared with unknown training provenance.

The adapter preserves the author's grayscale infrared decode, RGB visible decode,
one-channel visible luminance input, YCbCr chroma restoration, per-image luminance
min-max normalization, 32-pixel tiling branch, and 8-bit PNG output. The source
script pins `CUDA_VISIBLE_DEVICES=0`; the registered adapter instead follows the
requested device.

## Acceptance record

- DeepSeek model: `deepseek-flash`; import prompt: `import-17-langgraph`.
- The first real-sample attempt exposed a three-channel input passed to a
  one-channel encoder. The agent traced the failure to `Ufuser` and corrected the
  model input to visible Y; the second attempt succeeded on `cuda:3`.
- Isolated model ID: `c35fbcc5950068c83812c2fdad91c41136698b79d4c9829f7237f9ae86d3f456`.
- Persisted API run: `5475dd3792154ae98c8b2b774083e1c8`, M3FD `val/00048`, EN
  `6.648374275149335`, fused image 1024×768.
- The system output matched an isolated replay of the author's test path exactly:
  all 786,432 pixels matched, with maximum channel difference 0.
- Accepted adapter SHA-256:
  `a3451046e23b9d88a9c95fb782b443333de600a69a0d8d14b65629ac760e15c8`.

The report, CSV files, both output PNGs, and upload archive are retained in the
local validation folder `评测系统/运行产物/阶段8/local-validation/algorithm-intakes/emma-20261212/`.
