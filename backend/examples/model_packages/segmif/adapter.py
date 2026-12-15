"""SegMiF fusion using the author's Mask2 and paired fusion/segmentation checkpoints."""

from hashlib import sha256
import json
from pathlib import Path
import sys


PACKAGE = Path(__file__).resolve().parent


def describe():
    return {"contexts": [json.loads((PACKAGE / "protocol.json").read_bytes())]}


def infer(request):
    import numpy as np
    from PIL import Image
    import torch

    source = PACKAGE / "source"
    sys.path.insert(0, str(source))
    from core.model_fusion import Fusion_Network3_ac, Network3

    device = torch.device(request["device"])
    protocol = json.loads((PACKAGE / "protocol.json").read_bytes())
    segmentation = Network3("mit_b3", len(protocol["classes"]), pretrained=False)
    segmentation.load_state_dict(torch.load(request["weight_path"], map_location="cpu"), strict=True)
    fusion = Fusion_Network3_ac()
    fusion.load_state_dict(torch.load(PACKAGE / "fusion.pth", map_location="cpu"), strict=True)
    segmentation.to(device).eval()
    fusion.to(device).eval()
    root, output = Path(request["data_root"]), Path(request["output_dir"])
    output.mkdir(parents=True, exist_ok=True)

    def image_tensor(asset, mode):
        with Image.open(root / asset["path"]) as image:
            array = np.asarray(image.convert(mode), dtype=np.float32).copy() / 255.0
        if array.ndim == 2:
            array = array[:, :, None]
        return torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0).to(device)

    results = []
    with torch.inference_mode():
        for sample in request["samples"]:
            vis = image_tensor(sample["visible"], "RGB")
            ir = image_tensor(sample["infrared"], "L")
            mask = image_tensor(sample["segmif_mask"], "RGB")
            if vis.shape[-2:] != ir.shape[-2:] or vis.shape[-2:] != mask.shape[-2:]:
                raise ValueError("SegMiF source and Mask2 dimensions differ")
            out0, out1 = segmentation.denoise_net.encoder.forward_fusion(mask)
            y = fusion(ir, vis, out0, out1)
            r, g, b = vis[:, 0:1], vis[:, 1:2], vis[:, 2:3]
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            cr, cb = (r - luminance) * 0.713 + 0.5, (b - luminance) * 0.564 + 0.5
            ycrcb = torch.cat((y, cr, cb), dim=1).permute(0, 2, 3, 1)
            matrix = vis.new_tensor([[1, 1, 1], [1.403, -0.714, 0], [0, -0.344, 1.773]])
            bias = vis.new_tensor([0, -0.5, -0.5])
            rgb = ((ycrcb + bias) @ matrix).clamp(0, 1)
            if not torch.isfinite(rgb).all():
                raise ValueError("SegMiF produced nonfinite pixels")
            pixels = (rgb[0].cpu().numpy() * 255).astype(np.uint8)
            low, high = int(pixels.min()), int(pixels.max())
            pixels = ((pixels.astype(np.float32) - low) * (255.0 / (high - low))
                      ).clip(0, 255).astype(np.uint8) if high > low else np.zeros_like(pixels)
            relative = f"fused/{sha256(sample['sample_key'].encode()).hexdigest()}.png"
            (output / "fused").mkdir(exist_ok=True)
            Image.fromarray(pixels, "RGB").save(output / relative)
            results.append({"sample_key": sample["sample_key"], "artifacts": {"fused_image": relative}})
    return {"samples": results}
