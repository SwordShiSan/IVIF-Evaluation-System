"""Recalculate frozen native-task outputs with the original MTFusion evaluators."""

import argparse
import ast
import json
import math
from pathlib import Path
import runpy

from evaluation.hashing import file_digest


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _load_functions(path, names, **namespace):
    # Load the original functions without importing unrelated visualizers or
    # training utilities. Keep their bodies and source line numbers intact.
    source = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    functions = {
        node.name: node for node in source.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    }
    if functions.keys() != set(names):
        raise ValueError(f"{path} does not define {', '.join(names)}")
    program = ast.Module(body=list(functions.values()), type_ignores=[])
    exec(compile(program, str(path), "exec"), namespace)
    return [namespace[name] for name in names]


def _absolute_targets(label_path, width, height, convert_boxes, torch, np):
    if not label_path.read_text(encoding="utf-8-sig").strip():
        return torch.empty((0, 5), dtype=torch.float32)
    labels = torch.from_numpy(
        np.loadtxt(label_path, dtype=np.float32, encoding="utf-8-sig").reshape(-1, 5)
    )
    labels[:, 1:] = convert_boxes(labels[:, 1:])
    labels[:, [1, 3]] *= width
    labels[:, [2, 4]] *= height
    return labels


def _detection_reference(samples, mtfusion_source):
    import numpy as np
    import torch

    metrics = runpy.run_path(str(mtfusion_source / "utils" / "yolo_eval.py"))
    evaluator = metrics["MeanAveragePrecison"]()
    convert_boxes, = _load_functions(
        mtfusion_source / "utils" / "box_ops.py", ("box_cxcywh_to_xyxy",), torch=torch,
    )
    details = {}
    for sample_key, prediction_path, label_path, width, height in samples:
        predictions = _read_json(prediction_path)
        boxes = torch.tensor(
            [[*prediction["xyxy"], prediction["score"], prediction["class_id"]]
             for prediction in predictions], dtype=torch.float32,
        ).reshape(-1, 6)
        targets = _absolute_targets(label_path, width, height, convert_boxes, torch, np)
        evaluator.process_batch(boxes, targets)
        correct, _, _, _ = evaluator.stats[-1]
        matches = torch.where(correct[:, 0])[0].tolist()
        details[sample_key] = {
            "tp": len(matches), "fp": len(boxes) - len(matches), "fn": len(targets) - len(matches),
            "matched_prediction_indices": matches,
        }

    _, _, _, _, _, ap, evaluated_classes = evaluator.calculate_ap_per_class()
    return {
        "map50": float(ap[:, 0].mean()) if len(ap) else None,
        "map50_95": float(ap.mean()) if len(ap) else None,
        "class_rows": {
            int(index): {"ap50": float(class_ap[0]), "ap50_95": float(class_ap.mean())}
            for index, class_ap in zip(evaluated_classes, ap)
        },
        "samples": details,
    }


def _segmentation_reference(samples, mtfusion_source):
    import numpy as np
    from PIL import Image

    hist_info, compute_score = _load_functions(
        mtfusion_source / "utils" / "metric.py", ("hist_info", "compute_score"), np=np,
    )
    confusion = np.zeros((15, 15), dtype=np.int64)
    correct = labeled = 0
    details = {}
    for sample_key, prediction_path, label_path, _, _ in samples:
        with Image.open(prediction_path) as prediction, Image.open(label_path) as label:
            matrix, label_count, correct_count = hist_info(15, np.array(prediction), np.array(label))
        confusion += matrix
        labeled += label_count
        correct += correct_count
        details[sample_key] = {
            "valid_pixels": int(label_count), "correct_pixels": int(correct_count),
            "confusion_matrix": matrix.tolist(),
        }
    with np.errstate(divide="ignore", invalid="ignore"):
        iou, miou, *_ = compute_score(confusion, correct, labeled)
    return {
        "miou": float(miou) if np.isfinite(miou) else None,
        "valid_pixels": int(labeled), "correct_pixels": int(correct),
        "confusion_matrix": confusion.tolist(),
        "class_rows": {index: {"iou": float(score) if np.isfinite(score) else None}
                       for index, score in enumerate(iou)},
        "samples": details,
    }


