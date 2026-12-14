"""Run an isolated importer, catalog, model-registration, and fusion-metric acceptance."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import time
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from evaluation.asset_catalog import ensure_algorithm_release
from evaluation.api import preview_run, register_package
from evaluation.dataset_import import publish_dataset_release, validate_dataset_import
from evaluation.datasets import _digest
from evaluation.metrics import METRICS, iqa_resource_paths
from evaluation.run_inputs import Settings, load_manifest
from evaluation.run_store import RunStore, models
from evaluation.worker import evaluate


def _stage_iqa_cache(source_cache: Path, target_cache: Path, metric_ids: list[str]) -> list[dict]:
    """Copy only the declared IQA resources into this isolated run's cache."""
    source_cache = source_cache.resolve(strict=True)
    staged = []
    for metric_id in metric_ids:
        for source in iqa_resource_paths(metric_id, source_cache):
            if not source.is_file():
                continue
            if source.is_symlink():
                raise ValueError(f"IQA resource must be a regular file: {source}")
            relative = source.relative_to(source_cache / "hub")
            target = target_cache / "hub" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            staged.append({"metric": metric_id, "path": relative.as_posix(),
                           "bytes": target.stat().st_size})
    return staged


def accept(prepared_root: Path, work_root: Path, pixel_average_package: Path,
           sample_count: int | None = 2, device: str = "cpu", include_iqa: bool = False,
           iqa_cache_source: Path | None = None, reuse_existing: bool = False,
           sample_offset: int = 0) -> dict:
    if type(sample_offset) is not int or sample_offset < 0:
        raise ValueError("sample_offset must be a non-negative integer")
    if sample_count is None and sample_offset:
        raise ValueError("sample_offset must be zero when evaluating the complete scope")
    prepared_root = prepared_root.resolve(strict=not reuse_existing)
    pixel_average_package = pixel_average_package.resolve(strict=not reuse_existing)
    if not reuse_existing and not (prepared_root / "dataset-import.json").is_file():
        raise ValueError("prepared_root must contain dataset-import.json")
    if not reuse_existing and not (pixel_average_package / "adapter.py").is_file():
        raise ValueError("pixel_average_package must contain adapter.py")
    if sample_count is not None and sample_count < 1:
        raise ValueError("sample_count must be positive, or None for the full scope")
    work_root = work_root.resolve()
    if reuse_existing and not work_root.is_dir():
        raise FileNotFoundError(f"Cannot reuse missing acceptance root: {work_root}")
    if not reuse_existing and work_root.exists():
        raise FileExistsError(f"Isolated acceptance root already exists: {work_root}")
    if not reuse_existing:
        work_root.mkdir(parents=True)

    data_root = work_root / "data"
    catalog_root = work_root / "catalog"
    model_root = work_root / "models"
    state_root = work_root / "state"
    iqa_cache = work_root / "iqa-cache"
    asset_root = work_root / "assets"
    staging_root = asset_root / "staging"
    staged = staging_root / "nii-cu-mapd-prepared"
    if not reuse_existing:
        for path in (data_root, catalog_root, model_root, state_root, iqa_cache, staging_root):
            path.mkdir(parents=True, exist_ok=True)
        shutil.copytree(prepared_root, staged)
    else:
        prior_report_path = work_root / "acceptance-report.json"
        if not prior_report_path.is_file():
            raise ValueError("Reuse requires a completed acceptance-report.json")
        prior_report = json.loads(prior_report_path.read_text(encoding="utf-8"))
        if (prior_report.get("status") not in {"SUCCEEDED", "ACCEPTED_WITH_UNDEFINED_METRIC_VALUES"}
                or prior_report.get("dataset_release", {}).get("dataset_id") != "nii-cu-mapd"):
            raise ValueError("Reuse requires a successful NII-CU dataset acceptance")
        for path in (data_root, catalog_root, model_root, state_root, iqa_cache, staged):
            if not path.is_dir():
                raise ValueError(f"Reuse acceptance asset is missing: {path}")

    settings = Settings(data_root=data_root, catalog_root=catalog_root, model_root=model_root,
                        state_root=state_root, iqa_cache=iqa_cache,
                        asset_root=asset_root, asset_staging_root=staging_root)
    requested_families = {"fusion", "iqa"} if include_iqa else {"fusion"}
    metric_ids = [identifier for identifier, spec in METRICS.items()
                  if spec.family in requested_families]
    iqa_cache_files = []
    if include_iqa:
        if reuse_existing:
            iqa_cache_files = prior_report.get("iqa_cache_files", [])
            missing_cache = [item["path"] for item in iqa_cache_files
                             if not (iqa_cache / "hub" / item["path"]).is_file()]
            if missing_cache:
                raise FileNotFoundError("Reused IQA cache is incomplete: " + ", ".join(missing_cache))
        else:
            source_cache = iqa_cache_source or (Path.home() / ".cache" / "torch")
            iqa_metric_ids = [identifier for identifier in metric_ids
                              if METRICS[identifier].family == "iqa"]
            iqa_cache_files = _stage_iqa_cache(source_cache, iqa_cache, iqa_metric_ids)
    store = RunStore(state_root / "runs.sqlite3")
    if reuse_existing:
        config = json.loads((staged / "dataset-import.json").read_text(encoding="utf-8"))
        validation_report = prior_report["dataset_validation"]
        release = prior_report["dataset_release"]
    else:
        config = json.loads((staged / "dataset-import.json").read_text(encoding="utf-8"))
        validated = validate_dataset_import(settings, config)
        if not validated["report"]["publishable"]:
            raise RuntimeError("Dataset validation did not pass: " + json.dumps(
                validated["report"], ensure_ascii=False)[:4000])
        validation_report = validated["report"]
        release = publish_dataset_release(settings, store, config, uuid4().hex)

    package_dir = model_root / "pixel-average"
    if not reuse_existing:
        shutil.copytree(pixel_average_package, package_dir)
    elif not (package_dir / "adapter.py").is_file():
        raise FileNotFoundError(f"Reused model package is missing: {package_dir}")
    package = register_package(settings, {
        "name": "Pixel average (isolated dataset acceptance)",
        "package": "pixel-average", "entry": "adapter.py", "weight": None,
        "training": {"status": "untrained", "datasets": []},
    })
    model_id = _digest(package)
    if not store.get(models, model_id):
        store.put(models, model_id, package=package)
        ensure_algorithm_release(store, model_id, package)

    manifest = load_manifest(settings, "nii-cu-mapd")
    available_samples = manifest["scopes"]["val"]["samples"]
    end = len(available_samples) if sample_count is None else sample_offset + sample_count
    samples = available_samples[sample_offset:end]
    if sample_count is not None and len(samples) != sample_count:
        raise RuntimeError(
            f"Expected {sample_count} validation samples at offset {sample_offset}; found {len(samples)}"
        )
    if not samples:
        raise RuntimeError(f"No validation samples at offset {sample_offset}")
    request = {"dataset_id": "nii-cu-mapd", "model_id": model_id, "scope": "val",
               "sample_ids": [sample["sample_id"] for sample in samples], "metrics": metric_ids,
               "device": device, "seed": 12345, "purpose": "acceptance"}
    snapshot, unavailable = preview_run(settings, store, request)
    if snapshot is None or unavailable:
        raise RuntimeError(f"Evaluation preflight failed: {unavailable}")

    started = time.monotonic()
    # Keep the ID short for Windows MAX_PATH while avoiding collisions between reused runs.
    evaluation_run_id = f"n{uuid4().hex[:8]}"
    status, result = evaluate(settings, {"id": evaluation_run_id, "snapshot": snapshot})
    elapsed_seconds = time.monotonic() - started
    planned_metric_rows = len(samples) * len(metric_ids)
    status_counts = result.get("metric_status_counts", {})
    valid_statuses = {"ok", "positive_infinity", "negative_infinity", "undefined"}
    if (status not in {"SUCCEEDED", "PARTIAL"} or sum(status_counts.values()) != planned_metric_rows
            or status_counts.get("failed", 0) or set(status_counts) - valid_statuses
            or (status == "PARTIAL" and not status_counts.get("undefined"))):
        output_directory = state_root / result.get("output_directory", "")
        failures = []
        sample_csv = output_directory / "samples.csv"
        if sample_csv.is_file():
            with sample_csv.open(encoding="utf-8", newline="") as stream:
                failures = [{key: row[key] for key in ("sample_id", "metric", "status", "reason")}
                            for row in csv.DictReader(stream) if row.get("status") != "ok"][:20]
        raise RuntimeError("Fusion metric acceptance failed: " + json.dumps(
            {"status": status, "metric_status_counts": status_counts,
             "sample_failures": failures}, ensure_ascii=False))

    result_dir = state_root / result["output_directory"]
    fused_images = sorted(str(path.relative_to(result_dir).as_posix())
                          for path in result_dir.rglob("*.png") if "fused" in path.parts)
    report = {
        "status": "SUCCEEDED" if status == "SUCCEEDED" else "ACCEPTED_WITH_UNDEFINED_METRIC_VALUES",
        "worker_run_status": status, "dataset_release": release,
        "dataset_validation": validation_report,
        "model_id": model_id, "model_training": package["training"],
        "evaluation_run_id": evaluation_run_id,
        "scope": "official val", "sample_ids": [sample["sample_id"] for sample in samples],
        "sample_start_index": sample_offset, "sample_count": len(samples),
        "full_scope": sample_offset == 0 and len(samples) == len(available_samples),
        "device": device, "metric_families": sorted(requested_families), "metrics": metric_ids,
        "iqa_cache_files": iqa_cache_files,
        "expected_metric_rows": planned_metric_rows, "metric_status_counts": status_counts,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "output_directory": result["output_directory"], "fused_images": fused_images,
        "limitations": ([] if include_iqa else ["The 6 PyIQA metrics were not part of this acceptance."])
                       + ["Detection annotations are retained in the source mapping but are not enabled without a compatible evaluator."],
    }
    report_path = work_root / "acceptance-report.json"
    if reuse_existing and not (work_root / "smoke-acceptance-report.json").exists():
        shutil.copy2(report_path, work_root / "smoke-acceptance-report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared-root", type=Path, required=True)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--pixel-average-package", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--sample-count", type=int, default=2)
    selection.add_argument("--all-samples", action="store_true",
                           help="Evaluate every sample in the official validation scope")
    parser.add_argument("--start-index", type=int, default=0,
                        help="Zero-based start index within the official validation scope")
    parser.add_argument("--device", default="cpu", help="Evaluation device, e.g. cpu or cuda:0")
    parser.add_argument("--include-iqa", action="store_true",
                        help="Also compute all registered no-reference IQA metrics")
    parser.add_argument("--reuse-existing", action="store_true",
                        help="Reuse a completed isolated import and model registration for another scope run")
    parser.add_argument("--iqa-cache-source", type=Path,
                        help="Read-only PyTorch cache source; defaults to ~/.cache/torch")
    args = parser.parse_args()
    sample_count = None if args.all_samples else args.sample_count
    report = accept(args.prepared_root, args.work_root, args.pixel_average_package, sample_count,
                    device=args.device, include_iqa=args.include_iqa,
                    iqa_cache_source=args.iqa_cache_source, reuse_existing=args.reuse_existing,
                    sample_offset=args.start_index)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
