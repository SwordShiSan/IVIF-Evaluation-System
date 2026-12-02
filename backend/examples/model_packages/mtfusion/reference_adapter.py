"""Capture outputs of the supplied MTFusion evaluation functions for verification."""

from argparse import Namespace
import json
import os
from pathlib import Path


def infer(request):
    import numpy as np
    from PIL import Image
    import torch
    from adapter import DETECTION, SEGMENTATION

    device = torch.device(request["device"])
    os.environ["IVIF_MTFUSION_DEVICE"] = str(device)
    if device.type == "cuda":
        torch.cuda.set_device(device)
    import original_eval as reference

    recorded = []
    agnostic_and_related = []
    output = Path(request["output_dir"])
    reference.setup_seed(request["seed"])

    def choose(lines):
        value = reference.random.choice(lines)
        agnostic_and_related.append(value)
        return value

    reference.record_choice = choose

    def finite(score):
        return float(score) if np.isfinite(score) else None

    cfg = Namespace(
        checkpoint_path=request["weight_path"], device=device, backbone="mit_b4",
        decoder_embed_dim=512, detect_num_classes=len(DETECTION), seg_num_classes=len(SEGMENTATION),
        detect_classes=DETECTION, seg_classes=SEGMENTATION, detect_root=request["data_root"],
        seg_root=request["data_root"], detect_x_is_single_channel=True, seg_x_is_single_channel=True,
        detect_eval_size="", seg_eval_size="", is_fusion_metrics=True, metrics_dfusion_folder=str(output),
        metrics_detect_folder=str(output), metrics_sfusion_folder=str(output), metrics_seg_folder=str(output),
        save_path=str(output) + "/",
    )
    if request["context"]["id"] == "m3fd-detection":
        original = reference.MeanAveragePrecison

        class CaptureAP(original):
            def process_batch(self, detections, labels):
                super().process_batch(detections, labels)
                recorded.append([
                    {"xyxy": [left, top, right, bottom], "score": confidence, "class_id": int(category)}
                    for left, top, right, bottom, confidence, category in detections.detach().cpu().tolist()
                ])

            def calculate_ap_per_class(self, *args, **kwargs):
                result = super().calculate_ap_per_class(*args, **kwargs)
                ap, classes = result[-2:]
                metrics = {"class_ids": classes.tolist(), "ap": ap.tolist(),
                           "map50": finite(ap[:, 0].mean()), "map50_95": finite(ap.mean())}
                path = output / "reference-metrics.json"
                path.write_text(json.dumps(metrics, allow_nan=False), encoding="utf-8")
                return result

        reference.MeanAveragePrecison = CaptureAP
        reference.build_coco_evaluator = lambda *_: None
        reference.eval_detect_fusion(cfg)
        task_artifact = "detections"
    else:
        original_hist, original_score = reference.hist_info, reference.compute_score

        def capture_hist(classes, prediction, target):
            recorded.append(prediction.astype(np.uint8))
            return original_hist(classes, prediction, target)

        def capture_score(histogram, correct, labeled):
            scores = original_score(histogram, correct, labeled)
            metrics = {"confusion_matrix": histogram.astype(np.int64).tolist(),
                       "iou": [finite(score) for score in scores[0]],
                       "miou": finite(scores[1]), "valid_pixels": int(labeled)}
            path = output / "reference-metrics.json"
            path.write_text(json.dumps(metrics, allow_nan=False), encoding="utf-8")
            return scores

        reference.hist_info = capture_hist
        reference.compute_score = capture_score
        reference.eval_seg_fusion(cfg)
        task_artifact = "segmentation_mask"

    rows = []
    for index, (sample, prediction) in enumerate(zip(request["samples"], recorded, strict=True)):
        fused = sample["filename"]
        if task_artifact == "detections":
            task_path = f"reference-{index}.json"
            (output / task_path).write_text(json.dumps(prediction, allow_nan=False), encoding="utf-8")
        else:
            task_path = f"reference-{index}.png"
            Image.fromarray(prediction).save(output / task_path)
        rows.append({"sample_key": sample["sample_key"],
                     "artifacts": {"fused_image": fused, task_artifact: task_path},
                     "metadata": {"agnostic_prompt": agnostic_and_related[2 * index],
                                  "task_prompt": agnostic_and_related[2 * index + 1]}})
    return {"samples": rows}
