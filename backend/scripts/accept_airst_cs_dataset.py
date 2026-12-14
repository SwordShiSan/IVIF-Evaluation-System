"""Import and smoke-test the AIRST-CS test-only package in an isolated state root."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import stat
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _extract_test_only_package(archive_path: Path, staging_root: Path,
                               expected_sha256: str | None = None) -> tuple[Path, dict]:
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("Input must be the generated AIRST-CS test-only ZIP")
    package_sha = _sha256(archive_path)
    if expected_sha256 and package_sha != expected_sha256.lower():
        raise ValueError("Test-only package SHA-256 does not match the frozen value")
    destination = staging_root / "airst-cs-prepared"
    if destination.exists():
        raise FileExistsError(f"Prepared data already exists: {destination}")
    staging_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise ValueError(f"Package CRC check failed: {bad_member}")
        names = set()
        for info in archive.infolist():
            path = PurePosixPath(info.filename)
            if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
                raise ValueError(f"Unsafe package member: {info.filename}")
            if not path.parts or path.parts[0] != "airst-cs-prepared":
                raise ValueError(f"Unexpected package root: {info.filename}")
            if any(part in {"train", "val"} for part in path.parts):
                raise ValueError(f"Only test split members are accepted: {info.filename}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"Package links are not allowed: {info.filename}")
            if info.filename in names:
                raise ValueError(f"Duplicate package member: {info.filename}")
            names.add(info.filename)
        try:
            archive.extractall(staging_root)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise
    report = json.loads((destination / "preparation-report.json").read_text(encoding="utf-8"))
    config = json.loads((destination / "dataset-import.json").read_text(encoding="utf-8"))
    if (config.get("dataset_id") != "airst-cs" or config.get("default_scope") != "test"
            or config.get("source_dir") != "airst-cs-prepared"):
        raise ValueError("Package does not declare the expected AIRST-CS test dataset")
    return destination, {"package_sha256": package_sha, "package_bytes": archive_path.stat().st_size,
                        "package_members": len(names), "preparation_report": report}


def accept(test_only_archive: Path, work_root: Path, pixel_average_package: Path,
           iqa_cache: Path, device: str = "cuda:3", smoke_count: int = 2,
           expected_package_sha256: str | None = None) -> dict:
    test_only_archive = test_only_archive.resolve(strict=True)
    pixel_average_package = pixel_average_package.resolve(strict=True)
    iqa_cache = iqa_cache.resolve(strict=True)
    if not (pixel_average_package / "adapter.py").is_file():
        raise ValueError("pixel_average_package must contain adapter.py")
    if smoke_count < 1:
        raise ValueError("smoke_count must be positive")
    work_root = work_root.resolve()
    if work_root.exists():
        raise FileExistsError(f"Isolated AIRST-CS root already exists: {work_root}")

    work_root.mkdir(parents=True)
    data_root = work_root / "data"
    catalog_root = work_root / "catalog"
    model_root = work_root / "models"
    state_root = work_root / "state"
    asset_root = work_root / "assets"
    staging_root = asset_root / "staging"
    report_root = work_root / "reports"
    for path in (data_root, catalog_root, model_root, state_root, staging_root, report_root):
        path.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        data_root=data_root, catalog_root=catalog_root, model_root=model_root,
        state_root=state_root, iqa_cache=iqa_cache,
        asset_root=asset_root, asset_staging_root=staging_root,
    )
    package_info = None
    stage = None
    try:
        stage, package_info = _extract_test_only_package(
            test_only_archive, staging_root, expected_package_sha256)
        shutil.copy2(stage / "preparation-report.json", report_root / "preparation-report.json")
        shutil.copy2(stage / "source-map.csv", report_root / "source-map.csv")
        config = json.loads((stage / "dataset-import.json").read_text(encoding="utf-8"))
        validated = validate_dataset_import(settings, config)
        validation = validated["report"]
        scope = validation.get("scopes", {}).get("test", {})
        expected = {
            "input_pairs": 370, "valid_pairs": 368, "excluded_count": 2,
        }
        observed = {key: scope.get(key) for key in expected}
        if (not validation.get("publishable") or validation.get("issue_count") != 0
                or validation.get("sample_counts", {}).get("test") != 368
                or observed != expected):
            raise RuntimeError("AIRST-CS import validation failed: " + json.dumps(
                {"validation": validation, "observed_counts": observed}, ensure_ascii=False)[:5000])

        store = RunStore(state_root / "runs.sqlite3")
        release = publish_dataset_release(settings, store, config, _digest(config)[:24])
        manifest = load_manifest(settings, "airst-cs")
        samples = manifest["scopes"]["test"]["samples"]
        if len(samples) != 368 or {item["sample_id"] for item in samples} & {"001735", "001752"}:
            raise RuntimeError("Published manifest does not contain the expected 368 AIRST-CS samples")

        model_directory = model_root / "pixel-average"
        shutil.copytree(pixel_average_package, model_directory)
        package = register_package(settings, {
            "name": "Pixel average (isolated AIRST-CS acceptance)",
            "package": "pixel-average", "entry": "adapter.py", "weight": None,
            "training": {"status": "untrained", "datasets": []},
        })
        model_id = _digest(package)
        if not store.get(models, model_id):
            store.put(models, model_id, package=package)
            ensure_algorithm_release(store, model_id, package)

        metric_ids = [identifier for identifier, spec in METRICS.items()
                      if spec.family in {"fusion", "iqa"}]
        cache_files = []
        for metric_id in metric_ids:
            if METRICS[metric_id].family != "iqa":
                continue
            for path in iqa_resource_paths(metric_id, iqa_cache):
                if not path.is_file():
                    raise FileNotFoundError(f"Missing {metric_id} resource: {path}")
                cache_files.append({"metric": metric_id,
                                    "path": path.relative_to(iqa_cache / "hub").as_posix(),
                                    "bytes": path.stat().st_size,
                                    "sha256": _sha256(path)})

        selected = samples[:smoke_count]
        if len(selected) != smoke_count:
            raise ValueError(f"Requested {smoke_count} samples but only {len(selected)} are available")
        request = {
            "dataset_id": "airst-cs", "model_id": model_id, "scope": "test",
            "sample_ids": [sample["sample_id"] for sample in selected],
            "metrics": metric_ids, "device": device, "seed": 12345,
            "purpose": "acceptance",
        }
        snapshot, unavailable = preview_run(settings, store, request)
        if snapshot is None or unavailable:
            raise RuntimeError("AIRST-CS GPU preflight failed: " + json.dumps(
                unavailable, ensure_ascii=False))
        started = time.monotonic()
        run_id = f"a{_digest(request)[:8]}"
        status, result = evaluate(settings, {"id": run_id, "snapshot": snapshot})
        elapsed = time.monotonic() - started
        expected_rows = smoke_count * len(metric_ids)
        counts = result.get("metric_status_counts", {})
        valid_statuses = {"ok", "positive_infinity", "negative_infinity", "undefined"}
        if (status not in {"SUCCEEDED", "PARTIAL"} or sum(counts.values()) != expected_rows
                or counts.get("failed", 0) or set(counts) - valid_statuses):
            raise RuntimeError("AIRST-CS smoke metrics did not complete: " + json.dumps(
                {"status": status, "counts": counts}, ensure_ascii=False))
        output_directory = state_root / result["output_directory"]
        sample_csv = output_directory / "samples.csv"
        with sample_csv.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len([row for row in rows if row.get("metric") in metric_ids]) != expected_rows:
            raise RuntimeError("AIRST-CS smoke CSV metric row count mismatch")
        fused = sorted(str(path.relative_to(output_directory).as_posix())
                       for path in output_directory.rglob("*.png") if "fused" in path.parts)
        if len(fused) != smoke_count:
            raise RuntimeError(f"Expected {smoke_count} fused PNGs, found {len(fused)}")

        report = {
            "status": "ACCEPTED_WITH_UNDEFINED_METRIC_VALUES" if status == "PARTIAL" else status,
            "dataset_id": "airst-cs", "dataset_release": release,
            "dataset_validation": validation,
            "dataset_scope": "official test; 370 source pairs; 2 exact duplicates excluded; 368 manifest samples",
            "excluded_sample_ids": ["001735", "001752"],
            "model_id": model_id, "model_training": package["training"],
            "device": device, "seed": 12345,
            "smoke_run_id": run_id, "smoke_sample_ids": [item["sample_id"] for item in selected],
            "metrics": metric_ids, "expected_metric_rows": expected_rows,
            "metric_status_counts": counts, "elapsed_seconds": round(elapsed, 3),
            "output_directory": result["output_directory"], "fused_images": fused,
            "iqa_cache_files": cache_files,
            "test_only_package": package_info,
            "limitations": [
                "Detection labels are retained, but only fusion and IQA are enabled until a compatible AIRST-CS detector is registered.",
                "The GPU smoke covers only the first requested samples; run the batch runner for full-scope acceptance.",
            ],
        }
        (work_root / "acceptance-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        if stage and stage.exists():
            shutil.rmtree(stage)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-only-archive", type=Path, required=True)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--pixel-average-package", type=Path, required=True)
    parser.add_argument("--iqa-cache", type=Path, required=True,
                        help="Existing PyTorch cache; no model weights are copied")
    parser.add_argument("--expected-package-sha256")
    parser.add_argument("--device", default="cuda:3")
    parser.add_argument("--smoke-count", type=int, default=2)
    args = parser.parse_args()
    report = accept(args.test_only_archive, args.work_root, args.pixel_average_package,
                    args.iqa_cache, args.device, args.smoke_count,
                    args.expected_package_sha256)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
