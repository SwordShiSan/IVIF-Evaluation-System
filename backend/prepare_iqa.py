"""Populate the PyIQA cache and test the six reference metrics on one image."""

import argparse
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import platform
import time


METRICS = ("niqe", "brisque", "musiq", "clipiqa+", "tres", "piqe")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--cache-root", required=True, type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    cache = args.cache_root.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    os.environ["TORCH_HOME"] = str(cache / "torch")
    os.environ["XDG_CACHE_HOME"] = str(cache)
    os.environ["HF_HOME"] = str(cache / "huggingface")

    from PIL import Image
    import pyiqa
    import torch
    import torchvision
    from torchvision.transforms.functional import to_tensor

    device = torch.device(args.device)
    if device.type == "cuda" and (
        not torch.cuda.is_available() or device.index is None
        or device.index >= torch.cuda.device_count()
    ):
        parser.error(f"{device}: CUDA device unavailable; check PyTorch and the driver")
    if device.type not in {"cpu", "cuda"}:
        parser.error("device must be cpu or cuda:N")
    if device.type == "cpu":
        torch.set_num_threads(min(4, torch.get_num_threads()))
    with Image.open(args.image) as image:
        tensor = to_tensor(image.convert("RGB")).unsqueeze(0).to(device)

    results = {}
    for name in METRICS:
        started = time.perf_counter()
        evaluator = None
        try:
            evaluator = pyiqa.create_metric(name, device=device, as_loss=False)
            score = evaluator(tensor).item()
            if not math.isfinite(score):
                raise ValueError(f"non-finite score: {score}")
            result = {"status": "ok", "score": score}
        except Exception as error:
            result = {"status": "error", "reason": str(error)}
        finally:
            del evaluator
            if device.type == "cuda":
                torch.cuda.empty_cache()
        result["seconds"] = round(time.perf_counter() - started, 3)
        results[name] = result
        print(json.dumps({"metric": name, **result}, ensure_ascii=False), flush=True)

    report = {
        "image": str(args.image),
        "device": str(device),
        "python": platform.python_version(),
        "torch": torch.__version__,
        "torchvision": torchvision.__version__,
        "pyiqa": version("pyiqa"),
        "metrics": results,
    }
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(any(result["status"] != "ok" for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
