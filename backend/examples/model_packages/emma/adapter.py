import os
import sys
import numpy as np
import cv2
import torch

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "source")
if not os.path.isdir(_SRC):
    _SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from nets.Ufuser import Ufuser  # noqa: E402


def _rgb2ycbcr(rgb_image):
    R = rgb_image[:, 0:1]
    G = rgb_image[:, 1:2]
    B = rgb_image[:, 2:3]
    Y = 0.299 * R + 0.587 * G + 0.114 * B
    Cr = (R - Y) * 0.713 + 0.5
    Cb = (B - Y) * 0.564 + 0.5
    Y = Y.clamp(0.0, 1.0)
    Cr = Cr.clamp(0.0, 1.0).detach()
    Cb = Cb.clamp(0.0, 1.0).detach()
    return Y, Cb, Cr


def _ycbcr2rgb(Y, Cb, Cr):
    ycrcb = torch.cat([Y, Cr, Cb], dim=1)
    B, C, W, H = ycrcb.shape
    im_flat = ycrcb.transpose(1, 3).transpose(1, 2).reshape(-1, 3)
    mat = torch.tensor([[1.0, 1.0, 1.0],
                        [1.403, -0.714, 0.0],
                        [0.0, -0.344, 1.773]], dtype=Y.dtype, device=Y.device)
    bias = torch.tensor([0.0 / 255, -0.5, -0.5], dtype=Y.dtype, device=Y.device)
    temp = (im_flat + bias).mm(mat)
    out = temp.reshape(B, W, H, C).transpose(1, 3).transpose(2, 3)
    return out.clamp(0, 1.0)


def _read_gray(path):
    img_bgr = cv2.imread(path)
    if img_bgr is None:
        raise FileNotFoundError(path)
    img_bgr = img_bgr.astype('float32')
    return np.round(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY))


def _read_rgb(path):
    img_bgr = cv2.imread(path)
    if img_bgr is None:
        raise FileNotFoundError(path)
    img_bgr = img_bgr.astype('float32')
    return cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)


def _resolve(data_root, path):
    if os.path.isabs(path):
        return path
    return os.path.join(data_root, path)


def describe(request=None):
    # EMMA's native forward path only consumes the source pair and emits a
    # fused image. It has no M3FD-specific task head, so it is dataset agnostic.
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    device = torch.device(request["device"])
    samples = request["samples"]
    data_root = request["data_root"]
    output_dir = request["output_dir"]
    weight_path = request["weight_path"]

    if not os.path.isfile(weight_path):
        raise FileNotFoundError(weight_path)

    model = Ufuser()
    state = torch.load(weight_path, map_location="cpu")
    if isinstance(state, dict) and "state_dict" in state and not any(
            k.startswith(("V_en_1", "I_en_1", "last")) for k in state.keys()):
        state = state["state_dict"]
    model.load_state_dict(state, strict=True)
    model = model.to(device)
    model.eval()

    os.makedirs(output_dir, exist_ok=True)
    results = []

    with torch.no_grad():
        for sample in samples:
            ir_path = _resolve(data_root, sample["infrared"]["path"])
            vi_path = _resolve(data_root, sample["visible"]["path"])

            IR = _read_gray(ir_path)[np.newaxis, np.newaxis, ...] / 255
            VI = _read_rgb(vi_path)[np.newaxis, ...] / 255
            VI = VI.transpose(0, 3, 1, 2)

            VI_t = torch.FloatTensor(VI)
            VI_Y, VI_CB, VI_CR = _rgb2ycbcr(VI_t)
            VI_CB = VI_CB.to(device)
            VI_CR = VI_CR.to(device)

            h, w = IR.shape[2:]
            h1 = h - h % 32
            w1 = w - w % 32
            h2 = h % 32
            w2 = w % 32

            if h1 == h and w1 == w:
                ir = torch.FloatTensor(IR).to(device)
                vi = VI_Y.to(device)
                data_Fuse = model(ir, vi)
                data_Fuse = (data_Fuse - torch.min(data_Fuse)) / (
                    torch.max(data_Fuse) - torch.min(data_Fuse))
                data_Fuse = _ycbcr2rgb(data_Fuse, VI_CB, VI_CR)
                data_Fuse = data_Fuse.permute(0, 2, 3, 1)
                fused_image = np.squeeze((data_Fuse * 255).cpu().numpy()).astype(np.uint8)
            else:
                fused_temp = np.zeros((h, w), dtype=np.float32)
                ir_temp = torch.FloatTensor(IR)[:, :, :h1, :w1].to(device)
                vi_temp = VI_Y[:, :, :h1, :w1].to(device)
                data_Fuse = model(ir_temp, vi_temp)
                fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                fused_temp[:h1, :w1] = fused_image

                if w1 != w:
                    ir_temp = torch.FloatTensor(IR)[:, :, :h1, -w1:].to(device)
                    vi_temp = VI_Y[:, :, :h1, -w1:].to(device)
                    data_Fuse = model(ir_temp, vi_temp)
                    fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                    fused_temp[:h1, -w2:] = fused_image[:, -w2:]

                if h1 != h:
                    ir_temp = torch.FloatTensor(IR)[:, :, -h1:, :w1].to(device)
                    vi_temp = VI_Y[:, :, -h1:, :w1].to(device)
                    data_Fuse = model(ir_temp, vi_temp)
                    fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                    fused_temp[-h2:, :w1] = fused_image[-h2:, :]

                if h1 != h and w1 != w:
                    ir_temp = torch.FloatTensor(IR)[:, :, -h1:, -w1:].to(device)
                    vi_temp = VI_Y[:, :, -h1:, -w1:].to(device)
                    data_Fuse = model(ir_temp, vi_temp)
                    fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                    fused_temp[-h2:, -w2:] = fused_image[-h2:, -w2:]

                fused_temp = (fused_temp - np.min(fused_temp)) / (
                    np.max(fused_temp) - np.min(fused_temp))
                fused_temp = _ycbcr2rgb(
                    torch.FloatTensor(fused_temp).unsqueeze(0).unsqueeze(0).to(device),
                    VI_CB, VI_CR).permute(0, 2, 3, 1)
                fused_image = np.squeeze((fused_temp.cpu().numpy()) * 255).astype(np.uint8)

            rel = os.path.join("fused", str(sample["sample_key"]) + ".png")
            abs_out = os.path.join(output_dir, rel)
            os.makedirs(os.path.dirname(abs_out), exist_ok=True)
            cv2.imwrite(abs_out, cv2.cvtColor(fused_image, cv2.COLOR_RGB2BGR))

            results.append({
                "sample_key": sample["sample_key"],
                "artifacts": {"fused_image": rel},
            })

    return {"samples": results}
