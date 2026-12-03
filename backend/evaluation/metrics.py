"""Registered fusion and no-reference image quality metrics."""

import importlib.util
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .hashing import file_digest


@dataclass(frozen=True)
class MetricSpec:
    id: str
    family: str
    inputs: tuple[str, ...]
    higher_better: bool


@dataclass(frozen=True)
class MetricValue:
    value: float | None
    status: str
    reason: str = ""


FUSED = ("fused_image",)
SOURCES = (*FUSED, "infrared", "visible")

METRICS = {
    **{key: MetricSpec(key, "fusion", FUSED, True) for key in ("en", "sd", "sf", "ag")},
    **{
        key: MetricSpec(key, "fusion", SOURCES, key != "mse")
        for key in ("mi", "mse", "cc", "psnr", "scd", "viff", "qabf", "ssim")
    },
    **{
        key: MetricSpec(key, "iqa", FUSED, key not in {"niqe", "brisque", "piqe"})
        for key in ("niqe", "brisque", "musiq", "clipiqa+", "tres", "piqe")
    },
    "map50": MetricSpec("map50", "detection", ("detections",), True),
    "map50_95": MetricSpec("map50_95", "detection", ("detections",), True),
    "miou": MetricSpec("miou", "segmentation", ("segmentation_mask",), True),
}
TASK_FAMILIES = frozenset({"detection", "segmentation"})

# Cache paths relative to the PyTorch Hub directory used by PyIQA 0.1.17.
_IQA_RESOURCES = {
    "niqe": ("pyiqa/niqe_modelparameters.mat",),
    "brisque": ("pyiqa/brisque_svm_weights.pth",),
    "musiq": ("pyiqa/musiq_koniq_ckpt-e95806b9.pth",),
    "clipiqa+": ("pyiqa/CLIP-IQA%2B_learned_prompts-603f3273.pth", "clip/RN50.pt"),
    "tres": ("pyiqa/tres_koniq-f0502926.pth", "checkpoints/resnet50-0676ba61.pth"),
    "piqe": (),
}
_CLIP_SHA256 = "afeb0e10f9e5a86da6080e35cf09123aca3b358a0c3e3b6c78a7b63bc04b6762"

MetricEvaluator = Callable[[Mapping[str, Path]], MetricValue]


def metric_device(metric_id: str, requested_device: str) -> str:
    return requested_device if METRICS[metric_id].family == "iqa" else "cpu"


def iqa_resource_paths(metric_id: str, cache_dir: Path | None = None) -> tuple[Path, ...]:
    """Resolve the checkpoints for a metric under the configured TORCH_HOME."""
    if cache_dir is None:
        configured = os.environ.get("TORCH_HOME")
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")).expanduser()
        cache_dir = Path(configured).expanduser() if configured else base / "torch"
    return tuple(cache_dir / "hub" / relative for relative in _IQA_RESOURCES[metric_id])


def _dependency_error(metric: MetricSpec) -> str | None:
    required = {
        "fusion": ("numpy", "cv2", "scipy", "skimage"),
        "iqa": ("numpy", "PIL", "torch", "torchvision", "pyiqa"),
        "detection": ("numpy",),
        "segmentation": ("numpy", "PIL"),
    }[metric.family]
    missing = [name for name in required if importlib.util.find_spec(name) is None]
    if missing:
        return "Missing Python packages: " + ", ".join(missing)
    return None


def _check_torch_device(device: str, torch) -> None:
    target = torch.device(device)
    if target.type == "cpu" and target.index is None:
        return
    if target.type != "cuda" or target.index is None:
        raise ValueError("Device must be cpu or cuda:N")
    if not torch.cuda.is_available() or target.index >= torch.cuda.device_count():
        raise RuntimeError(f"CUDA device {device} is unavailable in this Python runtime")


def _checkpoint_error(metric_id: str, cache_dir: Path | None) -> str | None:
    missing = [
        path for path in iqa_resource_paths(metric_id, cache_dir)
        if not path.is_file() or path.stat().st_size == 0
    ]
    if missing:
        return "Missing IQA checkpoint files: " + ", ".join(map(str, missing))
    return None


def _check_iqa_runtime(device: str) -> None:
    import pyiqa
    import torch

    _check_torch_device(device, torch)
    if not callable(getattr(pyiqa, "create_metric", None)):
        raise RuntimeError("The installed PyIQA package has no metric factory")


