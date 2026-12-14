"""Validated reference adapter example for a two-input grayscale fusion model."""

from hashlib import sha256
from pathlib import Path
import sys


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    import cv2
    import torch

    source_archive = Path(__file__).resolve().parent / "source" / "archive"
    sys.path.insert(0, str(source_archive))
    from model import Fuser

    device = torch.device(request["device"])
    model = Fuser(loop_num=3, feather_num=64)
    state = torch.load(request["weight_path"], map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    model.to(device).eval()

    data_root = Path(request["data_root"])
    output_root = Path(request["output_dir"])
    output_root.mkdir(parents=True, exist_ok=True)
    fused_root = output_root / "fused"
    fused_root.mkdir(exist_ok=True)
    results = []

    def load_gray(relative_path):
        path = Path(relative_path)
        if not path.is_absolute():
            path = data_root / path
        array = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if array is None:
            raise FileNotFoundError(f"Could not read source image: {path}")
        # Match archive/fuse.py: image_to_tensor(image / 255).type(torch.FloatTensor).
        tensor = torch.from_numpy(array / 255.0).to(dtype=torch.float32)
        return tensor.unsqueeze(0).unsqueeze(0).to(device)

    with torch.inference_mode():
        for sample in request["samples"]:
            key = sample["sample_key"]
            try:
                infrared = load_gray(sample["infrared"]["path"])
                visible = load_gray(sample["visible"]["path"])
                if infrared.shape != visible.shape:
                    raise ValueError("Source images have different dimensions.")
                fused = model(infrared, visible).squeeze().cpu().numpy() * 255.0
                relative_output = f"fused/{sha256(key.encode('utf-8')).hexdigest()}.png"
                if not cv2.imwrite(str(output_root / relative_output), fused):
                    raise OSError("OpenCV could not save the fused image.")
                results.append({"sample_key": key, "artifacts": {"fused_image": relative_output}})
            except (OSError, ValueError, RuntimeError) as error:
                results.append({"sample_key": key, "error": str(error)})

    return {"samples": results}
