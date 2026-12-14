# ControlFusion adapter

`adapter.py` follows the repository's `test.py` path: RGB source tensors, the ViT-L/14@336px CLIP prompt, the `one.pth` / `both.pth` classifier route, and clipped RGB PNG output. The selected checkpoint and classifier files must be stored together in `pretrained_weights/`. Put the existing CLIP checkpoint in `CLIP_CACHE_DIR`; the adapter does not download it.

Only the six conditions listed in the repository's `test.py` use the joint `both` classifier and `both.pth`. All other conditions use the single-modality `one` classifier and `one.pth`, matching the reference script (which calls this route `vi`). Training provenance is unknown unless an operator binds a documented source to the exact checkpoint.