def probe_metrics(
    metric_ids: Iterable[str], device: str, *, cache_dir: Path | None = None
) -> dict[str, str]:
    """Report unavailable dependencies and checkpoints without loading metric models."""
    unavailable = {}
    for metric_id in metric_ids:
        metric = METRICS[metric_id]
        error = _dependency_error(metric)
        if not error and metric.family == "iqa":
            error = _checkpoint_error(metric_id, cache_dir)
            if not error:
                try:
                    _check_iqa_runtime(device)
                except (ImportError, OSError, RuntimeError, ValueError) as exc:
                    error = str(exc)
        if error:
            unavailable[metric_id] = error
    return unavailable


def _score(value: float) -> MetricValue:
    if math.isnan(value):
        return MetricValue(None, "undefined", "The formula returned an undefined value")
    if math.isinf(value):
        status = "positive_infinity" if value > 0 else "negative_infinity"
        return MetricValue(None, status, "The formula returned an infinite value")
    return MetricValue(value, "ok")


def _prepare_fusion(metric: MetricSpec) -> MetricEvaluator:
    import cv2
    import numpy as np

    from .fusion_metrics import FUNCTIONS

    def load_gray(path: Path):
        encoded = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        if metric.inputs == FUSED:
            gray = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
            if gray is None:
                raise ValueError(f"Cannot decode {path.name}")
            return gray.astype(np.float32)
        bgr = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Cannot decode {path.name}")
        return np.round(cv2.cvtColor(bgr.astype(np.float32), cv2.COLOR_BGR2GRAY))

    def evaluate(paths: Mapping[str, Path]) -> MetricValue:
        images = [load_gray(paths[key]) for key in metric.inputs]
        if any(image.shape != images[0].shape for image in images[1:]):
            raise ValueError("Fusion metric inputs must have the same image dimensions")
        minimum_sizes = {"sf": 2, "ag": 2, "ssim": 7, "viff": 41}
        minimum = minimum_sizes.get(metric.id, 1)
        if min(images[0].shape) < minimum:
            raise ValueError(f"{metric.id} requires both image dimensions to be at least {minimum}")
        with np.errstate(divide="ignore", invalid="ignore"):
            return _score(float(FUNCTIONS[metric.id](*images)))

    return evaluate


def _prepare_iqa(metric: MetricSpec, device: str, cache_dir: Path | None) -> MetricEvaluator:
    import numpy as np
    import torch
    from PIL import Image

    _check_torch_device(device, torch)
    error = _checkpoint_error(metric.id, cache_dir)
    if error:
        raise RuntimeError(error)
    if metric.id == "clipiqa+":
        backbone = iqa_resource_paths(metric.id, cache_dir)[1]
        with backbone.open("rb") as stream:
            checksum = file_digest(stream, "sha256").hexdigest()
        if checksum != _CLIP_SHA256:
            raise RuntimeError(f"IQA checkpoint SHA-256 mismatch: {backbone}")

    if cache_dir is not None:
        torch.hub.set_dir(str(cache_dir / "hub"))
    import pyiqa
    from pyiqa.utils import download_util

    download_util.DEFAULT_CACHE_DIR = str(Path(torch.hub.get_dir()) / "pyiqa")
    model = pyiqa.create_metric(metric.id, device=torch.device(device), as_loss=False)

    def evaluate(paths: Mapping[str, Path]) -> MetricValue:
        with Image.open(paths["fused_image"]) as source:
            rgb = np.array(source.convert("RGB"), dtype=np.uint8)
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).contiguous().unsqueeze(0)
        tensor = tensor.to(device=device, dtype=torch.float32).div(255)
        with torch.no_grad():
            return _score(float(model(tensor).item()))

    return evaluate


def prepare_metric(
    metric_id: str, device: str, *, cache_dir: Path | None = None
) -> MetricEvaluator:
    """Prepare one reusable metric. Release it before loading the next IQA model."""
    metric = METRICS[metric_id]
    error = _dependency_error(metric)
    if error:
        raise RuntimeError(error)
    if metric.family in TASK_FAMILIES:
        raise ValueError(f"{metric_id} is a dataset-level metric")
    evaluate = (_prepare_fusion(metric) if metric.family == "fusion"
                else _prepare_iqa(metric, device, cache_dir))

    def safely_evaluate(paths: Mapping[str, Path]) -> MetricValue:
        try:
            return evaluate(paths)
        except Exception as exc:
            return MetricValue(None, "failed", f"{type(exc).__name__}: {exc}")

    return safely_evaluate
