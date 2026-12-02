"""MTFusion reference detection and segmentation behind the model package contract."""

from argparse import Namespace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import random


ROOT = Path(__file__).resolve().parent
INPUTS = ("infrared", "visible", "vis_sam", "inf_sam")
DETECTION = ("People", "Car", "Bus", "Lamp", "Motorcycle", "Truck")
SEGMENTATION = (
    "background", "Road", "Sidewalk", "Building", "Lamp", "Sign", "Vegetation",
    "Sky", "Person", "Car", "Truck", "Bus", "Motorcycle", "Bicycle", "Pole",
)
TASKS = {
    "m3fd-detection": ("m3fd", DETECTION, "detections", 1, "related_detect_text.txt"),
    "fmb-segmentation": (
        "fmb", SEGMENTATION, "segmentation_mask", 2, "realted_segmentation_text.txt",
    ),
}


def describe():
    return {"contexts": [
        {"id": name, "dataset_id": dataset, "classes": list(classes),
         "inputs": list(INPUTS), "artifacts": ["fused_image", artifact]}
        for name, (dataset, classes, artifact, _, _) in TASKS.items()
    ]}


def _read_input(path, *, color=False, repeat_gray=False):
    import cv2
    import numpy as np

    image = cv2.imread(str(path), cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"Cannot decode MTFusion input {path.name}.")
    if color:
        image = image[:, :, [2, 1, 0]]
    else:
        image = image[:, :, None]
        if repeat_gray:
            image = np.repeat(image, 3, axis=2)
    return _input_tensor(image)


def _input_tensor(image):
    import numpy as np
    import torch

    chw = (image.astype(np.float64) / 255.0).transpose(2, 0, 1)
    return torch.from_numpy(np.ascontiguousarray(chw)).float().unsqueeze(0)


def _read_sam(root, asset, device):
    import cv2
    import numpy as np

    path = root / asset["path"]
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if digest != asset["sha256"]:
        raise ValueError(f"SAM bytes changed before model decode: {path.name}")
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None or image.shape != (asset["height"], asset["width"]):
        raise ValueError(f"Invalid SAM image dimensions: {path.name}")
    return _input_tensor(image[:, :, None]).to(device), digest


def _forward_with_sam(model, visible, infrared, agnostic, related, vis_sam, inf_sam, task_id):
    seen = []
    blocks = [taca.semantic_inject_block for taca in model.backbone.TACAs]
    expected = list(range(2, 2 + len(blocks)))

    def observe(stage, _module, args):
        if len(args) != 4 or args[2] is not vis_sam or args[3] is not inf_sam:
            raise RuntimeError(f"MTFusion encoder stage {stage} received different SAM tensors")
        seen.append(stage)

    hooks = []
    try:
        for stage, block in zip(expected, blocks, strict=True):
            hooks.append(block.register_forward_pre_hook(partial(observe, stage)))
        result = model(visible, infrared, agnostic, related, vis_sam, inf_sam, task_id=task_id)
    finally:
        for hook in hooks:
            hook.remove()
    if not expected or seen != expected:
        raise RuntimeError(f"MTFusion SAM injection stages differ: expected {expected}, got {seen}")
    return result, seen


def _fused_image(tensor, destination):
    import numpy as np
    from PIL import Image

    image = tensor[0]
    low, high = image.min(), image.max()
    if not bool((low.isfinite() & high.isfinite()).item()):
        raise ValueError("MTFusion returned nonfinite fusion pixels.")
    if low == high:
        image = image.new_zeros(image.shape)
    else:
        image = ((image - low) / (high - low)) * 255.0
    pixels = image.permute(1, 2, 0).cpu().numpy().astype(np.uint8)
    Image.fromarray(pixels).save(destination)


def detection_rows(detections):
    return [
        {"xyxy": [left, top, right, bottom], "score": score, "class_id": int(class_id)}
        for left, top, right, bottom, score, class_id in detections.detach().cpu().tolist()
    ]


def _write_detections(postprocess, tensors, size, destination):
    detections, = postprocess(tensors, [size], input_size=size, coco_evaluator=False,
                              conf_thres=0.01, iou_thres=0.50)
    destination.write_text(json.dumps(detection_rows(detections), allow_nan=False), encoding="utf-8")


