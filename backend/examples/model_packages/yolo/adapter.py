"""Run an Ultralytics detector on the generated RGB fusion PNGs."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ultralytics import YOLO
from ultralytics.models.yolo.detect import DetectionValidator


CONFIG = {"imgsz": 640, "rect": True, "conf": 0.001, "iou": 0.70, "max_det": 300,
          "augment": False, "half": False, "agnostic_nms": False, "batch": 1, "workers": 0}


def protocol():
    return json.loads(Path(__file__).with_name("protocol.json").read_bytes())


def model_classes(model):
    return [model.names[index] for index in range(len(model.names))]


def describe():
    context = protocol()
    checkpoint = os.getenv("IVIF_BOOTSTRAP_CHECKPOINT", "/ivif/checkpoint.pt")
    model = YOLO(checkpoint, task="detect")
    if model_classes(model) != context["classes"]:
        raise ValueError(f"YOLO checkpoint class order differs: {model_classes(model)}")
    return {"contexts": [context]}


def validate(model, paths, device, labels=None):
    """Collect original-coordinate predictions from the same validator as Ours/test.py."""
    predictions = {}

    class CaptureValidator(DetectionValidator):
        def update_metrics(self, batch_predictions, batch):
            for index, prediction in enumerate(batch_predictions):
                stem = Path(batch["im_file"][index]).stem
                prepared = self._prepare_pred(prediction, self._prepare_batch(index, batch))
                predictions[stem] = [
                    {"xyxy": row[:4], "score": row[4], "class_id": int(row[5])}
                    for row in prepared.cpu().tolist()
                ]
            if labels is not None:
                super().update_metrics(batch_predictions, batch)

        def get_stats(self):
            return super().get_stats() if labels is not None else {}

        def print_results(self):
            if labels is not None:
                super().print_results()

    with TemporaryDirectory(prefix="ivif-yolo-") as folder:
        root = Path(folder)
        images, annotations = root / "images/val", root / "labels/val"
        images.mkdir(parents=True)
        annotations.mkdir(parents=True)
        for index, path in enumerate(paths):
            stem = f"{index:06d}"
            (images / f"{stem}.png").symlink_to(path.resolve(strict=True))
            label = (annotations / f"{stem}.txt")
            label.write_bytes(labels[index].read_bytes() if labels is not None else b"")
        config = root / "dataset.yaml"
        # JSON is valid YAML and retains the class order.
        config.write_text(json.dumps({"path": str(root), "train": "images/val", "val": "images/val",
                                      "names": model_classes(model)}), encoding="utf-8")
        metrics = model.val(validator=CaptureValidator, data=str(config), split="val", device=device,
                            project=str(root), name="results", plots=False, verbose=False, **CONFIG)
    return [predictions[f"{index:06d}"] for index in range(len(paths))], metrics


def infer(request):
    model = YOLO(request["weight_path"], task="detect")
    if model_classes(model) != request["context"]["classes"]:
        raise ValueError("YOLO checkpoint class order differs from the frozen context")
    root = Path(request["data_root"])
    output = Path(request["output_dir"])
    paths = [root / sample["fused_image"]["path"] for sample in request["samples"]]
    predictions, _ = validate(model, paths, request["device"])
    rows = []
    for index, (sample, records) in enumerate(zip(request["samples"], predictions)):
        filename = f"{index:06d}.json"
        (output / filename).write_text(json.dumps(records, allow_nan=False), encoding="utf-8")
        rows.append({"sample_key": sample["sample_key"], "artifacts": {"detections": filename},
                     "metadata": {"test_config": CONFIG, "device": str(model.device)}})
    return {"samples": rows}
