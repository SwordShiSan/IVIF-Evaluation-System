"""Run a large NII-CU evaluation in resumable, bounded batches."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

from evaluation.run_inputs import Settings, load_manifest
from scripts.accept_nii_cu_mapd import accept


def batch_ranges(total: int, batch_size: int, start_index: int = 0) -> list[tuple[int, int]]:
    if type(total) is not int or total < 1:
        raise ValueError("total must be a positive integer")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if type(start_index) is not int or not 0 <= start_index < total:
        raise ValueError("start_index must identify a sample in the scope")
    return [(start, min(batch_size, total - start))
            for start in range(start_index, total, batch_size)]


def _write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _batch_rows(work_root: Path, records: list[dict], filename: str) -> list[dict]:
    output = []
    for record in records:
        if record.get("status") != "SUCCEEDED":
            continue
        run_dir = work_root / "state" / record["output_directory"]
        path = run_dir / filename
        if not path.is_file():
            raise FileNotFoundError(f"Batch result file is missing: {path}")
        with path.open(encoding="utf-8", newline="") as stream:
            output.extend(csv.DictReader(stream))
    return output


def _write_combined_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def aggregate_summary(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, ...], dict] = {}
    for row in rows:
        key = tuple(row[name] for name in ("condition", "scope", "metric", "family", "device"))
        group = groups.setdefault(key, {
            "condition": key[0], "scope": key[1], "metric": key[2], "family": key[3],
            "device": key[4], "planned_count": 0, "success_count": 0, "failed_count": 0,
            "undefined_count": 0, "infinite_count": 0, "finite_count": 0,
            "_score_sum": 0.0,
        })
        for name in ("planned_count", "success_count", "failed_count", "undefined_count",
                     "infinite_count", "finite_count"):
            group[name] += int(row[name])
        finite = int(row["finite_count"])
        if finite and row["mean"]:
            group["_score_sum"] += float(row["mean"]) * finite
    result = []
    for group in sorted(groups.values(), key=lambda item: (item["condition"], item["metric"])):
        finite = group["finite_count"]
        group["mean"] = math.fsum([group.pop("_score_sum")]) / finite if finite else ""
        result.append(group)
    return result


def run_batches(work_root: Path, *, batch_size: int, device: str, include_iqa: bool,
                start_index: int = 0, max_batches: int | None = None,
                resume: bool = False, iqa_cache_source: Path | None = None) -> dict:
    work_root = work_root.resolve(strict=True)
    manifest_path = work_root / "catalog" / "nii-cu-mapd.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Published NII-CU manifest is missing: {manifest_path}")
    settings = Settings(data_root=work_root / "data", catalog_root=work_root / "catalog",
                        model_root=work_root / "models", state_root=work_root / "state",
                        iqa_cache=work_root / "iqa-cache", asset_root=work_root / "assets",
                        asset_staging_root=work_root / "assets" / "staging")
    manifest = load_manifest(settings, "nii-cu-mapd")
    samples = manifest["scopes"]["val"]["samples"]
    ranges = batch_ranges(len(samples), batch_size, start_index)
    if max_batches is not None and max_batches < 1:
        raise ValueError("max_batches must be positive")
    ranges = ranges[:max_batches]

    progress_path = work_root / "batch-progress.json"
    config = {"dataset_id": "nii-cu-mapd", "dataset_version": manifest["manifest_sha256"],
              "sample_total": len(samples), "batch_size": batch_size, "device": device,
              "include_iqa": include_iqa, "start_index": start_index}
    if resume:
        if not progress_path.is_file():
            raise FileNotFoundError("--resume requires batch-progress.json")
        progress = json.loads(progress_path.read_text(encoding="utf-8"))
        if progress.get("config") != config:
            raise ValueError("Resume configuration does not match the saved batch run")
        records = progress.get("batches", [])
    else:
        if progress_path.exists():
            raise FileExistsError(f"Batch progress already exists: {progress_path}; pass --resume")
        records = []
        progress = {"config": config, "batches": records}

    completed = {(item.get("start_index"), item.get("sample_count"))
                 for item in records if item.get("status") == "SUCCEEDED"}
    prepared_placeholder = work_root / "unused-prepared-root"
    package_placeholder = work_root / "unused-model-root"
    for start, count in ranges:
        if (start, count) in completed:
            continue
        try:
            report = accept(
                prepared_placeholder, work_root, package_placeholder, sample_count=count,
                device=device, include_iqa=include_iqa, iqa_cache_source=iqa_cache_source,
                reuse_existing=True, sample_offset=start,
            )
            if report["sample_count"] != count or report["sample_start_index"] != start:
                raise RuntimeError("Acceptance returned a mismatched sample range")
            record = report | {"start_index": start}
        except Exception as error:
            record = {"status": "FAILED", "start_index": start, "sample_count": count,
                      "sample_ids": [sample["sample_id"] for sample in samples[start:start + count]],
                      "error": str(error)[:3000]}
            records.append(record)
            progress["batches"] = records
            _write_json(progress_path, progress)
            raise RuntimeError(
                f"Batch starting at sample {start} failed; progress is saved at {progress_path}: {error}"
            ) from error
        records.append(record)
        progress["batches"] = records
        _write_json(progress_path, progress)

    all_ranges = batch_ranges(len(samples), batch_size, start_index)
    successful = {(item.get("start_index"), item.get("sample_count"))
                  for item in records if item.get("status") == "SUCCEEDED"}
    complete_requested = all(item in successful for item in all_ranges)
    covers_full_scope = (start_index == 0 and complete_requested
                         and sum(count for _, count in all_ranges) == len(samples))
    report = {
        "status": "SUCCEEDED" if complete_requested else "IN_PROGRESS",
        "dataset_id": "nii-cu-mapd", "dataset_version": manifest["manifest_sha256"],
        "device": device, "sample_total": len(samples), "batch_size": batch_size,
        "completed_samples": sum(item.get("sample_count", 0) for item in records
                                  if item.get("status") == "SUCCEEDED"),
        "full_scope": covers_full_scope, "batches": records,
    }
    if complete_requested:
        sample_rows = _batch_rows(work_root, records, "samples.csv")
        summary_rows = aggregate_summary(_batch_rows(work_root, records, "summary.csv"))
        _write_combined_csv(work_root / "full-scope-samples.csv", sample_rows)
        _write_combined_csv(work_root / "full-scope-summary.csv", summary_rows)
        report["metric_status_counts"] = {
            metric: sum(int(item.get("metric_status_counts", {}).get(metric, 0))
                        for item in records if item.get("status") == "SUCCEEDED")
            for metric in sorted({metric for item in records if item.get("status") == "SUCCEEDED"
                                  for metric in item.get("metric_status_counts", {})})
        }
        report["sample_rows"] = len(sample_rows)
    report_path = work_root / "full-scope-acceptance-report.json"
    _write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--max-batches", type=int)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--include-iqa", action="store_true")
    parser.add_argument("--iqa-cache-source", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    report = run_batches(
        args.work_root, batch_size=args.batch_size, device=args.device,
        include_iqa=args.include_iqa, start_index=args.start_index,
        max_batches=args.max_batches, resume=args.resume,
        iqa_cache_source=args.iqa_cache_source,
    )
    print(json.dumps(report | {"report": str(args.work_root / "full-scope-acceptance-report.json")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