def _write_segmentation(logits, destination):
    import numpy as np
    from PIL import Image

    scores = logits[0].exp().permute(1, 2, 0).cpu().numpy()
    if not np.isfinite(scores).all():
        raise ValueError("MTFusion returned nonfinite segmentation scores.")
    Image.fromarray(scores.argmax(axis=2).astype(np.uint8)).save(destination)


def _prompts(name):
    with (ROOT / "data" / "text" / name).open(encoding="utf-8") as stream:
        return [line.strip() for line in stream]


def infer(request):
    # describe() is also called in the CPU probe without importing model dependencies.
    import clip
    import numpy as np
    import torch
    from models.model import MRFS
    from utils.det_postprocess import YoloPostProcess

    device = torch.device(request["device"])
    if device.type == "cuda":
        torch.cuda.set_device(device)
    os.environ["IVIF_MTFUSION_DEVICE"] = str(device)
    seed = request["seed"]
    torch.manual_seed(seed)
    torch.backends.cudnn.benchmark = True
    np.random.seed(seed % 2**32)
    random.seed(seed)

    _, _, task_artifact, task_id, prompt_file = TASKS[request["context"]["id"]]
    cfg = Namespace(backbone="mit_b4", decoder_embed_dim=512,
                    detect_num_classes=len(DETECTION), seg_num_classes=len(SEGMENTATION))
    model = MRFS(cfg=cfg, criterion=None, norm_layer=torch.nn.BatchNorm2d)
    checkpoint = torch.load(request["weight_path"], map_location="cpu",
                            weights_only=True, mmap=True)
    model.load_state_dict(checkpoint["model"], strict=True)
    del checkpoint
    # Preserve the research script's default module states, including the CLIP encoder's eval mode.
    model.to(device)
    postprocess = (YoloPostProcess(nc=len(DETECTION), device=device)
                   if task_artifact == "detections" else None)
    agnostic, related = _prompts("agnostic_text.txt"), _prompts(prompt_file)
    root, output = Path(request["data_root"]), Path(request["output_dir"])
    samples = request["samples"]
    # A DataLoader iterator consumes a base-seed draw, even with shuffle disabled.
    order = torch.utils.data.DataLoader(range(len(samples)), batch_size=None, shuffle=False)
    results = []
    with torch.no_grad():
        for index in order:
            sample = samples[index]
            key = sample["sample_key"]
            row = {"sample_key": key, "artifacts": {}}
            results.append(row)
            stem = sha256(key.encode("utf-8")).hexdigest()
            agnostic_index, related_index = random.randrange(len(agnostic)), random.randrange(len(related))
            prompt_a, prompt_r = agnostic[agnostic_index], related[related_index]
            row["metadata"] = {"task_id": task_id, "seed": seed, "ordered_index": index,
                               "agnostic_prompt_index": agnostic_index, "task_prompt_index": related_index,
                               "agnostic_prompt": prompt_a, "task_prompt": prompt_r}
            try:
                visible = _read_input(root / sample["visible"]["path"], color=True).to(device)
                infrared = _read_input(root / sample["infrared"]["path"], repeat_gray=True).to(device)
                vis_sam, vis_digest = _read_sam(root, sample["vis_sam"], device)
                inf_sam, inf_digest = _read_sam(root, sample["inf_sam"], device)
                (semantic, detections, _, image), stages = _forward_with_sam(
                    model,
                    visible, infrared, clip.tokenize(prompt_a).to(device),
                    clip.tokenize(prompt_r).to(device), vis_sam, inf_sam, task_id=task_id,
                )
                row["metadata"]["sam"] = {"vis_sha256": vis_digest, "inf_sha256": inf_digest,
                                          "encoder_stages": stages}
                for artifact in request["artifacts"]:
                    extension = "json" if artifact == "detections" else "png"
                    relative = f"{artifact}-{stem}.{extension}"
                    if artifact == "fused_image":
                        _fused_image(image, output / relative)
                    elif artifact == "detections":
                        _write_detections(postprocess, detections, visible.shape[-2:], output / relative)
                    else:
                        _write_segmentation(semantic, output / relative)
                    row["artifacts"][artifact] = relative
            except (OSError, ValueError, RuntimeError) as error:
                row["error"] = str(error)
    return {"samples": results}
