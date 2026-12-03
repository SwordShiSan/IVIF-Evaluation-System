"""Exercise the native MTFusion API and worker on the two reference selections."""

import argparse
import csv
import json
import math
import subprocess
import sys
from uuid import uuid4

from PIL import Image

from .api import create_app
from .check_stage2 import require
from .run_inputs import Settings, checked_path, device_field, file_digest


CASES = {
    "m3fd": {
        "samples": ["00048", "00736"], "family": "detection", "size": (1024, 768),
        "artifact": "detections", "metrics": ("map50", "map50_95"), "class_count": 6, "task_id": 1,
        "csv": "detection-matches",
    },
    "fmb": {
        "samples": ["00043", "00044"], "family": "segmentation", "size": (800, 600),
        "artifact": "segmentation_mask", "metrics": ("miou",), "class_count": 15, "task_id": 2,
        "csv": "confusion-matrix",
    },
}
FUSION_IQA = {
    "en", "sd", "sf", "ag", "mi", "mse", "cc", "psnr", "scd", "viff", "qabf", "ssim",
    "niqe", "brisque", "musiq", "clipiqa+", "tres", "piqe",
}


def _expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def _csv_rows(client, run_id, name):
    with client.get(f"/api/runs/{run_id}/csv/{name}") as response:
        _expect(response.status_code == 200, f"Run {run_id} has no {name} CSV")
        return list(csv.DictReader(response.get_data(as_text=True).splitlines()))


def _document(directory, filename):
    return json.loads((directory / filename).read_bytes())


def _check_file(directory, asset):
    path = checked_path(directory, asset["path"])
    _expect(file_digest(path) == asset["sha256"], f"Published digest differs: {asset['path']}")
    return path


def _verify_task(client, run_id, directory, config, case):
    family = case["family"]
    result = _document(directory, "task-results.json")[family]
    _expect(result["evaluated_count"] == 2 and result["failed_count"] == 0, f"Incomplete {family} evaluation")
    rows = _csv_rows(client, run_id, "classes")
    _expect([int(row["class_id"]) for row in rows] == list(range(case["class_count"])),
            f"Incomplete {family} class results")
    details = _csv_rows(client, run_id, case["csv"])
    if family == "detection":
        targets = sum(len(sample["label"]["boxes"]) for sample in config["samples"])
        matched_or_missed = sum(row["status"] in {"tp", "fn"} for row in details)
        _expect(targets == matched_or_missed == 11, "Detection details must account for 11 ground truth boxes")
    else:
        _expect(len(details) == 15**2 and sum(int(row["pixels"]) for row in details) == 960_000,
                "The 15-class confusion matrix must account for 960,000 valid pixels")
        _expect(config["task_protocol"]["exclude_from_mean"] == [13],
                "FMB reference mIoU must exclude Bicycle (ID 13)")
    return {metric: result[metric] for metric in case["metrics"]}


