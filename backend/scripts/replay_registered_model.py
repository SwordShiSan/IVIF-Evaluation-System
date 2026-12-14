"""Run a registered model through the public evaluation API and retain its artifacts."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from PIL import Image

from evaluation.api import create_app
from evaluation.run_inputs import Settings, file_digest


def require(response, expected):
    if response.status_code != expected:
        raise RuntimeError(
            f"HTTP {response.status_code}: {response.get_data(as_text=True)[:2000]}"
        )
    return response.get_json()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--sample", action="append", required=True)
    parser.add_argument("--metric", action="append", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    settings = Settings.from_env()
    settings.state_root.mkdir(parents=True, exist_ok=True)
    client = create_app(settings).test_client()
    request = {
        "model_id": args.model_id,
        "dataset_id": args.dataset,
        "scope": args.scope,
        "sample_ids": args.sample,
        "metrics": args.metric,
        "device": args.device,
        "seed": args.seed,
        "purpose": "acceptance",
        "task_mode": "auto",
    }
    preview = require(client.post("/api/runs/preview", json=request), 200)
    submitted = require(
        client.post(
            "/api/runs",
            json={"preview_id": preview["preview_id"]},
            headers={"Idempotency-Key": uuid4().hex},
        ),
        202,
    )
    run_id = submitted["run_id"]
    print(json.dumps({"stage": "run", "run_id": run_id,
                      "device": args.device, "samples": args.sample}, ensure_ascii=False),
          flush=True)
    subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)

    status = require(client.get(f"/api/runs/{run_id}"), 200)
    if status["status"] != "SUCCEEDED":
        raise RuntimeError(f"Run {run_id} ended as {status['status']}: {status.get('result')}")
    result = status["result"]
    output = settings.state_root / result["output_directory"]
    config = json.loads((output / "config.json").read_text(encoding="utf-8"))
    artifacts = json.loads((output / "artifacts.json").read_text(encoding="utf-8"))
    with (output / "samples.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    metric_rows = [row for row in rows if row.get("metric") in args.metric]
    expected_metric_rows = len(config["samples"]) * len(args.metric)
    if len(metric_rows) != expected_metric_rows:
        raise RuntimeError(
            f"Expected {expected_metric_rows} metric rows, found {len(metric_rows)}"
        )
    if any(row.get("status") not in {"ok", "positive_infinity", "negative_infinity"}
           for row in metric_rows):
        raise RuntimeError("One or more requested metric rows failed")

    fused = []
    for sample in config["samples"]:
        key = sample["sample_key"]
        artifact = artifacts[key]["artifacts"]["fused_image"]
        image_path = output / artifact["path"]
        digest = file_digest(image_path)
        if digest != artifact["sha256"]:
            raise RuntimeError(f"Fused image digest mismatch for {key}")
        with Image.open(image_path) as image:
            image.load()
            if image.size != (sample["visible"]["width"], sample["visible"]["height"]):
                raise RuntimeError(f"Fused image dimensions differ for {key}")
            dimensions = list(image.size)
        fused.append({"sample_key": key, "path": artifact["path"],
                      "sha256": digest, "dimensions": dimensions})

    report = {
        "status": status["status"],
        "run_id": run_id,
        "model_id": args.model_id,
        "dataset_id": args.dataset,
        "scope": args.scope,
        "sample_ids": args.sample,
        "metrics": args.metric,
        "device": args.device,
        "seed": args.seed,
        "metric_status_counts": dict(Counter(row["status"] for row in metric_rows)),
        "output_directory": result["output_directory"],
        "samples_csv": str(output / "samples.csv"),
        "summary_csv": str(output / "summary.csv"),
        "fused_images": fused,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report | {"report": str(args.report)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
