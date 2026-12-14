"""Evaluation adapter for DeFusion (Fusion from Decomposition, ECCV 2022)."""

from hashlib import sha256
from pathlib import Path
import sys


def describe():
    return {"inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}


def _rgb2ycbcr(rgb):
    # test.py:19-39
    import torch
    R = rgb[:, 0:1]
    G = rgb[:, 1:2]
    B = rgb[:, 2:3]
    Y = 0.299 * R + 0.587 * G + 0.114 * B
    Cr = (R - Y) * 0.713 + 0.5
    Cb = (B - Y) * 0.564 + 0.5
    Y = Y.clamp(0.0, 1.0)
    Cr = Cr.clamp(0.0, 1.0).detach()
    Cb = Cb.clamp(0.0, 1.0).detach()
    return Y, Cb, Cr


def _ycbcr2rgb(Y, Cb, Cr):
    # test.py:42-61
    import torch
    ycrcb = torch.cat([Y, Cr, Cb], dim=1)
    B, C, W, H = ycrcb.shape
    im_flat = ycrcb.transpose(1, 3).transpose(1, 2).reshape(-1, 3)
    mat = torch.tensor([[1.0, 1.0, 1.0], [1.403, -0.714, 0.0], [0.0, -0.344, 1.773]],
                       dtype=Y.dtype, device=Y.device)
    bias = torch.tensor([0.0 / 255, -0.5, -0.5], dtype=Y.dtype, device=Y.device)
    temp = (im_flat + bias).mm(mat)
    out = temp.reshape(B, W, H, C).transpose(1, 3).transpose(2, 3)
    return out.clamp(0, 1.0)


def infer(request):
    import numpy as np
    import torch
    import torch.nn.functional as F
    from PIL import Image
    from torchvision.transforms.functional import to_tensor

    source_root = Path(__file__).resolve().parent / "source"
    if str(source_root) not in sys.path:
        sys.path.insert(0, str(source_root))
    from models.UCTestShareModelProCommon import UCTestSharedNetPro

    device = torch.device(request["device"])
    weight_path = Path(request["weight_path"])
    if not weight_path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {weight_path}")

    checkpoint = torch.load(str(weight_path), map_location="cpu")
    state_dict = checkpoint["state_dict"]
    model = UCTestSharedNetPro()
    model.load_state_dict(state_dict, strict=True)
    del checkpoint, state_dict
    model.to(device)
    model.eval()

    data_root = Path(request["data_root"])
    output_root = Path(request["output_dir"])
    output_root.mkdir(parents=True, exist_ok=True)
    fused_root = output_root / "fused"
    fused_root.mkdir(exist_ok=True)

    def resolve(rel):
        p = Path(rel)
        return p if p.is_absolute() else data_root / p

    padding_number = 16
    results = []
    with torch.no_grad():
        for sample in request["samples"]:
            key = sample["sample_key"]
            try:
                with Image.open(resolve(sample["infrared"]["path"])) as im:
                    o_img = to_tensor(im.convert("L").convert("RGB")).unsqueeze(0)
                with Image.open(resolve(sample["visible"]["path"])) as im:
                    u_img = to_tensor(im.convert("RGB")).unsqueeze(0)

                u_img, cb, cr = _rgb2ycbcr(u_img)
                u_img = torch.cat((u_img, u_img, u_img), dim=1)

                o_img = F.pad(o_img, (padding_number,) * 4, mode="reflect")
                u_img = F.pad(u_img, (padding_number,) * 4, mode="reflect")
                o_img = o_img.to(device)
                u_img = u_img.to(device)
                cb = cb.to(device)
                cr = cr.to(device)

                _, _, _, fusion_part = model(o_img, u_img)

                fusion_part = fusion_part[:, :, padding_number:-padding_number,
                                          padding_number:-padding_number]
                recover = fusion_part.clamp(0, 1)[:, :1, :, :]
                recover = _ycbcr2rgb(recover, cb, cr)[0]

                rgb = recover.detach().cpu().numpy().transpose(1, 2, 0)
                if not np.isfinite(rgb).all():
                    raise ValueError("DeFusion returned a nonfinite image tensor.")
                rgb = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)

                rel_out = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
                Image.fromarray(rgb).save(output_root / rel_out)
                results.append({"sample_key": key, "artifacts": {"fused_image": rel_out}})
            except (OSError, ValueError, RuntimeError) as error:
                results.append({"sample_key": key, "error": str(error)})

    return {"samples": results}
