"""Score original-coordinate boxes and class-ID masks independently of the model."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite

import numpy as np
from PIL import Image


# Use float32 thresholds and box arithmetic as in the MTFusion reference evaluator.
IOU_THRESHOLDS = tuple(value / 100 for value in range(50, 100, 5))
_IOU_THRESHOLDS_FLOAT32 = np.asarray(IOU_THRESHOLDS, dtype=np.float32)
_MAX_COORDINATE = np.finfo(np.float32).max


@dataclass(frozen=True)
class DetectionMatches:
    """An image's contribution to dataset AP and its reviewable matches at IoU 0.50."""

    correct: np.ndarray
    scores: np.ndarray
    predicted_classes: np.ndarray
    target_classes: np.ndarray
    details: dict


def read_reference_yolo_targets(path, image_size):
    """Reconstruct original float32 boxes from a verified YOLO label asset."""
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        return []
    targets = np.loadtxt(text.splitlines(), dtype=np.float32).reshape(-1, 5)
    center = targets[:, 1:3]
    half_size = targets[:, 3:5] * np.float32(0.5)
    xyxy = np.concatenate((center - half_size, center + half_size), axis=1)
    xyxy *= np.asarray((*image_size, *image_size), dtype=np.float32)
    return [{"class_id": int(class_id), "xyxy": box.tolist()}
            for class_id, box in zip(targets[:, 0], xyxy)]


def _boxes(records, class_count, *, predictions, image_size):
    if not isinstance(records, (list, tuple)):
        raise ValueError("Expected an array of detection records")
    boxes = []
    classes = []
    scores = []
    # Phase-one YOLO validation allows normalized annotation boundary roundoff.
    tolerance = max(image_size) * 2e-6 if image_size is not None and not predictions else 0.0
    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError("Expected a detection record object")
        class_id, box = record.get("class_id"), record.get("xyxy")
        if type(class_id) is not int or not 0 <= class_id < class_count:
            raise ValueError(f"Invalid detection class ID: {class_id!r}")
        if (not isinstance(box, (list, tuple)) or len(box) != 4
                or any(type(value) not in (int, float) or not isfinite(value)
                       or not -tolerance <= value <= _MAX_COORDINATE for value in box)):
            raise ValueError("Detection xyxy must contain four finite pixel coordinates in the image")
        left, top, right, bottom = box
        if left > right or top > bottom or (not predictions and (left == right or top == bottom)):
            raise ValueError("Invalid detection box geometry")
        if image_size is not None and (right > image_size[0] + tolerance or bottom > image_size[1] + tolerance):
            raise ValueError("Detection box extends outside the original image")
        if predictions:
            score = record.get("score")
            if type(score) not in (int, float) or not 0 <= score <= 1:
                raise ValueError(f"Invalid detection confidence: {score!r}")
            scores.append(score)
        boxes.append(box)
        classes.append(class_id)
    return (np.asarray(boxes, dtype=np.float32).reshape(-1, 4),
            np.asarray(classes, dtype=np.int64), np.asarray(scores, dtype=np.float32))


def _box_iou(targets, predictions):
    target_sizes = targets[:, 2:] - targets[:, :2]
    prediction_sizes = predictions[:, 2:] - predictions[:, :2]
    upper_left = np.maximum(targets[:, None, :2], predictions[None, :, :2])
    lower_right = np.minimum(targets[:, None, 2:], predictions[None, :, 2:])
    intersection = np.maximum(lower_right - upper_left, 0).prod(axis=2)
    union = target_sizes.prod(axis=1)[:, None] + prediction_sizes.prod(axis=1)[None, :] - intersection
    return np.divide(intersection, union, out=np.zeros_like(intersection), where=union > 0)


