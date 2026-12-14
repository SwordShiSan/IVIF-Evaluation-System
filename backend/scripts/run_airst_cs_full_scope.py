"""Run and validate all fusion/IQA metrics over the published AIRST-CS test scope."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from evaluation.metrics import METRICS
from evaluation.run_inputs import Settings, load_manifest
from scripts.run_dataset_metric_batches import run_batches


def run_full_scope(work_root: Path, iqa_cache: Path, device: str = "cuda:3",
                   batch_size: int = 10, resume: bool = False) -> dict:
    work_root = work_root.resolve(strict=True)
    iqa_cache = iqa_cache.resolve(strict=True)
    report_path = work_root / "acceptance-report.json"
    if not report_path.is_file():
        raise FileNotFoundError("Run the AIRST-CS import and smoke acceptance first")
    acceptance = json.loads(report_path.read_text(encoding="utf-8"))
    if acceptance.get("dataset_id") != "airst-cs" or not acceptance.get("model_id"):
        raise ValueError("Acceptance report does not contain the registered AIRST-CS model")

    settings = Settings(
        data_root=work_root / "data", catalog_root=work_root / "catalog",
        model_root=work_root / "models", state_root=work_root / "state",
        iqa_cache=iqa_cache,
    )
    manifest = load_manifest(settings, "airst-cs")
    samples = manifest["scopes"]["test"]["samples"]
    if len(samples) != 368:
        raise ValueError(f"Expected 368 samples in the cleaned manifest, found {len(samples)}")
    metrics = [identifier for identifier, spec in METRICS.items()
               if spec.family in {"fusion", "iqa"}]
    output_path = work_root / "reports" / "airst-cs-full-scope.json"
    result = run_batches(
        settings=settings, datasets=["airst-cs"], scopes={"airst-cs": "test"},
        metrics=metrics, model_id=acceptance["model_id"], device=device,
        seed=12345, batch_size=batch_size, report_path=output_path,
        backend_root=BACKEND_ROOT, resume=resume,
    )
    dataset = result["datasets"]["airst-cs"]
    expected_rows = len(samples) * len(metrics)
    counts = dataset["metric_status_counts"]
    if (result.get("status") != "SUCCEEDED" or dataset.get("sample_count") != len(samples)
            or dataset.get("metric_row_count") != expected_rows
            or dataset.get("fused_image_count") != len(samples)
            or sum(counts.values()) != expected_rows or counts.get("failed", 0)):
        raise RuntimeError("Full-scope AIRST-CS acceptance is incomplete: " + json.dumps(
            {"dataset": dataset, "expected_rows": expected_rows}, ensure_ascii=False))

    acceptance["status"] = "SUCCEEDED"
    acceptance["full_scope"] = {
        **dataset,
        "device": device, "seed": 12345, "metrics": metrics,
        "expected_metric_rows": expected_rows,
        "excluded_sample_ids": acceptance.get("excluded_sample_ids", []),
        "batch_progress": str(output_path.with_name("batch-progress.json")),
    }
    report_path.write_text(json.dumps(acceptance, ensure_ascii=False, indent=2), encoding="utf-8")
    return acceptance["full_scope"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--iqa-cache", type=Path, required=True,
                        help="Existing PyTorch cache; no checkpoints are copied")
    parser.add_argument("--device", default="cuda:3")
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    result = run_full_scope(args.work_root, args.iqa_cache, args.device,
                            args.batch_size, args.resume)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
