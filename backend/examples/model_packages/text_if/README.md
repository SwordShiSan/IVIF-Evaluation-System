# Text-IF adapter

This adapter follows `test_from_dataset.py` with RGB visible and infrared inputs, the generic fusion prompt, the EMS-trained `text_fusion_power.pth` checkpoint, and the source script's clamp plus min-max output normalization. CLIP ViT-B/32 is loaded from the existing `CLIP_CACHE_DIR` cache; inference does not download weights.
