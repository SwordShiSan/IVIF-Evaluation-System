"""Optional DFPIR restoration of the selected source modality."""

import hashlib
import inspect
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def describe():
    return {"contexts": [{"id": f"dfpir-{modality}", "dataset_id": "ddl-12", "classes": [],
                           "inputs": [modality], "artifacts": [f"enhanced_{modality}"]}
                          for modality in ("visible", "infrared")]}


def _prompt(condition):
    prompts = {
        "VI_Noise": "Gaussian noise with a standard deviation of 25",
        "VI_Over_exposure": "Hazy degradation with normal haze",
        "VI_Blur": "Blur degradation with motion blur",
        "VI_Haze": "Hazy degradation with normal haze",
        "VI_Rain": "Rain degradation with rain lines",
        "VI_Low_light": "Lowlight degradation",
        "VI_Haze_Low": "Lowlight degradation",
        "VI_Noise_Low": "Gaussian noise with a standard deviation of 25",
        "VI_Rain_Haze": "Rain degradation with rain lines",
        "llsn": "Lowlight degradation",
        "oelc": "Hazy degradation with normal haze",
        "rhrn": "Rain degradation with rain lines",
        # The 5D checkpoint has no stripe/contrast prompt. These are explicit
        # approximations for exploratory infrared restoration.
        "IR_Noise": "Gaussian noise with a standard deviation of 25",
        "IR_Stripe_noise": "Gaussian noise with a standard deviation of 25",
        "IR_Low_contrast": "Hazy degradation with normal haze",
    }
    try:
        return prompts[condition]
    except KeyError as error:
        raise ValueError(f"DFPIR does not support degradation condition {condition!r}") from error


def _clip_checkpoint():
    explicit = os.environ.get("IVIF_CLIP_B32_PATH")
    if explicit:
        return Path(explicit)
    cache = os.environ.get("CLIP_CACHE_DIR")
    if cache:
        candidate = Path(cache) / "ViT-B-32.pt"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("DFPIR requires the cached ViT-B/32 checkpoint (CLIP_CACHE_DIR)")


def _load_image(data_root, relative):
    path = Path(relative)
    if not path.is_absolute():
        path = Path(data_root) / path
    with Image.open(path) as source:
        rgb = np.asarray(source.convert("RGB"), dtype=np.uint8)
    import torch
    tensor = torch.from_numpy(rgb.copy()).permute(2, 0, 1).float().div_(255.0)
    return tensor.unsqueeze(0), rgb.shape[:2]


def infer(request):
    import torch
    import torch.nn.functional as F
    import clip

    source = Path(__file__).resolve().parent / "source"
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from net.model import ChannelShuffle_skip_textguaid

    device = torch.device(request["device"])
    condition = request.get("condition")
    prompt = _prompt(condition)
    clip_model, _ = clip.load(str(_clip_checkpoint()), device=device, jit=False)
    clip_model.eval()
    for parameter in clip_model.parameters():
        parameter.requires_grad_(False)

    model = ChannelShuffle_skip_textguaid(device=str(device)).to(device)
    load_options = {"weights_only": False} if "weights_only" in inspect.signature(torch.load).parameters else {}
    checkpoint = torch.load(request["weight_path"], map_location="cpu", **load_options)
    state = checkpoint.get("state_dict", checkpoint) if isinstance(checkpoint, dict) else checkpoint
    if not isinstance(state, dict):
        raise ValueError("DFPIR checkpoint must contain a state_dict")
    cleaned = {key.removeprefix("module."): value for key, value in state.items()}
    current = model.state_dict()
    compatible = {key: value for key, value in cleaned.items()
                  if key in current and tuple(value.shape) == tuple(current[key].shape)}
    total = sum(value.numel() for value in current.values())
    matched = sum(value.numel() for value in compatible.values())
    if not total or matched / total < 0.98:
        raise ValueError(f"DFPIR checkpoint only matches {matched}/{total} model parameters")
    current.update(compatible)
    model.load_state_dict(current, strict=True)
    model.eval()

    tokens = clip.tokenize(prompt).to(device)
    with torch.inference_mode():
        text_code = clip_model.encode_text(tokens).to(dtype=torch.float32)
        results = []
        modality = request.get("inputs", ["visible"])[0]
        if modality not in {"visible", "infrared"}:
            raise ValueError("DFPIR requires one source modality")
        for sample in request["samples"]:
            image, (height, width) = _load_image(request["data_root"], sample[modality]["path"])
            image = image.to(device)
            pad_h, pad_w = (-height) % 16, (-width) % 16
            if pad_h or pad_w:
                mode = "reflect" if height > 1 and width > 1 else "replicate"
                image = F.pad(image, (0, pad_w, 0, pad_h), mode=mode)
            restored = model(image, text_code).clamp(0, 1)[..., :height, :width]
            rgb = restored[0].permute(1, 2, 0).mul(255).round().byte().cpu().numpy()
            key = hashlib.sha256(sample["sample_key"].encode("utf-8")).hexdigest()
            output = Path(request["output_dir"]) / "preprocessed" / f"{key}.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            image_out = Image.fromarray(rgb, mode="RGB")
            if modality == "infrared":
                image_out = image_out.convert("L")
            image_out.save(output, format="PNG")
            results.append({"sample_key": sample["sample_key"],
                            "artifacts": {f"enhanced_{modality}": output.relative_to(request["output_dir"]).as_posix()},
                            "metadata": {"condition": condition, "prompt": prompt, "modality": modality,
                                         "prompt_approximation": condition in {"IR_Stripe_noise", "IR_Low_contrast"}}})
    return {"samples": results}
