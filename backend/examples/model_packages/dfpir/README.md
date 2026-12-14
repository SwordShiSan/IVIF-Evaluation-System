# DFPIR adapter

This package adapts the repository's 5D checkpoint as an optional visible-light preprocessor for DDL-12. The run's explicit degradation condition selects the original prompt. Only the twelve visible-light conditions enabled by `test_5D_DFPIR.py` are accepted; IR degradation conditions are not supported by that reference test.

The adapter keeps the original image dimensions by padding only to the model's multiple-of-16 requirement and cropping the padding from its output. It uses the cached CLIP ViT-B/32 checkpoint from `CLIP_CACHE_DIR` and never downloads model assets at inference time.
