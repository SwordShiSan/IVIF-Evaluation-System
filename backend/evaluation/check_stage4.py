"""Run the stage-four acceptance selections using the public API and worker."""

import argparse
import csv
import json
import subprocess
import sys
from uuid import uuid4

from .api import create_app
from .check_stage2 import require
from .check_stage3 import FUSION_IQA
from .downstream import default_bindings_path
from .model_runner import DOWNSTREAM_ARTIFACTS
from .run_inputs import Settings, device_field, file_digest


CASES = {
    "m3fd": (["00048", "00736"], "detection", ("map50", "map50_95")),
    "fmb": (["00043", "00044"], "segmentation", ("miou",)),
    "msrs": (["00004N", "00008N"], "segmentation", ("miou",)),
}


def verify(settings, status, expected_weight_source, metrics):
    directory = settings.state_root / status["result"]["output_directory"]
    config = json.loads((directory / "config.json").read_bytes())
    protocol = config["task_protocol"]
    family = CASES[config["dataset_id"]][1]
    task = json.loads((directory / "task-results.json").read_bytes())[family]
    index = json.loads((directory / "artifacts.json").read_bytes())
    expected_source = "native" if expected_weight_source == "native" else "cascade"
    if protocol["source"] != expected_source or len(config["plan"]) != (1 if expected_source == "native" else 2):
        raise RuntimeError("The plan did not resolve the requested task source")
    if protocol.get("weight_source", "native") != expected_weight_source:
        raise RuntimeError("Unexpected task weight source")
    with (directory / "samples.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    sample_keys = {sample["sample_key"] for sample in config["samples"]}
    pairs = {(row["sample_key"], row["metric"]) for row in rows}
    if len(rows) != len(pairs) or pairs != {(key, metric) for key in sample_keys for metric in metrics}:
        raise RuntimeError("Missing or duplicate metric rows")
    for key in sample_keys:
        record = index[key]
        files = record["artifacts"]
        fused = files["fused_image"]
        prediction = files[DOWNSTREAM_ARTIFACTS[family]]
        if any(file_digest(directory / asset["path"]) != asset["sha256"] for asset in (fused, prediction)):
            raise RuntimeError(f"Artifact digest mismatch for {key}")
        if (expected_source == "cascade"
                and record["metadata"]["downstream"]["input_sha256"] != fused["sha256"]):
            raise RuntimeError(f"Downstream consumed a different fusion PNG for {key}")
        for row in (row for row in rows if row["sample_key"] == key):
            if row["fused_image"] != fused["path"] or row["status"] != "ok":
                raise RuntimeError(f"Invalid metric row: {row}")
    if len(sample_keys) == 2 and config["dataset_id"] == "m3fd" and task["target_count"] != 11:
        raise RuntimeError("M3FD acceptance requires 11 reference boxes")
    if len(sample_keys) == 2 and config["dataset_id"] == "fmb" and task["valid_pixels"] != 960_000:
        raise RuntimeError("FMB acceptance requires 960000 valid pixels")
    return config, task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cpu", type=device_field)
    parser.add_argument("--dataset", choices=CASES, action="append")
    parser.add_argument("--package", default="adafusion")
    parser.add_argument("--weight", help="Relative checkpoint path, defaults to the AdaFusion checkpoint")
    parser.add_argument("--source", choices=("default", "user", "native"), default="default")
    parser.add_argument("--task-only", action="store_true")
    parser.add_argument("--one-sample", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    client = create_app(settings).test_client()
    weight = args.weight
    if weight is None and args.package == "adafusion":
        weight = "adafusion-checkpoint.pth"
    model = require(client.post("/api/model-packages", json={
        "name": args.package, "package": args.package, "entry": "adapter.py", "weight": weight,
    }), 201)
    for dataset in args.dataset or CASES:
        samples, family, task_metrics = CASES[dataset]
        metrics = list(task_metrics) if args.task_only else sorted(FUSION_IQA.union(task_metrics))
        body = {"model_id": model["model_id"], "dataset_id": dataset, "scope": "val",
                "sample_ids": samples[:1] if args.one_sample else samples, "device": args.device,
                "seed": 12345, "metrics": metrics,
                "task_mode": "native" if args.source == "native" else "cascade"}
        if args.source == "user":
            bindings = json.loads(default_bindings_path(settings).read_bytes())
            body["downstream_model_id"] = bindings[dataset][family]
        preview = require(client.post("/api/runs/preview", json=body), 200)
        reply = require(client.post("/api/runs", json={"preview_id": preview["preview_id"]},
                                    headers={"Idempotency-Key": uuid4().hex}), 202)
        run_id = reply["run_id"]
        print(json.dumps({"dataset": dataset, "run_id": run_id, "source": args.source}), flush=True)
        subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
        status = require(client.get(f"/api/runs/{run_id}"), 200)
        if status["status"] != "SUCCEEDED":
            raise RuntimeError(f"Run {run_id}: {status}")
        config, task = verify(settings, status, args.source, metrics)
        print(json.dumps({"run_id": run_id, "device": config["device"], "status": status["status"],
                          "scores": {metric: task[metric] for metric in task_metrics},
                          "weight_sha256": config["task_protocol"]["weight_sha256"],
                          "metric_counts": status["result"]["metric_status_counts"]}), flush=True)


if __name__ == "__main__":
    main()
