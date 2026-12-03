"""Exercise the stage-two API and independent worker on the four reference runs."""

import argparse
import csv
import json
import subprocess
import sys
from uuid import uuid4

from .api import create_app
from .metrics import METRICS
from .run_inputs import Settings, device_field


CASES = (
    {"dataset_id": "fmb", "scope": "val", "sample_ids": ["00043", "00044"], "metric_count": 18},
    {"dataset_id": "ddl-12", "scope": "test", "condition": "llsn",
     "sample_ids": ["010167", "010189"], "metric_count": 6},
    {"dataset_id": "ddl-12", "scope": "test", "condition": "rhrn",
     "sample_ids": ["010167", "010189"], "metric_count": 6},
    {"dataset_id": "llvip", "scope": "val", "sample_ids": ["190001", "190002"], "metric_count": 18},
)


def require(response, status):
    if response.status_code != status:
        raise RuntimeError(f"HTTP {response.status_code}: {response.get_data(as_text=True)}")
    return response.get_json()


def verify_csv(client, run_id, expected):
    detail = client.get(f"/api/runs/{run_id}/csv/samples")
    with detail:
        if detail.status_code != 200:
            raise RuntimeError(f"Run {run_id} has no samples CSV")
        records = list(csv.DictReader(detail.get_data(as_text=True).splitlines()))
    identities = {(record["sample_key"], record["metric"]) for record in records}
    paths = {record["fused_image"] for record in records}
    if len(records) != expected * 2 or len(identities) != len(records) or "" in paths or len(paths) != 2:
        raise RuntimeError(f"Run {run_id} did not publish two complete sets of metric rows")
    issues = [record for record in records if record["status"] != "ok"]
    if issues:
        raise RuntimeError(f"Run {run_id} metric failures: {json.dumps(issues, ensure_ascii=False)}")
    summary = client.get(f"/api/runs/{run_id}/csv/summary")
    with summary:
        if summary.status_code != 200:
            raise RuntimeError(f"Run {run_id} has no summary CSV")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cpu", type=device_field)
    parser.add_argument("--adafusion-weight", required=True, help="Relative to IVIF_MODEL_ROOT")
    parser.add_argument("--package", choices=("adafusion", "pixel_average"),
                        help="Optionally run one registered adapter")
    parser.add_argument("--dataset", choices=sorted({case["dataset_id"] for case in CASES}),
                        help="Optionally run one dataset for focused recovery")
    args = parser.parse_args()
    settings = Settings.from_env()
    client = create_app(settings).test_client()
    failed = False
    packages = (
        ("AdaFusion", "adafusion", args.adafusion_weight),
        ("Pixel average", "pixel_average", None),
    )
    if args.package:
        packages = tuple(item for item in packages if item[1] == args.package)
    for name, package, weight in packages:
        model = require(client.post("/api/model-packages", json={
            "name": name, "package": package, "entry": "adapter.py", "weight": weight,
        }), 201)
        cases = tuple(case for case in CASES if not args.dataset or case["dataset_id"] == args.dataset)
        for case in cases:
            selection = {key: value for key, value in case.items() if key != "metric_count"}
            selected_metrics = sorted(
                metric for metric, spec in METRICS.items()
                if spec.family == "iqa"
            ) if case["dataset_id"] == "ddl-12" else sorted(
                metric for metric, spec in METRICS.items() if spec.family in {"fusion", "iqa"}
            )
            preview = require(client.post("/api/runs/preview", json={
                "model_id": model["model_id"], "device": args.device,
                "metrics": selected_metrics, **selection,
            }), 200)
            submission = require(client.post("/api/runs",
                json={"preview_id": preview["preview_id"]}, headers={"Idempotency-Key": uuid4().hex},
            ), 202)
            run_id = submission["run_id"]
            print(json.dumps({"model": package, "dataset_id": case["dataset_id"],
                              "device": args.device, "run_id": run_id}), flush=True)
            subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
            status = require(client.get(f"/api/runs/{run_id}"), 200)
            print(json.dumps(status, ensure_ascii=False), flush=True)
            try:
                verify_csv(client, run_id, case["metric_count"])
            except RuntimeError as error:
                print(error, file=sys.stderr, flush=True)
                failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
