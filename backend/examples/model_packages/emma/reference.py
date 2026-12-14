"""Small wrapper around the MMIF-EMMA author's test.py inference path."""

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image
import torch

sys.path.insert(0, "/ivif/model")
from nets.Ufuser import Ufuser


def rgb_to_ycbcr(rgb_image):
    red = rgb_image[:, 0:1]
    green = rgb_image[:, 1:2]
    blue = rgb_image[:, 2:3]
    y = (0.299 * red + 0.587 * green + 0.114 * blue).clamp(0.0, 1.0)
    cr = ((red - y) * 0.713 + 0.5).clamp(0.0, 1.0).detach()
    cb = ((blue - y) * 0.564 + 0.5).clamp(0.0, 1.0).detach()
    return y, cb, cr


def ycbcr_to_rgb(y, cb, cr):
    ycrcb = torch.cat([y, cr, cb], dim=1)
    batch, channels, width, height = ycrcb.shape
    flat = ycrcb.transpose(1, 3).transpose(1, 2).reshape(-1, 3)
    matrix = torch.tensor(
        [[1.0, 1.0, 1.0], [1.403, -0.714, 0.0], [0.0, -0.344, 1.773]],
        dtype=y.dtype,
        device=y.device,
    )
    bias = torch.tensor([0.0 / 255, -0.5, -0.5], dtype=y.dtype, device=y.device)
    output = (flat + bias).mm(matrix)
    output = output.reshape(batch, width, height, channels).transpose(1, 3).transpose(2, 3)
    return output.clamp(0, 1.0)


def read_author_image(path, mode):
    image = cv2.imread(str(path)).astype("float32")
    if mode == "GRAY":
        return np.round(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
    if mode == "RGB":
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    raise ValueError(f"Unsupported image mode: {mode}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--infrared", required=True)
    parser.add_argument("--visible", required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--device", required=True)
    args = parser.parse_args()

    torch.backends.cudnn.deterministic = True
    device = torch.device(args.device)
    infrared = read_author_image(args.infrared, "GRAY")[None, None, ...] / 255
    visible = read_author_image(args.visible, "RGB")[None, ...] / 255
    visible = visible.transpose(0, 3, 1, 2)

    visible_y, visible_cb, visible_cr = rgb_to_ycbcr(torch.FloatTensor(visible))
    visible_cb = visible_cb.to(device)
    visible_cr = visible_cr.to(device)
    height, width = infrared.shape[2:]
    if height % 32 or width % 32:
        raise ValueError("This reference wrapper is scoped to the author's divisible-by-32 branch")

    model = Ufuser().to(device)
    state = torch.load(args.checkpoint, map_location=device)
    model.load_state_dict(state)
    model.eval()

    with torch.no_grad():
        fused_y = model(torch.FloatTensor(infrared).to(device), visible_y.to(device))
        fused_y = (fused_y - torch.min(fused_y)) / (torch.max(fused_y) - torch.min(fused_y))
        fused_rgb = ycbcr_to_rgb(fused_y, visible_cb, visible_cr)
        fused_rgb = fused_rgb.permute(0, 2, 3, 1)
        fused = np.squeeze((fused_rgb * 255).cpu().numpy()).astype(np.uint8)

    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(fused).save(destination, format="PNG")


if __name__ == "__main__":
    main()
