"""Independently audit the AIRST-CS full-scope GPU evaluation artifacts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import sys
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from evaluation.run_inputs import Settings, load_manifest
from scripts.run_dataset_metric_batches import validate_metric_coverage


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _verify_png(path: Path, dimensions: list[int], digest: str) -> None:
    resolved = path.resolve(strict=True)
    with resolved.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise RuntimeError(f"Invalid PNG header: {path}")
    actual_dimensions = list(struct.unpack(">II", header[16:24]))
    if actual_dimensions != dimensions:
        raise RuntimeError(f"PNG dimensions differ for {path}: {actual_dimensions} != {dimensions}")
    sha256 = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha256.update(chunk)
    if sha256.hexdigest() != digest:
        raise RuntimeError(f"PNG digest mismatch: {path}")


def verify(work_root: Path, iqa_cache: Path) -> dict:
    work_root = work_root.resolve(strict=True)
    iqa_cache = iqa_cache.resolve(strict=True)
    reports = work_root / "reports"
    acceptance = json.loads((work_root / "acceptance-report.json").read_text(encoding="utf-8"))
    full_report = json.loads((reports / "airst-cs-full-scope.json").read_text(encoding="utf-8"))
    progress = json.loads((reports / "batch-progress.json").read_text(encoding="utf-8"))
    dataset = full_report["datasets"]["airst-cs"]
    full_scope = acceptance["full_scope"]
    settings = Settings(
        data_root=work_root / "data", catalog_root=work_root / "catalog",
        model_root=work_root / "models", state_root=work_root / "state",
        iqa_cache=iqa_cache,
    )
    manifest = load_manifest(settings, "airst-cs")
    sample_ids = [sample["sample_id"] for sample in manifest["scopes"]["test"]["samples"]]
    metrics = full_scope["metrics"]
    if acceptance.get("status") != "SUCCEEDED" or full_report.get("status") != "SUCCEEDED":
        raise RuntimeError("Acceptance or full-scope report is not successful")
    if progress.get("status") != "SUCCEEDED" or len(progress.get("batches", [])) != 37:
        raise RuntimeError("Batch progress is incomplete")
    if len(sample_ids) != 368 or len(set(sample_ids)) != 368:
        raise RuntimeError(f"Unexpected manifest sample count: {len(sample_ids)}")
    flattened_ids = [sample_id for batch in progress["batches"] for sample_id in batch["sample_ids"]]
    if flattened_ids != sample_ids:
        raise RuntimeError("Batch sample order does not match the frozen test manifest")
    if any(batch.get("status") != "SUCCEEDED" for batch in progress["batches"]):
        raise RuntimeError("At least one batch failed")

    expected_rows = len(sample_ids) * len(metrics)
    samples_csv = Path(dataset["samples_csv"])
    rows = _read_csv(samples_csv)
    validate_metric_coverage(
        rows, sample_ids=sample_ids, metrics=metrics,
        status_counts=dataset["metric_status_counts"],
    )
    if len(rows) != expected_rows or dataset.get("metric_row_count") != expected_rows:
        raise RuntimeError(f"Unexpected metric row count: {len(rows)} != {expected_rows}")
    if dataset.get("fused_image_count") != len(sample_ids):
        raise RuntimeError("Aggregate fused-image count differs from the manifest")

    fused_records = []
    for batch in progress["batches"]:
        batch_report = json.loads(Path(batch["report_path"]).read_text(encoding="utf-8"))
        if batch_report.get("status") != "SUCCEEDED":
            raise RuntimeError(f"Failed batch report: {batch['report_path']}")
        output_value = Path(batch_report["output_directory"])
        output_directory = (output_value if output_value.is_absolute()
                            else settings.state_root / output_value).resolve(strict=True)
        for image in batch_report.get("fused_images", []):
            image_path = (output_directory / image["path"]).resolve(strict=True)
            if not image_path.is_relative_to(output_directory):
                raise RuntimeError(f"Fused image path escaped its run directory: {image_path}")
            _verify_png(image_path, image["dimensions"], image["sha256"])
            fused_records.append(image)
    fused_sample_ids = [record["sample_key"].rsplit("/", 1)[-1] for record in fused_records]
    if len(fused_records) != 368 or fused_sample_ids != sample_ids:
        raise RuntimeError("Fused PNGs do not cover the test manifest exactly once")

    summary_rows = _read_csv(Path(dataset["summary_csv"]))
    if {row.get("metric") for row in summary_rows} != set(metrics):
        raise RuntimeError("Summary CSV does not contain exactly the requested metrics")
    return {
        "status": "VERIFIED",
        "dataset_id": "airst-cs",
        "scope": "test",
        "device": full_report["device"],
        "sample_count": len(sample_ids),
        "metric_count": len(metrics),
        "metric_rows": len(rows),
        "metric_status_counts": dict(Counter(row["status"] for row in rows)),
        "fused_png_count": len(fused_records),
        "batch_count": len(progress["batches"]),
        "summary_metric_count": len(summary_rows),
        "samples_csv": str(samples_csv),
        "samples_csv_sha256": hashlib.sha256(samples_csv.read_bytes()).hexdigest(),
        "excluded_sample_ids": full_scope.get("excluded_sample_ids", []),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--iqa-cache", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.work_root, args.iqa_cache), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
