# SHIP adapter

The adapter uses the official `highOrderInteractionFusion` architecture and
the checkpoint located under each dataset-specific source package. Register
M3FD, FMB, and MSRS variants separately because their checkpoints have
different training provenance. Inference consumes the source pair, preserves
the visible chroma channels, and emits one RGB fused image per sample.
