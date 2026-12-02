"""Evaluate staged outputs using the original validators in an offline container."""

import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def verify_yolo(config, samples):
    from adapter import CONFIG, validate
    import torch
    from ultralytics import YOLO
    from ultralytics.models.yolo.detect import DetectionValidator
    from ultralytics.utils.ops import xywh2xyxy

    model = YOLO("/ivif/checkpoint.pt", task="detect")
    predictions, metrics = validate(model, [row["image"] for row in samples], config["device"],
                                    [row["label"] for row in samples])
    differences = []
    box_counts = []
    match_counts = []
    validator = DetectionValidator(save_dir=Path("/tmp/ivif-reference-matches"))
    for row, expected in zip(samples, predictions):
        actual = json.loads(row["prediction"].read_bytes())
        assert len(actual) == len(expected), (row["sample_id"], len(actual), len(expected))
        assert [d["class_id"] for d in actual] == [d["class_id"] for d in expected]
        for a, b in zip(actual, expected):
            differences.extend(abs(x - y) for x, y in zip(a["xyxy"], b["xyxy"]))
            differences.append(abs(a["score"] - b["score"]))
        box_counts.append(len(actual))
        text = row["label"].read_text(encoding="utf-8-sig")
        labels = torch.tensor([[float(value) for value in line.split()]
                               for line in text.splitlines() if line.strip()]).reshape(-1, 5)
        with Image.open(row["image"]) as image:
            width, height = image.size
        targets = xywh2xyxy(labels[:, 1:]) * torch.tensor([width, height, width, height])
        detections = torch.tensor([d["xyxy"] + [d["score"], d["class_id"]]
                                   for d in expected]).reshape(-1, 6)
        matched = int(validator._process_batch(detections, targets, labels[:, 0])[:, 0].sum())
        match_counts.append({"tp": matched, "fp": len(detections) - matched, "fn": len(labels) - matched})
    ids = np.asarray(metrics.box.ap_class_index).tolist()
    return {"box_counts": box_counts, "max_box_or_confidence_difference": max(differences, default=0),
            "map50": metrics.box.map50, "map50_95": metrics.box.map, "match_counts": match_counts,
            "validator_config": CONFIG, "class_ap": {
                str(class_id): values.tolist() for class_id, values in zip(ids, metrics.box.all_ap)
            }}


def verify_segformer(config, samples):
    from mmseg.apis import inference_segmentor, init_segmentor
    from mmseg.core.evaluation import mean_iou

    protocol = config["task_protocol"]
    count = len(protocol["classes"])
    model = init_segmentor("/ivif/model/config.py", "/ivif/checkpoint", device=config["device"])
    reference, truth = [], []
    matrix = np.zeros((count, count), dtype=np.int64)
    differences = []
    for row in samples:
        mask = inference_segmentor(model, str(row["image"]))[0]
        with Image.open(row["prediction"]) as image:
            differs = int(np.count_nonzero(mask != np.asarray(image)))
        differences.append(differs)
        with Image.open(row["label"]) as label:
            target = np.asarray(label)
        reference.append(mask)
        truth.append(target)
        valid = target != 255
        np.add.at(matrix, (target[valid], mask[valid]), 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        _, _, class_iou = mean_iou(reference, truth, count, ignore_index=255)
    finite = np.isfinite(class_iou)
    eligible = finite.copy()
    eligible[protocol["exclude_from_mean"]] = False
    old_count, new_count = int(finite.sum()), int(eligible.sum())
    raw_mean = float(np.mean(class_iou[finite]))
    corrected = float(np.mean(class_iou[eligible]))
    return {"pixel_differences": differences, "valid_pixels": int(matrix.sum()),
            "confusion_matrix": matrix.tolist(), "class_iou": [
                float(iou) if included else None for iou, included in zip(class_iou, finite)
            ], "reference_miou": raw_mean, "reference_class_count": old_count,
            "scored_class_count": new_count, "correction_factor": old_count / new_count, "miou": corrected}


def main():
    sys.path.insert(0, "/ivif/model")
    root = Path("/ivif/reference")
    config = json.loads((root / "config.json").read_bytes())
    samples = []
    task = config["downstream"]["model"]["kind"]
    label_suffix, prediction_suffix = (".txt", ".json") if task == "detection" else (".png", ".png")
    for index, sample in enumerate(config["samples"]):
        stem = f"{index:06d}"
        samples.append({"sample_id": sample["sample_id"], "image": root / "images" / (stem + ".png"),
                        "label": root / "labels" / (stem + label_suffix),
                        "prediction": root / "predictions" / (stem + prediction_suffix)})
    evaluator = {"detection": verify_yolo, "segmentation": verify_segformer}[task]
    result = evaluator(config, samples)
    Path("/ivif/result/reference.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
