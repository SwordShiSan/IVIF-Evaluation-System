"""Evaluation adapter for the EMS-trained Text-IF fusion checkpoint."""

import os
import hashlib
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def _clip_checkpoint():
    explicit = os.environ.get("IVIF_CLIP_B32_PATH")
    if explicit:
        return Path(explicit)
    cache = os.environ.get("CLIP_CACHE_DIR")
    if cache:
        candidate = Path(cache) / "ViT-B-32.pt"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Text-IF requires the cached ViT-B/32 checkpoint (CLIP_CACHE_DIR)")


def _read_rgb(data_root, relative):
    path = Path(relative)
    if not path.is_absolute():
        path = Path(data_root) / path
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _prompt(condition):
    return {
        "VI_Noise": "The goal is to effectively fuse infrared and visible light images, mitigating the random noise present in visible images.",
        "VI_Over_exposure": "We're tackling the infrared-visible image fusion challenge, dealing with visible images suffering from overexposure degradation.",
        "VI_Blur": "This task involves integrating infrared and visible light images, focusing on the degradation caused by blur in visible images.",
        "VI_Haze": "We're tackling the fusion of infrared and visible images, specifically focusing on haze issues in the visible images.",
        "VI_Rain": "This is the infrared-visible light fusion task, where visible images are affected by rain degradation.",
        "VI_Low_light": "In the context of infrared and visible light image fusion, visible images are susceptible to extremely low light degradation.",
        "VI_Haze_Low": "In the context of infrared and visible light image fusion, visible images are susceptible to extremely low light degradation.",
        "VI_Noise_Low": "The goal is to effectively fuse infrared and visible light images, mitigating the random noise present in visible images.",
        "VI_Rain_Haze": "This is the infrared-visible light fusion task, where visible images are affected by rain degradation.",
        "llsn": "In the context of infrared and visible light image fusion, visible images are susceptible to extremely low light degradation.",
        "oelc": "In this challenge, we're addressing the fusion of infrared and visible images, with a specific focus on the low contrast degradation in the infrared images.",
        "rhrn": "This is the infrared and visible light fusion task, where visible images are affected by rain degradation.",
        "IR_Low_contrast": "In this challenge, we're addressing the fusion of infrared and visible images, with a specific focus on the low contrast degradation in the infrared images.",
        "IR_Noise": "We're working on the fusion of infrared and visible images, with special consideration for the noise degradation affecting the infrared captures.",
        "IR_Stripe_noise": "This pertains to the fusion of infrared and visible light images, with an emphasis on addressing stripe noise degradation in the infrared images.",
    }.get(condition, "This is the infrared and visible light image fusion task.")


def infer(request):
    import clip
    import torch
    from torchvision.transforms.functional import to_tensor

    source = Path(__file__).resolve().parent / "source"
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from model.Text_IF_model import Text_IF

    device = torch.device(request["device"])
    clip_model, _ = clip.load(str(_clip_checkpoint()), device=device, jit=False)
    model = Text_IF(clip_model).to(device)
    checkpoint = torch.load(request["weight_path"], map_location="cpu", weights_only=False)
    if isinstance(checkpoint, dict):
        checkpoint = checkpoint.get("model", checkpoint.get("state_dict", checkpoint))
    if not isinstance(checkpoint, dict):
        raise ValueError("Text-IF checkpoint must contain a model state dictionary")
    state = {key.removeprefix("module."): value for key, value in checkpoint.items()}
    missing, unexpected = model.load_state_dict(state, strict=False)
    critical = [key for key in missing if not key.startswith("model_clip.")]
    if critical or unexpected:
        raise ValueError(f"Text-IF checkpoint mismatch: missing={critical[:8]}, unexpected={unexpected[:8]}")
    model.eval()

    results = []
    with torch.inference_mode():
        for sample in request["samples"]:
            dataset_prompt = _prompt(sample.get("condition"))
            tokens = clip.tokenize(dataset_prompt).to(device)
            visible = _read_rgb(request["data_root"], sample["visible"]["path"])
            infrared = _read_rgb(request["data_root"], sample["infrared"]["path"])
            if visible.shape != infrared.shape:
                raise ValueError(f"Source dimensions differ for {sample['sample_key']}")
            visible_tensor = to_tensor(Image.fromarray(visible)).unsqueeze(0).to(device)
            infrared_tensor = to_tensor(Image.fromarray(infrared)).unsqueeze(0).to(device)
            fused = model(visible_tensor, infrared_tensor, tokens)[0].clamp(0, 1)
            array = fused.permute(1, 2, 0).cpu().numpy()
            # Match test_from_dataset.py: clamp, global NORM_MINMAX, then RGB->BGR for cv2.
            array = cv2.normalize(array, None, 0, 255, cv2.NORM_MINMAX, cv2.CV_32F)
            array = np.clip(array, 0, 255).astype(np.uint8)
            key = hashlib.sha256(sample["sample_key"].encode("utf-8")).hexdigest()
            output = Path(request["output_dir"]) / "fused" / f"{key}.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(output), cv2.cvtColor(array, cv2.COLOR_RGB2BGR)):
                raise OSError(f"Could not save fused image {output}")
            results.append({"sample_key": sample["sample_key"],
                            "artifacts": {"fused_image": output.relative_to(request["output_dir"]).as_posix()},
                            "metadata": {"text_prompt": dataset_prompt,
                                         "training_dataset": "ems"}})
    return {"samples": results}