def detection_matches(predictions, targets, *, class_count, image_size=None) -> DetectionMatches:
    """Associate boxes per class using the reference's IoU ordering and two uniqueness passes."""
    predicted_boxes, predicted_classes, scores = _boxes(
        predictions, class_count, predictions=True, image_size=image_size,
    )
    target_boxes, target_classes, _ = _boxes(
        targets, class_count, predictions=False, image_size=image_size,
    )
    iou = _box_iou(target_boxes, predicted_boxes)
    class_match = target_classes[:, None] == predicted_classes[None, :]
    correct = np.zeros((len(predicted_boxes), len(IOU_THRESHOLDS)), dtype=bool)
    matched_pairs = []
    unmatched_targets = np.ones(len(targets), dtype=bool)
    for column, threshold in enumerate(_IOU_THRESHOLDS_FLOAT32):
        target, prediction = np.where(class_match & (iou >= threshold))
        if len(target) > 1:
            order = np.argsort(iou[target, prediction])[::-1]
            order = order[np.unique(prediction[order], return_index=True)[1]]
            order = order[np.unique(target[order], return_index=True)[1]]
            target, prediction = target[order], prediction[order]
        correct[prediction, column] = True
        if column == 0:
            unmatched_targets[target] = False
            matched_pairs = [
                {"target_index": int(t), "prediction_index": int(p),
                 "class_id": int(predicted_classes[p]), "iou": float(iou[t, p])}
                for t, p in zip(target, prediction)
            ]
    unmatched_predictions = np.flatnonzero(~correct[:, 0]).tolist()
    missed_targets = np.flatnonzero(unmatched_targets).tolist()
    return DetectionMatches(correct, scores, predicted_classes, target_classes, {
        "iou_threshold": IOU_THRESHOLDS[0], "matches": matched_pairs,
        "unmatched_prediction_indices": unmatched_predictions,
        "unmatched_target_indices": missed_targets,
        "tp": len(matched_pairs), "fp": len(unmatched_predictions), "fn": len(missed_targets),
    })


def _average_precision(correct, target_count):
    if len(correct) == 0:
        return np.zeros(len(IOU_THRESHOLDS))
    true_positives = correct.cumsum(axis=0)
    false_positives = (~correct).cumsum(axis=0)
    recall = true_positives / target_count
    precision = true_positives / (true_positives + false_positives)
    recall_grid = np.linspace(0, 1, 101)
    ap = []
    for column in range(correct.shape[1]):
        stops = np.concatenate(([0.0], recall[:, column], [1.0]))
        envelope = np.concatenate(([1.0], precision[:, column], [0.0]))
        envelope = np.maximum.accumulate(envelope[::-1])[::-1]
        curve = np.interp(recall_grid, stops, envelope)
        ap.append(np.sum((curve[1:] + curve[:-1]) * np.diff(recall_grid) * 0.5))
    return np.asarray(ap)


