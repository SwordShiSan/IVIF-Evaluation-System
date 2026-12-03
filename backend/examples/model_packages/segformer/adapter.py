"""Run the trained SegFormer through the inference API used by test_palette.py."""

import json
import os
from pathlib import Path

import numpy as np
from PIL import Image
import torch

from mmseg.apis import inference_segmentor, init_segmentor


PACKAGE = Path(__file__).resolve().parent


def describe():
    from torch._subclasses.fake_tensor import FakeTensorMode

    context = json.loads((PACKAGE / "protocol.json").read_bytes())
    with FakeTensorMode():
        checkpoint = torch.load(os.getenv("IVIF_BOOTSTRAP_CHECKPOINT", "/ivif/checkpoint"),
                                map_location="cpu", weights_only=True, mmap=True)
    classes = len(context["classes"])
    head = checkpoint["state_dict"]["decode_head.linear_pred.weight"]
    if list(checkpoint["meta"]["CLASSES"]) != context["classes"] or head.shape[0] != classes:
        raise ValueError("SegFormer checkpoint class order or classifier differs from the dataset")
    return {"contexts": [context]}


def infer(request):
    model = init_segmentor(str(PACKAGE / "config.py"), request["weight_path"], device=request["device"])
    classes = request["context"]["classes"]
    if list(model.CLASSES) != classes or model.decode_head.num_classes != len(classes):
        raise ValueError("SegFormer checkpoint classes differ from the frozen context")
    root = Path(request["data_root"])
    output = Path(request["output_dir"])
    rows = []
    for index, sample in enumerate(request["samples"]):
        asset = sample["fused_image"]
        mask = np.asarray(inference_segmentor(model, str(root / asset["path"]))[0])
        if (mask.shape != (asset["height"], asset["width"])
                or not np.issubdtype(mask.dtype, np.integer)
                or np.any((mask < 0) | (mask >= len(classes)))):
            raise ValueError("SegFormer returned invalid class IDs or image dimensions")
        filename = f"{index:06d}.png"
        Image.fromarray(mask.astype(np.uint8)).save(output / filename)
        rows.append({"sample_key": sample["sample_key"],
                     "artifacts": {"segmentation_mask": filename},
                     "metadata": {"device": str(next(model.parameters()).device)}})
    return {"samples": rows}