def verify_run(client, settings, run_id):
    status = require(client.get(f"/api/runs/{run_id}"), 200)
    _expect(status["status"] == "SUCCEEDED", f"Run {run_id} ended with {status}")
    directory = settings.state_root / status["result"]["output_directory"]
    config = _document(directory, "config.json")
    case = CASES[config["dataset_id"]]
    _expect(config["scope"] == "val" and config["seed"] == 12345, "Unexpected scope or seed")
    _expect([sample["sample_id"] for sample in config["samples"]] == case["samples"],
            "Unexpected frozen sample order")
    task_protocol = config["task_protocol"]
    _expect(task_protocol["source"] == "native" and task_protocol["weight_sha256"]
            and len(config["plan"]) == 1
            and set(config["plan"][0]["artifacts"]) == {"fused_image", case["artifact"]},
            "Expected one native invocation for fusion and the parallel task output")

    samples = _csv_rows(client, run_id, "samples")
    summary = _csv_rows(client, run_id, "summary")
    sample_keys = {sample["sample_key"] for sample in config["samples"]}
    metrics = FUSION_IQA.union(case["metrics"])
    pairs = {(row["sample_key"], row["metric"]) for row in samples}
    _expect(len(samples) == len(pairs) and pairs == {(key, metric) for key in sample_keys for metric in metrics},
            "Expected two complete sets of fusion, IQA and task metric rows")
    _expect(all(row["status"] == "ok" for row in samples), "All acceptance sample rows must succeed")
    _expect(all(row["device"] == (config["device"] if row["family"] == "iqa" else "cpu") for row in samples),
            "Unexpected metric execution device")
    _expect(len(summary) == len(metrics) and {row["metric"] for row in summary} == metrics
            and all(row["planned_count"] == "2" and row["success_count"] == "2" for row in summary),
            "Every metric must use both selected samples")

    artifacts = _document(directory, "artifacts.json")
    _expect(set(artifacts) == sample_keys, "Unexpected artifact sample keys")
    for order, sample in enumerate(config["samples"]):
        key = sample["sample_key"]
        item = artifacts[key]
        indexed = item["artifacts"]
        _expect(set(indexed) == {"fused_image", case["artifact"]} and not item["error"],
                f"Missing a native output for {key}")
        metadata = item["metadata"]
        _expect(metadata["ordered_index"] == order and metadata["task_id"] == case["task_id"]
                and metadata["seed"] == config["seed"]
                and metadata["agnostic_prompt"] and metadata["task_prompt"],
                f"Missing or inconsistent prompt metadata for {key}")
        sam = metadata.get("sam")
        from_directory = any("source_path" in sample[name] for name in ("vis_sam", "inf_sam"))
        if from_directory or sam is not None:
            _expect(sam == {
                "vis_sha256": sample["vis_sam"]["sha256"], "inf_sha256": sample["inf_sam"]["sha256"],
                "encoder_stages": [2, 3, 4],
            }, f"Missing or inconsistent SAM forward evidence for {key}")
        with Image.open(_check_file(directory, indexed["fused_image"])) as image:
            _expect((image.format, image.mode, image.size) == ("PNG", "RGB", case["size"]),
                    f"Unexpected fused image format or size for {key}")
        prediction = _check_file(directory, indexed[case["artifact"]])
        if case["artifact"] == "segmentation_mask":
            with Image.open(prediction) as image:
                _expect((image.format, image.mode, image.size) == ("PNG", "L", case["size"]),
                        f"Unexpected class mask format or size for {key}")
        for row in samples:
            if row["sample_key"] != key:
                continue
            _expect(row["fused_image"] == indexed["fused_image"]["path"], f"Fused image link differs for {key}")
            if row["family"] == case["family"]:
                _expect(row["prediction"] == indexed[case["artifact"]]["path"] and not row["score"],
                        f"Task prediction link or aggregation differs for {key}")
            else:
                _expect(math.isfinite(float(row["score"])), f"Non-finite reference score for {key}")

    scores = _verify_task(client, run_id, directory, config, case)
    _expect(all(value is not None and math.isfinite(value) for value in scores.values()),
            "Expected finite dataset-level scores")
    return {
        "run_id": run_id, "dataset_id": config["dataset_id"], "status": status["status"],
        "device": config["device"], "sample_ids": case["samples"],
        "submitted_at": status["created_at"], "finished_at": status["updated_at"],
        "fusion_iqa_rows": 2 * len(FUSION_IQA), "task_scores": scores,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cpu", type=device_field)
    parser.add_argument("--package", default="mtfusion-sam", help="Relative to IVIF_MODEL_ROOT")
    parser.add_argument("--weight", default="fdsc_TA_TR_epoch-46.pth", help="Relative to IVIF_MODEL_ROOT")
    parser.add_argument("--dataset", choices=CASES, action="append")
    execution = parser.add_mutually_exclusive_group()
    execution.add_argument("--submit-only", action="store_true")
    execution.add_argument("--verify-run", action="append", metavar="RUN_ID")
    args = parser.parse_args()
    settings = Settings.from_env()
    client = create_app(settings).test_client()
    if args.verify_run:
        for run_id in args.verify_run:
            print(json.dumps(verify_run(client, settings, run_id)), flush=True)
        return

    model = require(client.post("/api/model-packages", json={
        "name": "MTFusion", "package": args.package, "entry": "adapter.py", "weight": args.weight,
    }), 201)
    for dataset in args.dataset or CASES:
        case = CASES[dataset]
        preview = require(client.post("/api/runs/preview", json={
            "model_id": model["model_id"], "dataset_id": dataset, "scope": "val",
            "sample_ids": case["samples"], "device": args.device, "seed": 12345,
        }), 200)
        _expect(preview["planned_count"] == 2 and preview["context"]
                and preview["task_protocol"]["source"] == "native",
                f"Preview did not resolve the native MTFusion context: {preview}")
        body = {"preview_id": preview["preview_id"]}
        headers = {"Idempotency-Key": uuid4().hex}
        run = require(client.post("/api/runs", json=body, headers=headers), 202)
        repeated = require(client.post("/api/runs", json=body, headers=headers), 202)
        run_id = run["run_id"]
        _expect(repeated["run_id"] == run_id, "Repeated submission created a second run")
        print(json.dumps({"run_id": run_id, "dataset_id": dataset, "device": args.device,
                          "preview_id": preview["preview_id"]}), flush=True)
        if not args.submit_only:
            subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
            print(json.dumps(verify_run(client, settings, run_id)), flush=True)


if __name__ == "__main__":
    main()
