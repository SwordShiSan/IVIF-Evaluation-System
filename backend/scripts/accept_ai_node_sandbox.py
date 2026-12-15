"""Exercise a published AI-generated package through the isolated runner on one node."""

import argparse
import json
from pathlib import Path
import sqlite3

from evaluation.model_runner import ai_sandbox_available, infer_model
from evaluation.run_inputs import Settings, load_manifest, select_samples, stage_sample, verify_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {"sandbox_available": ai_sandbox_available(), "device": args.device}
    args.output.mkdir(parents=True, exist_ok=True)
    if not report["sandbox_available"]:
        (args.output / "report.json").write_text(json.dumps(report), encoding="utf-8")
        raise SystemExit(2)
    with sqlite3.connect(f"file:{args.registry}?mode=ro", uri=True) as connection:
        row = connection.execute("SELECT package FROM model_packages WHERE id=?", (args.model_id,)).fetchone()
    if not row:
        raise ValueError("Model is not registered")
    package = json.loads(row[0])
    settings = Settings.from_env()
    directory, weight = verify_package(settings, package)
    manifest = load_manifest(settings, "fmb")
    sample, = select_samples(manifest, "test", None, ["00043"])
    data = args.output / "input"
    stage_sample(settings.data_root, sample, data)
    result = infer_model(directory, package["entry"], package["runtime"]["cpu"], data, weight,
                         args.output / "artifacts", {"device": args.device, "seed": 12345,
                         "samples": [sample], "inputs": ["infrared", "visible"],
                         "artifacts": ["fused_image"], "weight_sha256": package["weight_sha256"]})
    report.update(model_id=args.model_id, result=result)
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if any(item.get("error") or "fused_image" not in item.get("artifacts", {}) for item in result["samples"]):
        raise RuntimeError("Isolated inference did not produce the fused image")
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