def detection_summary(matches: Sequence[DetectionMatches], classes: Sequence[str]) -> dict:
    """Accumulate detections before sorting by confidence and integrating class PR curves."""
    if matches:
        scores = np.concatenate([sample.scores for sample in matches])
        order = np.argsort(-scores)
        predicted_classes = np.concatenate([sample.predicted_classes for sample in matches])[order]
        correct = np.concatenate([sample.correct for sample in matches])[order]
        targets = np.concatenate([sample.target_classes for sample in matches])
    else:
        predicted_classes = targets = np.empty(0, dtype=np.int64)
        scores = np.empty(0, dtype=np.float32)
        correct = np.empty((0, len(IOU_THRESHOLDS)), dtype=bool)

    class_rows = []
    pr_curves = []
    evaluated_classes = []
    for class_id, class_name in enumerate(classes):
        selected = correct[predicted_classes == class_id]
        selected_scores = scores[predicted_classes == class_id]
        target_count = int(np.count_nonzero(targets == class_id))
        tp = int(np.count_nonzero(selected[:, 0]))
        ap = _average_precision(selected, target_count) if target_count else None
        row = {
            "class_id": class_id, "class_name": class_name,
            "target_count": target_count, "prediction_count": len(selected),
            "tp": tp, "fp": len(selected) - tp, "fn": target_count - tp,
            "ap50": float(ap[0]) if ap is not None else None,
            "ap50_95": float(ap.mean()) if ap is not None else None,
        }
        class_rows.append(row)
        if target_count:
            for column, threshold in enumerate(IOU_THRESHOLDS):
                true_positives = selected[:, column].cumsum()
                ranks = np.arange(1, len(selected) + 1)
                precisions = true_positives / ranks if len(ranks) else np.empty(0)
                recalls = true_positives / target_count
                pr_curves.extend({
                    "class_id": class_id, "class_name": class_name, "iou_threshold": threshold,
                    "rank": int(rank), "score": float(score), "precision": float(precision),
                    "recall": float(recall),
                } for rank, score, precision, recall in zip(ranks, selected_scores, precisions, recalls))
        if ap is not None:
            evaluated_classes.append(row)
    return {
        "map50": float(np.mean([row["ap50"] for row in evaluated_classes])) if evaluated_classes else None,
        "map50_95": float(np.mean([row["ap50_95"] for row in evaluated_classes])) if evaluated_classes else None,
        "iou_thresholds": list(IOU_THRESHOLDS),
        "target_count": len(targets), "prediction_count": len(predicted_classes),
        "class_rows": class_rows,
        "pr_curves": pr_curves,
    }


def _read_ids(path):
    with Image.open(path) as image:
        if image.format != "PNG" or image.mode not in {"L", "P"}:
            raise ValueError("Expected a grayscale or indexed class-ID PNG")
        return np.array(image, dtype=np.int64)


def segmentation_confusion(prediction_path, label_path, *, class_count, ignore_ids=(255,)) -> np.ndarray:
    """Count pixels by (true class, predicted class) in original image coordinates."""
    predicted_ids = _read_ids(prediction_path)
    target_ids = _read_ids(label_path)
    if predicted_ids.shape != target_ids.shape:
        raise ValueError("Segmentation prediction and label dimensions differ")
    valid = ~np.isin(target_ids, ignore_ids)
    if np.any(target_ids[valid] >= class_count) or np.any(predicted_ids >= class_count):
        raise ValueError("Segmentation mask contains a class ID outside the declared classes")
    pair_ids = class_count * target_ids[valid] + predicted_ids[valid]
    return np.bincount(pair_ids, minlength=class_count ** 2).reshape(class_count, class_count)


def segmentation_summary(confusions, classes: Sequence[str], *, exclude_from_mean=()) -> dict:
    """Sum counts across the dataset before calculating per-class IoU and mIoU."""
    confusion = np.zeros((len(classes), len(classes)), dtype=np.int64)
    for sample in confusions:
        if sample.shape != confusion.shape:
            raise ValueError("Confusion matrix shape differs from the declared classes")
        confusion += sample
    intersections = confusion.diagonal()
    targets = confusion.sum(axis=1)
    predictions = confusion.sum(axis=0)
    unions = targets + predictions - intersections
    class_rows = []
    for class_id, class_name in enumerate(classes):
        intersection, union = int(intersections[class_id]), int(unions[class_id])
        class_rows.append({
            "class_id": class_id, "class_name": class_name,
            "intersection": intersection, "union": union,
            "target_count": int(targets[class_id]), "prediction_count": int(predictions[class_id]),
            "iou": intersection / union if union else None,
            "in_mean": bool(union and class_id not in exclude_from_mean),
        })
    included = [row["iou"] for row in class_rows if row["in_mean"]]
    return {
        "miou": float(np.mean(included)) if included else None,
        "scored_class_count": len(included),
        "valid_pixels": int(confusion.sum()), "correct_pixels": int(intersections.sum()),
        "confusion_matrix": confusion.tolist(), "class_rows": class_rows,
    }