def _reference_inputs(run_dir, data_root, artifact_name):
    config = _read_json(run_dir / "config.json")
    artifacts = _read_json(run_dir / "artifacts.json")
    inputs = []
    for sample in config["samples"]:
        key = sample["sample_key"]
        prediction = artifacts[key]["artifacts"][artifact_name]
        label = sample["label"]
        prediction_path, label_path = run_dir / prediction["path"], data_root / label["path"]
        for path, asset in ((prediction_path, prediction), (label_path, label)):
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != asset["sha256"]:
                    raise ValueError(f"{key} has a changed asset: {path}")
        inputs.append((key, prediction_path, label_path,
                       sample["visible"]["width"], sample["visible"]["height"]))
    return inputs


def _comparison(field, actual, reference, *, tolerance=None):
    if tolerance is not None and actual is not None and reference is not None:
        difference = abs(actual - reference)
        matches = difference <= tolerance
    else:
        matches = actual == reference
        difference = None
    return {
        "field": field, "actual": actual, "reference": reference,
        "matches": matches, "absolute_difference": difference,
    }


def _compare(run_dir, data_root, mtfusion_source, tolerance):
    verifiers = {
        "detection": ("detections", _detection_reference, ("map50", "map50_95"), ("ap50", "ap50_95")),
        "segmentation": ("segmentation_mask", _segmentation_reference, ("miou",), ("iou",)),
    }
    results = _read_json(run_dir / "task-results.json")
    if not results:
        raise ValueError(f"{run_dir} contains no native task scores")
    comparisons = []
    for family, actual in results.items():
        artifact, calculate, aggregate_fields, class_fields = verifiers[family]
        expected = calculate(_reference_inputs(run_dir, data_root, artifact), mtfusion_source)
        published_classes = [row["class_id"] for row in actual["class_rows"]]
        if (not expected["class_rows"].keys() <= set(published_classes)
                or len(published_classes) != len(set(published_classes))):
            raise ValueError(f"{run_dir} contains missing or repeated {family} class rows")
        comparisons.extend(
            _comparison(f"{family}/{field}", actual[field], expected[field], tolerance=tolerance)
            for field in aggregate_fields
        )
        comparisons.extend(
            _comparison(f"{family}/class/{row['class_id']}/{field}", row[field],
                        expected["class_rows"].get(row["class_id"], {}).get(field),
                        tolerance=tolerance)
            for row in actual["class_rows"] for field in class_fields
        )
        if family == "segmentation":
            comparisons.extend(
                _comparison(f"{family}/{field}", actual[field], expected[field])
                for field in ("valid_pixels", "correct_pixels", "confusion_matrix")
            )
        for sample_key, reference_sample in expected["samples"].items():
            actual_sample = actual["samples"][sample_key]
            if family == "detection":
                details = actual_sample["details"]
                actual_sample = {
                    **details,
                    "matched_prediction_indices": sorted(match["prediction_index"]
                                                         for match in details["matches"]),
                }
            comparisons.extend(
                _comparison(f"{family}/{sample_key}/{field}", actual_sample[field], reference_value)
                for field, reference_value in reference_sample.items()
            )
    return comparisons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dirs", nargs="+", type=Path)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--mtfusion-source", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--absolute-tolerance", type=float, default=1e-6)
    args = parser.parse_args()
    if not math.isfinite(args.absolute_tolerance) or args.absolute_tolerance < 0:
        parser.error("absolute tolerance must be finite and nonnegative")
    report = {"absolute_tolerance": args.absolute_tolerance, "runs": {}}
    for run_dir in args.run_dirs:
        report["runs"][run_dir.name] = _compare(
            run_dir, args.data_root, args.mtfusion_source, args.absolute_tolerance,
        )
    checks = [check for values in report["runs"].values() for check in values]
    report["comparisons"] = len(checks)
    report["mismatches"] = sum(not check["matches"] for check in checks)
    report["max_absolute_difference"] = max(
        (check["absolute_difference"] for check in checks if check["absolute_difference"] is not None),
        default=0.0,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                           encoding="utf-8")
    print(f"{report['comparisons']} comparisons, {report['mismatches']} mismatches.")
    return bool(report["mismatches"])


if __name__ == "__main__":
    raise SystemExit(main())
