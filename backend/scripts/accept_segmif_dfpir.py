"""Run isolated API/worker acceptance for SegMiF and DFPIR on real test samples."""

import argparse
import csv
from dataclasses import replace
import json
from pathlib import Path
import sqlite3

from PIL import Image
from evaluation.api import create_app
from evaluation.run_inputs import Settings, file_digest, load_manifest
from evaluation.run_store import RunStore
from evaluation.worker import work_once


def require(response, status):
    if response.status_code != status:
        raise RuntimeError(f"HTTP {response.status_code}: {response.get_json()}")
    return response.get_json()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registrations", type=Path, required=True)
    parser.add_argument("--source-state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    settings = replace(Settings.from_env(), state_root=args.output / "state")
    settings.state_root.mkdir(exist_ok=True)
    client = create_app(settings).test_client()
    store = RunStore(settings.state_root / "runs.sqlite3")
    payloads = json.loads((args.registrations / "registration.json").read_text())
    payloads.append(json.loads((args.registrations / "dfpir-registration.json").read_text()))
    ids = {}
    for payload in payloads:
        ids[payload["name"]] = require(client.post("/api/model-packages", json=payload), 201)["model_id"]
    with sqlite3.connect(f"file:{args.source_state}?mode=ro", uri=True) as connection:
        pixel = next((identifier for identifier, raw in connection.execute(
            "SELECT id, package FROM model_packages") if json.loads(raw).get("package") == "pixel_average"), None)
        if not pixel:
            raise RuntimeError("Published pixel average package not found")
        package = json.loads(connection.execute("SELECT package FROM model_packages WHERE id=?", (pixel,)).fetchone()[0])
        from evaluation.run_store import models
        store.put(models, pixel, package=package)

    cases = [("fmb", "00043", None, ids["SegMiF-FMB"]),
             ("msrs", None, None, ids["SegMiF-MSRS"]),
             ("ddl-12", None, "IR_Noise", pixel), ("ddl-12", None, "VI_Noise", pixel)]
    report = {"device": args.device, "registered_models": ids, "cases": []}
    for index, (dataset, sample_id, condition, model_id) in enumerate(cases):
        manifest = load_manifest(settings, dataset)
        sample = next(item for item in manifest["scopes"]["test"]["samples"]
                      if (not sample_id or item["sample_id"] == sample_id)
                      and (not condition or item["condition"] == condition))
        payload = {"model_id": model_id, "dataset_id": dataset, "scope": "test", "device": args.device,
                   "selection_mode": "selected", "sample_keys": [sample["sample_key"]],
                   "metrics": ["piqe"] if condition else ["en", "piqe"], "seed": 12345}
        if condition:
            payload.update(condition=condition, preprocessor_model_id=ids["DFPIR-5D"])
        preview = require(client.post("/api/runs/preview", json=payload), 200)
        submitted = require(client.post("/api/runs", json={"preview_id": preview["preview_id"]},
                            headers={"Idempotency-Key": f"segmif-dfpir-acceptance-{index}"}), 202)
        if not work_once(settings, store, device=args.device):
            raise RuntimeError("Worker did not claim the acceptance run")
        run = require(client.get(f"/api/runs/{submitted['run_id']}"), 200)
        if run["status"] != "SUCCEEDED":
            raise RuntimeError(f"Run failed: {run}")
        output = settings.state_root / run["result"]["output_directory"]
        with (output / "samples.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != len(payload["metrics"]) or any(row["status"] != "ok" for row in rows):
            raise RuntimeError(f"Metric results failed: {rows}")
        artifacts = json.loads((output / "artifacts.json").read_text())[sample["sample_key"]]["artifacts"]
        expected = "enhanced_infrared" if condition == "IR_Noise" else "enhanced_visible" if condition else None
        if "fused_image" not in artifacts or (expected and expected not in artifacts):
            raise RuntimeError(f"Missing artifacts: {artifacts}")
        for artifact in artifacts.values():
            path = output / artifact["path"]
            if file_digest(path) != artifact["sha256"]:
                raise RuntimeError(f"Artifact digest differs: {path}")
            with Image.open(path) as image:
                if image.size != (sample["visible"]["width"], sample["visible"]["height"]):
                    raise RuntimeError(f"Artifact size differs: {path}")
        report["cases"].append({"dataset": dataset, "sample_key": sample["sample_key"], "condition": condition,
                                "run_id": submitted["run_id"], "metrics": rows, "artifacts": artifacts})
        (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(dataset, condition or sample["sample_id"], submitted["run_id"], flush=True)


if __name__ == "__main__":
    main()
