"""Independent example package using integer pixel-average fusion."""

from hashlib import sha256
from pathlib import Path


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    import numpy as np
    from PIL import Image

    inputs = Path(request["data_root"])
    output = Path(request["output_dir"])
    device = request["device"]
    (output / "fused").mkdir(parents=True, exist_ok=True)
    results = []
    torch = None
    if device != "cpu":
        import torch as torch_module
        torch = torch_module
        torch_device = torch.device(device)

    def load(path):
        with Image.open(inputs / path) as image:
            pixels = np.array(image.convert("RGB"), dtype=np.uint8)
        if torch is None:
            return pixels
        return torch.from_numpy(pixels).to(device=torch_device, dtype=torch.int16)

    for sample in request["samples"]:
        key = sample["sample_key"]
        try:
            visible = load(sample["visible"]["path"])
            infrared = load(sample["infrared"]["path"])
            if visible.shape != infrared.shape:
                raise ValueError("Source images have different dimensions.")
            if torch is None:
                fused = ((visible.astype(np.uint16) + infrared.astype(np.uint16)) // 2).astype(np.uint8)
            else:
                fused = torch.div(visible + infrared, 2, rounding_mode="floor")
            path = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
            pixels = fused if torch is None else fused.to(torch.uint8).cpu().numpy()
            Image.fromarray(pixels).save(output / path)
            results.append({"sample_key": key, "artifacts": {"fused_image": path}})
        except (OSError, ValueError, RuntimeError) as error:
            results.append({"sample_key": key, "error": str(error)})
    return {"samples": results}
