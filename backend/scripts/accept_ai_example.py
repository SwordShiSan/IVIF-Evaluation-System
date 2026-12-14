"""Run the public AI import workflow for a small, non-MTFusion algorithm example."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from evaluation.api import create_app
from evaluation.run_inputs import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--weight", required=True, help="Archive-relative checkpoint path")
    parser.add_argument("--dataset", default="m3fd")
    parser.add_argument("--scope", default="val")
    parser.add_argument("--sample", action="append", required=True)
    parser.add_argument("--metric", action="append", default=["en"])
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--training-dataset", action="append", default=[], metavar="ID[:SPLIT]")
    parser.add_argument("--training-unknown", action="store_true")
    parser.add_argument("--notes", default="")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    if bool(args.training_dataset) == args.training_unknown:
        parser.error("choose exactly one of --training-dataset or --training-unknown")
    if not args.archive.is_file():
        parser.error("algorithm archive does not exist")

    if args.training_unknown:
        training = {"status": "unknown", "datasets": []}
    else:
        rows = []
        for value in args.training_dataset:
            dataset, separator, split = value.partition(":")
            rows.append({"dataset_id": dataset, "split": split if separator else None})
        training = {"status": "declared", "datasets": rows}

    settings = Settings.from_env()
    settings.state_root.mkdir(parents=True, exist_ok=True)
    client = create_app(settings).test_client()
    config = {
        "name": args.name,
        "weight": args.weight,
        "training": training,
        "notes": args.notes,
        "smoke": [{"dataset_id": args.dataset, "scope": args.scope,
                   "sample_ids": args.sample, "metrics": sorted(set(args.metric)),
                   "device": args.device, "task_mode": "auto"}],
    }
    with args.archive.open("rb") as stream:
        response = client.post("/api/algorithm-imports", data={
            "archive": (stream, args.archive.name),
            "config": json.dumps(config, ensure_ascii=False),
        }, content_type="multipart/form-data")
    if response.status_code != 202:
        raise RuntimeError(f"Public import endpoint returned HTTP {response.status_code}: "
                           f"{response.get_data(as_text=True)[:2000]}")
    identifier = response.get_json()["id"]
    print(json.dumps({"stage": "queued", "import_id": identifier,
                      "dataset": args.dataset, "samples": args.sample,
                      "device": args.device, "training_status": training["status"]},
                     ensure_ascii=False), flush=True)
    subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
    job_response = client.get(f"/api/algorithm-imports/{identifier}")
    job = job_response.get_json()
    result = job.get("result") or {}
    attempts = [{key: entry.get(key) for key in
                 ("attempt", "status", "stage", "error", "model_id", "validations")}
                for entry in result.get("attempts", [])]
    report = {"status": job.get("status"), "import_id": identifier,
              "training": training, "model_id": result.get("model_id"),
              "error": result.get("error") or result.get("message"),
              "attempts": attempts}
    output = args.report or settings.state_root / "acceptance" / (
        f"ai-example-{re.sub(r'[^a-z0-9-]+', '-', args.name.lower()).strip('-')[:40]}-{identifier[:8]}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report | {"report": str(output)}, ensure_ascii=False), flush=True)
    if job.get("status") != "SUCCEEDED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
