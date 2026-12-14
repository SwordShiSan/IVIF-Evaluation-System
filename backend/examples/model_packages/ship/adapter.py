"""Evaluation adapter for SHIP highOrderInteractionFusion checkpoints."""

from hashlib import sha256
from pathlib import Path
import random
import sys


def describe():
    return {"inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}


def _rgb2ycbcr(rgb):
    R, G, B = rgb[:, 0:1], rgb[:, 1:2], rgb[:, 2:3]
    Y = 0.299 * R + 0.587 * G + 0.114 * B
    Cr = (R - Y) * 0.713 + 0.5
    Cb = (B - Y) * 0.564 + 0.5
    return Y.clamp(0.0, 1.0), Cb.clamp(0.0, 1.0), Cr.clamp(0.0, 1.0)


def _ycbcr2rgb(Y, Cb, Cr):
    import torch

    ycrcb = torch.cat([Y, Cr, Cb], dim=1)
    batch, channels, height, width = ycrcb.shape
    im_flat = ycrcb.transpose(1, 3).transpose(1, 2).reshape(-1, 3)
    matrix = torch.tensor(
        [[1.0, 1.0, 1.0], [1.403, -0.714, 0.0], [0.0, -0.344, 1.773]],
        dtype=Y.dtype,
        device=Y.device,
    )
    bias = torch.tensor([0.0, -0.5, -0.5], dtype=Y.dtype, device=Y.device)
    rgb = (im_flat + bias).mm(matrix)
    return rgb.reshape(batch, height, width, channels).transpose(1, 3).transpose(2, 3).clamp(0, 1)


def _set_seed(seed, device):
    import numpy as np
    import torch

    try:
        seed = int(seed)
    except (TypeError, ValueError):
        seed = 0
    seed %= 2**32
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if device.type == "cuda":
        torch.cuda.manual_seed_all(seed)


def _set_current_device(torch, device):
    """Make third-party `.cuda()` allocations follow the selected GPU."""
    if device.type == "cuda":
        torch.cuda.set_device(device)


def infer(request):
    import numpy as np
    import torch
    from PIL import Image
    from torchvision.transforms.functional import to_tensor

    package_root = Path(__file__).resolve().parent
    source_root = package_root / "source"
    if not source_root.is_dir():
        source_root = package_root
    if str(source_root) not in sys.path:
        sys.path.insert(0, str(source_root))
    from basicsr.archs.highOrderInteractionFusion_arch import highOrderInteractionFusion

    device = torch.device(request["device"])
    _set_current_device(torch, device)
    weight_path = Path(request["weight_path"])
    if not weight_path.is_file():
        raise FileNotFoundError(f"SHIP checkpoint not found: {weight_path}")

    checkpoint = torch.load(str(weight_path), map_location="cpu")
    if isinstance(checkpoint, dict) and "params_ema" in checkpoint:
        state_dict = checkpoint["params_ema"]
    elif isinstance(checkpoint, dict) and "params" in checkpoint:
        state_dict = checkpoint["params"]
    elif isinstance(checkpoint, dict) and "state_dict" in checkpoint:
        state_dict = checkpoint["state_dict"]
    else:
        state_dict = checkpoint
    model = highOrderInteractionFusion(vis_channels=1, inf_channels=1, n_feat=16)
    model.load_state_dict(state_dict, strict=True)
    model = model.to(device).eval()

    data_root = Path(request["data_root"])
    output_root = Path(request["output_dir"])
    (output_root / "fused").mkdir(parents=True, exist_ok=True)

    def resolve(relative):
        path = Path(relative)
        return path if path.is_absolute() else data_root / path

    results = []
    with torch.inference_mode():
        for sample in request["samples"]:
            key = sample["sample_key"]
            with Image.open(resolve(sample["visible"]["path"])) as image:
                visible = to_tensor(image.convert("RGB")).unsqueeze(0)
            with Image.open(resolve(sample["infrared"]["path"])) as image:
                infrared = to_tensor(image.convert("L")).unsqueeze(0)
            if visible.shape[-2:] != infrared.shape[-2:]:
                raise ValueError(f"Source dimensions differ for {key}")

            visible_y, cb, cr = _rgb2ycbcr(visible)
            visible_y = visible_y.repeat(1, 3, 1, 1).to(device)
            infrared, cb, cr = infrared.to(device), cb.to(device), cr.to(device)
            _set_seed(sample.get("seed", request.get("seed", 0)), device)
            fused_y = model(visible_y, infrared).clamp(0, 1)
            rgb = _ycbcr2rgb(fused_y, cb, cr)[0].cpu().numpy().transpose(1, 2, 0)
            if not np.isfinite(rgb).all():
                raise ValueError(f"SHIP returned a nonfinite image for {key}")
            output = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
            relative = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
            Image.fromarray(output, mode="RGB").save(output_root / relative)
            results.append({"sample_key": key, "artifacts": {"fused_image": relative}})

    return {"samples": results}
