"""Replay complete dataset scopes in resumable, bounded API/worker batches."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


SUMMARY_GROUP_FIELDS = ("condition", "scope", "metric", "family", "device")
SUMMARY_COUNT_FIELDS = (
    "planned_count", "success_count", "failed_count", "undefined_count",
    "infinite_count", "finite_count",
)


def batch_ranges(total: int, batch_size: int) -> list[tuple[int, int]]:
    if type(total) is not int or total < 1:
        raise ValueError("total must be a positive integer")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    return [(start, min(batch_size, total - start))
            for start in range(0, total, batch_size)]


def aggregate_summary(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, ...], dict] = {}
    for row in rows:
        key = tuple(row.get(name, "") or "" for name in SUMMARY_GROUP_FIELDS)
        group = groups.setdefault(key, {
            **dict(zip(SUMMARY_GROUP_FIELDS, key)),
            **{name: 0 for name in SUMMARY_COUNT_FIELDS},
            "_weighted_score": 0.0,
        })
        for name in SUMMARY_COUNT_FIELDS:
            group[name] += int(row.get(name, 0) or 0)
        finite = int(row.get("finite_count", 0) or 0)
        mean = row.get("mean")
        if finite and mean not in (None, ""):
            group["_weighted_score"] += float(mean) * finite

    result = []
    for key in sorted(groups):
        group = groups[key]
        finite = group["finite_count"]
        weighted_score = group.pop("_weighted_score")
        group["mean"] = math.fsum([weighted_score]) / finite if finite else ""
        result.append(group)
    return result


def validate_metric_coverage(rows: list[dict], *, sample_ids: list[str], metrics: list[str],
                             status_counts: dict[str, int]) -> None:
    expected = {(sample_id, metric) for sample_id in sample_ids for metric in metrics}
    actual = {(row.get("sample_id"), row.get("metric")) for row in rows}
    if len(rows) != len(expected) or actual != expected:
        raise RuntimeError(
            f"CSV metric coverage mismatch: expected {len(expected)} unique sample/metric pairs, "
            f"found {len(rows)} rows and {len(actual)} unique pairs"
        )
    observed_status_counts = Counter(row.get("status", "") for row in rows)
    expected_status_counts = {key: int(value) for key, value in status_counts.items()}
    if dict(observed_status_counts) != expected_status_counts:
        raise RuntimeError(
            f"CSV metric status counts differ from the batch report: "
            f"{dict(observed_status_counts)} != {expected_status_counts}"
        )


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str] | None = None) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    columns = fieldnames or list(rows[0])
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def _write_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _clean_environment(settings) -> dict[str, str]:
    environment = os.environ.copy()
    for name in (
        "IVIF_DEPLOYED_SAMPLES", "IVIF_HISTORY_SOURCES", "IVIF_AUX_ROOT",
        "IVIF_DOWNSTREAM_DEFAULTS", "IVIF_ASSET_ROOT", "IVIF_ASSET_STAGING_ROOT",
        "IVIF_AUTH_HASH_FILE", "IVIF_DEEPSEEK_KEY_FILE", "DEEPSEEK_API_KEY",
    ):
        environment.pop(name, None)
    environment.update({
        "IVIF_DATA_ROOT": str(settings.data_root),
        "IVIF_CATALOG_ROOT": str(settings.catalog_root),
        "IVIF_MODEL_ROOT": str(settings.model_root),
        "IVIF_STATE_ROOT": str(settings.state_root),
        "IVIF_IQA_CACHE": str(settings.iqa_cache),
        "IVIF_RUNNER_MODE": "trusted-local",
        "IVIF_SQLITE_JOURNAL_MODE": "WAL",
    })
    return environment


def _load_batch_report(path: Path, *, dataset_id: str, expected_ids: list[str],
                       expected_metrics: list[str]) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("status") != "SUCCEEDED":
        raise RuntimeError(f"Batch did not succeed: {path}")
    if report.get("dataset_id") != dataset_id or report.get("sample_ids") != expected_ids:
        raise RuntimeError(f"Batch report does not match requested scope: {path}")
    if report.get("metrics") != expected_metrics:
        raise RuntimeError(f"Batch report does not match requested metrics: {path}")
    expected_rows = len(expected_ids) * len(expected_metrics)
    counts = report.get("metric_status_counts", {})
    if sum(counts.values()) != expected_rows or set(counts) - {
        "ok", "positive_infinity", "negative_infinity"
    }:
        raise RuntimeError(f"Batch metric rows are incomplete or failed: {path}: {counts}")
    for field in ("samples_csv", "summary_csv"):
        csv_path = Path(report[field])
        if not csv_path.is_file():
            raise FileNotFoundError(csv_path)
    sample_rows = _read_csv(Path(report["samples_csv"]))
    validate_metric_coverage(
        sample_rows, sample_ids=expected_ids, metrics=expected_metrics,
        status_counts=counts,
    )
    if len(report.get("fused_images", [])) != len(expected_ids):
        raise RuntimeError(f"Batch is missing fused images: {path}")
    return report


def _aggregate_dataset(dataset_id: str, batches: list[dict], output_root: Path,
                       sample_count: int, metric_count: int) -> dict:
    sample_rows = []
    summary_rows = []
    fused_images = []
    status_counts: dict[str, int] = {}
    for batch in batches:
        for row in _read_csv(Path(batch["samples_csv"])):
            sample_rows.append({"dataset_id": dataset_id, **row})
        summary_rows.extend(_read_csv(Path(batch["summary_csv"])))
        fused_images.extend(batch["fused_images"])
        for status, count in batch["metric_status_counts"].items():
            status_counts[status] = status_counts.get(status, 0) + int(count)

    expected_rows = sample_count * metric_count
    if len(sample_rows) != expected_rows or len(fused_images) != sample_count:
        raise RuntimeError(
            f"Dataset aggregate is incomplete for {dataset_id}: "
            f"samples={len(sample_rows)}/{expected_rows}, fused={len(fused_images)}/{sample_count}"
        )

    output_root.mkdir(parents=True, exist_ok=True)
    samples_path = output_root / f"{dataset_id}-full-scope-samples.csv"
    summary_path = output_root / f"{dataset_id}-full-scope-summary.csv"
    if sample_rows:
        sample_fields = ["dataset_id", *[key for key in sample_rows[0] if key != "dataset_id"]]
        _write_csv(samples_path, sample_rows, sample_fields)
    merged_summary = [{"dataset_id": dataset_id, **row}
                      for row in aggregate_summary(summary_rows)]
    if merged_summary:
        fields = ["dataset_id", *[name for name in merged_summary[0] if name != "dataset_id"]]
        _write_csv(summary_path, merged_summary, fields)
    return {
        "dataset_id": dataset_id, "status": "SUCCEEDED", "sample_count": sample_count,
        "metric_row_count": expected_rows, "metric_status_counts": status_counts,
        "fused_image_count": len(fused_images), "batch_count": len(batches),
        "samples_csv": str(samples_path), "summary_csv": str(summary_path),
        "batch_run_ids": [batch["run_id"] for batch in batches],
    }


def run_batches(*, settings, datasets: list[str], scopes: dict[str, str], metrics: list[str],
                model_id: str, device: str, seed: int, batch_size: int,
                report_path: Path, backend_root: Path, resume: bool = False) -> dict:
    from evaluation.run_inputs import load_manifest

    backend_root = backend_root.resolve(strict=True)
    report_path = report_path.resolve()
    progress_path = report_path.with_name("batch-progress.json")
    config = {
        "datasets": datasets, "scopes": scopes, "metrics": metrics,
        "model_id": model_id, "device": device, "seed": seed,
        "batch_size": batch_size,
    }
    if resume:
        if not progress_path.is_file():
            raise FileNotFoundError("--resume requires the batch-progress.json file")
        progress = json.loads(progress_path.read_text(encoding="utf-8"))
        if progress.get("config") != config:
            raise ValueError("Resume configuration does not match the saved batch run")
        records = progress.get("batches", [])
    else:
        if progress_path.exists():
            raise FileExistsError(f"{progress_path} already exists; pass --resume")
        records = []
        progress = {"status": "IN_PROGRESS", "config": config, "batches": records}

    environment = _clean_environment(settings)
    python = sys.executable
    replay_module = "scripts.replay_registered_model"
    completed = {(row.get("dataset_id"), row.get("start_index"), row.get("sample_count"))
                 for row in records if row.get("status") == "SUCCEEDED"}
    reports_by_dataset: dict[str, list[dict]] = {dataset: [] for dataset in datasets}
    dataset_summaries = {}

    for dataset_id in datasets:
        manifest = load_manifest(settings, dataset_id)
        scope = scopes[dataset_id]
        if scope not in manifest["scopes"]:
            raise ValueError(f"Unknown scope {scope!r} for dataset {dataset_id}")
        samples = manifest["scopes"][scope]["samples"]
        sample_ids = [sample["sample_id"] for sample in samples]
        if len(sample_ids) != len(set(sample_ids)):
            raise ValueError(f"sample_id values are not unique in {dataset_id}/{scope}; use sample_key selection")
        for start, count in batch_ranges(len(samples), batch_size):
            batch_key = (dataset_id, start, count)
            report_file = report_path.parent / "batches" / f"{dataset_id}-{start:05d}.json"
            existing = next((row for row in records if
                             (row.get("dataset_id"), row.get("start_index"), row.get("sample_count")) == batch_key
                             and row.get("status") == "SUCCEEDED"), None)
            if batch_key in completed and existing and report_file.is_file():
                batch_report = _load_batch_report(
                    report_file, dataset_id=dataset_id,
                    expected_ids=sample_ids[start:start + count], expected_metrics=metrics,
                )
                reports_by_dataset[dataset_id].append(batch_report)
                continue

            expected_ids = sample_ids[start:start + count]
            log_path = report_path.parent / "logs" / f"{dataset_id}-{start:05d}.log"
            report_file.parent.mkdir(parents=True, exist_ok=True)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            command = [python, "-B", "-m", replay_module,
                       "--model-id", model_id, "--dataset", dataset_id,
                       "--scope", scope, "--device", device, "--seed", str(seed),
                       "--report", str(report_file)]
            for sample_id in expected_ids:
                command.extend(("--sample", sample_id))
            for metric in metrics:
                command.extend(("--metric", metric))

            started = time.monotonic()
            try:
                with log_path.open("w", encoding="utf-8") as log:
                    result = subprocess.run(command, cwd=backend_root, env=environment,
                                            stdout=log, stderr=subprocess.STDOUT, check=False)
                if result.returncode:
                    raise RuntimeError(
                        f"Replay failed for {dataset_id} samples {start}:{start + count}; "
                        f"see {log_path} (exit {result.returncode})"
                    )
                batch_report = _load_batch_report(
                    report_file, dataset_id=dataset_id,
                    expected_ids=expected_ids, expected_metrics=metrics,
                )
                record = {
                    "dataset_id": dataset_id, "scope": scope, "start_index": start,
                    "sample_count": count, "sample_ids": expected_ids,
                    "status": "SUCCEEDED", "run_id": batch_report["run_id"],
                    "metric_status_counts": batch_report["metric_status_counts"],
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "report_path": str(report_file), "log_path": str(log_path),
                }
            except Exception as error:
                record = {
                    "dataset_id": dataset_id, "scope": scope, "start_index": start,
                    "sample_count": count, "sample_ids": expected_ids,
                    "status": "FAILED", "error": str(error)[:3000],
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "report_path": str(report_file), "log_path": str(log_path),
                }
                records.append(record)
                progress.update(status="FAILED", batches=records)
                _write_json(progress_path, progress)
                raise

            records.append(record)
            progress.update(status="IN_PROGRESS", batches=records)
            _write_json(progress_path, progress)
            reports_by_dataset[dataset_id].append(batch_report)

        dataset_summaries[dataset_id] = _aggregate_dataset(
            dataset_id, reports_by_dataset[dataset_id], report_path.parent,
            len(samples), len(metrics),
        )

    progress.update(status="SUCCEEDED", batches=records)
    _write_json(progress_path, progress)
    result = {
        "status": "SUCCEEDED", "device": device, "seed": seed, "model_id": model_id,
        "metrics": metrics, "batch_size": batch_size,
        "datasets": dataset_summaries,
    }
    _write_json(report_path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", action="append", required=True)
    parser.add_argument("--scope", action="append", required=True,
                        help="Repeat as dataset_id=scope, for each --dataset")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--metric", action="append", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--backend-root", type=Path,
                        default=Path(__file__).resolve().parents[1])
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    scopes = {}
    for item in args.scope:
        if "=" not in item:
            parser.error("--scope must use dataset_id=scope")
        dataset_id, scope = item.split("=", 1)
        if dataset_id in scopes or not dataset_id or not scope:
            parser.error("--scope contains a duplicate or empty dataset mapping")
        scopes[dataset_id] = scope
    if set(scopes) != set(args.dataset):
        parser.error("provide exactly one --scope dataset_id=scope for every --dataset")
    if len(args.dataset) != len(set(args.dataset)):
        parser.error("--dataset values must be unique")
    if len(args.metric) != len(set(args.metric)):
        parser.error("--metric values must be unique")

    from evaluation.run_inputs import Settings

    settings = Settings.from_env()
    result = run_batches(
        settings=settings, datasets=args.dataset, scopes=scopes, metrics=args.metric,
        model_id=args.model_id, device=args.device, seed=args.seed,
        batch_size=args.batch_size, report_path=args.report,
        backend_root=args.backend_root, resume=args.resume,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
