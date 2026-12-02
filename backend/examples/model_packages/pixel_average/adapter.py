"""Independent example package using integer pixel-average fusion."""

from hashlib import sha256
from pathlib import Path


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    import numpy as np
    from PIL import Image
    import torch

    def load(root, path, device):
        with Image.open(root / path) as image:
            return torch.from_numpy(np.array(image.convert("RGB"))).to(device=device, dtype=torch.int16)

    inputs = Path(request["data_root"])
    output = Path(request["output_dir"])
    device = torch.device(request["device"])
    (output / "fused").mkdir(exist_ok=True)
    results = []
    for sample in request["samples"]:
        key = sample["sample_key"]
        try:
            visible = load(inputs, sample["visible"]["path"], device)
            infrared = load(inputs, sample["infrared"]["path"], device)
            if visible.shape != infrared.shape:
                raise ValueError("Source images have different dimensions.")
            fused = torch.div(visible + infrared, 2, rounding_mode="floor")
            path = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
            Image.fromarray(fused.to(torch.uint8).cpu().numpy()).save(output / path)
            results.append({"sample_key": key, "artifacts": {"fused_image": path}})
        except (OSError, ValueError, RuntimeError) as error:
            results.append({"sample_key": key, "error": str(error)})
    return {"samples": results}
