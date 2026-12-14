"""Evaluation adapter for ControlFusion with its condition classifier."""

import hashlib
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def _clip_checkpoint():
    explicit = os.environ.get("IVIF_CLIP_L14_336_PATH")
    if explicit:
        return Path(explicit)
    cache = os.environ.get("CLIP_CACHE_DIR")
    if cache:
        candidate = Path(cache) / "ViT-L-14-336px.pt"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("ControlFusion requires the cached ViT-L/14@336px checkpoint (CLIP_CACHE_DIR)")


def _read_rgb(data_root, relative):
    path = Path(relative)
    if not path.is_absolute():
        path = Path(data_root) / path
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _mode(condition):
    return "both" if condition in {"VI_Haze_Low", "VI_Noise_Low", "VI_Rain_Haze",
                                   "llsn", "oelc", "rhrn"} else "one"


def infer(request):
    import clip
    import torch
    from torchvision.transforms.functional import to_tensor

    package_root = Path(__file__).resolve().parent
    source = package_root / "source"
    # The NAS foundation package keeps the authors' repository files at its
    # root; standalone example packages may instead nest them under source/.
    if not source.is_dir():
        source = package_root
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from model.ControlFusion import ControlFusion
    from model.Adapter_one import Adapter as OneAdapter
    from model.Adapter_both import Adapter as BothAdapter

    device = torch.device(request["device"])
    clip_model, _ = clip.load(str(_clip_checkpoint()), device=device, jit=False)
    model = ControlFusion(clip_model).to(device)
    checkpoint = torch.load(request["weight_path"], map_location="cpu", weights_only=False)
    state = checkpoint.get("model", checkpoint.get("state_dict", checkpoint)) \
        if isinstance(checkpoint, dict) else checkpoint
    if not isinstance(state, dict):
        raise ValueError("ControlFusion checkpoint must contain a model state dictionary")
    model.load_state_dict({key.removeprefix("module."): value for key, value in state.items()}, strict=True)
    model.eval()

    classifiers = {}
    prompts = clip.tokenize("This is the infrared visible light fusion task.").to(device)
    results = []
    with torch.inference_mode():
        for sample in request["samples"]:
            condition = sample.get("condition")
            mode = _mode(condition)
            if mode not in classifiers:
                classifier = BothAdapter() if mode == "both" else OneAdapter()
                classifier_path = Path(request["weight_path"]).parent / f"{mode}.pth"
                if not classifier_path.is_file():
                    raise FileNotFoundError(f"ControlFusion condition checkpoint is missing: {classifier_path.name}")
                state = torch.load(classifier_path, map_location="cpu", weights_only=False)
                classifier.load_state_dict(state, strict=False)
                classifiers[mode] = classifier.to(device).eval()

            visible = _read_rgb(request["data_root"], sample["visible"]["path"])
            infrared = _read_rgb(request["data_root"], sample["infrared"]["path"])
            if visible.shape != infrared.shape:
                raise ValueError(f"Source dimensions differ for {sample['sample_key']}")
            vi = to_tensor(Image.fromarray(visible)).unsqueeze(0).to(device)
            ir = to_tensor(Image.fromarray(infrared)).unsqueeze(0).to(device)
            if mode == "both":
                feature = classifiers[mode](ir, vi)
            else:
                feature = classifiers[mode](vi)
            fused = model(vi, ir, prompts, feature)[0].permute(1, 2, 0).clamp(0, 1)
            rgb = fused.mul(255).round().byte().cpu().numpy()
            key = hashlib.sha256(sample["sample_key"].encode("utf-8")).hexdigest()
            output = Path(request["output_dir"]) / "fused" / f"{key}.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(rgb, mode="RGB").save(output, format="PNG")
            results.append({"sample_key": sample["sample_key"],
                            "artifacts": {"fused_image": output.relative_to(request["output_dir"]).as_posix()},
                            "metadata": {"condition": condition, "routing": mode,
                                         "text_prompt": "This is the infrared visible light fusion task."}})
    return {"samples": results}
