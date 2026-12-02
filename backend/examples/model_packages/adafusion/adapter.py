"""Evaluation adapter for the local AdaFusion3 checkpoint."""

from hashlib import sha256
from pathlib import Path


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    # Keep heavy dependencies out of describe() so catalog discovery stays inexpensive.
    from argparse import Namespace
    import numpy as np
    from PIL import Image
    import torch
    from torchvision.transforms.functional import to_tensor
    from model.AdaFusion import AdaFusion

    device = torch.device(request["device"])
    if device.type == "cuda":
        torch.cuda.set_device(device)
    with torch.serialization.safe_globals([Namespace]):
        checkpoint = torch.load(request["weight_path"], map_location="cpu",
                                weights_only=True, mmap=True)
    model = AdaFusion()
    model.load_state_dict(checkpoint["model"], strict=True)
    del checkpoint
    model.to(device).eval()
    inputs = Path(request["data_root"])
    output = Path(request["output_dir"])
    (output / "fused").mkdir(exist_ok=True)
    results = []
    with torch.no_grad():
        for sample in request["samples"]:
            key = sample["sample_key"]
            try:
                with Image.open(inputs / sample["visible"]["path"]) as visible_image:
                    visible = to_tensor(visible_image.convert("RGB")).unsqueeze(0).to(device)
                with Image.open(inputs / sample["infrared"]["path"]) as infrared_image:
                    infrared = to_tensor(infrared_image.convert("RGB")).unsqueeze(0).to(device)
                if any(length % 8 for length in visible.shape[-2:]):
                    raise ValueError("AdaFusion requires both original image dimensions to be divisible by 8.")
                torch.manual_seed(sample["seed"])
                fused, _ = model(visible, infrared)
                rgb = fused.squeeze(0).cpu().numpy().transpose(1, 2, 0)
                if not np.isfinite(rgb).all():
                    raise ValueError("AdaFusion returned a nonfinite image tensor.")
                rgb = np.clip(rgb * 255, 0, 255).astype(np.uint8)
                path = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
                Image.fromarray(rgb).save(output / path)
                results.append({"sample_key": key, "artifacts": {"fused_image": path}})
            except (OSError, ValueError, RuntimeError) as error:
                results.append({"sample_key": key, "error": str(error)})
    return {"samples": results}
