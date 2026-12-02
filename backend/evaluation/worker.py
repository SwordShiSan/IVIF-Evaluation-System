"""Consume queued runs and publish fusion artifacts and CSV results."""

import argparse
import csv
import logging
import math
import shutil
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .api import library_versions
from .datasets import _write_json
from .metrics import MetricValue, metric_device, prepare_metric
from .model_runner import RunnerError, infer_model
from .run_inputs import (
    RunInputError, Settings, checked_path, directory_digest, file_digest, stage_sample, verify_package,
)
from .run_store import RunStore


SAMPLE_COLUMNS = (
    "sample_key", "sample_id", "condition", "scope", "metric", "family",
    "device", "score", "status", "reason", "fused_image",
)
SUMMARY_COLUMNS = (
    "condition", "scope", "metric", "family", "device", "planned_count",
    "success_count", "failed_count", "undefined_count", "infinite_count", "finite_count", "mean",
)
SUCCESS = {"ok", "positive_infinity", "negative_infinity"}
logger = logging.getLogger(__name__)


def _model_outputs(settings, snapshot, attempt, staging):
    directory, weight = verify_package(settings, snapshot["model"])
    package_copy = staging / "package"
    shutil.copytree(directory, package_copy, symlinks=True)
    if directory_digest(package_copy) != snapshot["model"]["code_sha256"]:
        raise RunInputError("Model package changed during staging")
    data = staging / "input"
    data.mkdir()

    outcomes = {}
    verified = []
    for sample in snapshot["samples"]:
        if not any(metric["family"] in sample["eligible_metrics"] for metric in snapshot["metrics"]):
            outcomes[sample["sample_key"]] = {"error": "Sample ineligible in the dataset manifest"}
            continue
        try:
            stage_sample(settings.data_root, sample, data)
        except (OSError, RunInputError) as error:
            outcomes[sample["sample_key"]] = {"error": str(error)}
            continue
        verified.append(sample)

    if not verified:
        return outcomes, data
    model = snapshot["model"]
    for step in snapshot["plan"]:
        try:
            prediction = infer_model(package_copy, model["entry"], snapshot["image"], data, weight, attempt, {
                "device": snapshot["device"], "seed": snapshot["seed"], "samples": verified,
                "artifacts": step["artifacts"], "weight_sha256": model["weight_sha256"],
            })
        except RunnerError as error:
            outcomes.update({sample["sample_key"]: {"error": str(error)} for sample in verified})
            break
        outcomes.update({item["sample_key"]: item for item in prediction["samples"]})
    return outcomes, data


def _metric_rows(settings, snapshot, metric, outcomes, data, attempt, runtime_changed):
    metric_id = metric["id"]
    actual_device = metric_device(metric_id, snapshot["device"])
    evaluator = None
    error = ""
    try:
        if runtime_changed:
            raise RunInputError("Metric library versions differ from the frozen preview")
        for relative, sha256 in snapshot["iqa_assets"].get(metric_id, {}).items():
            if file_digest(checked_path(settings.iqa_cache, relative)) != sha256:
                raise RunInputError(f"IQA resource digest changed: {relative}")
        if any(result.get("artifacts", {}).get("fused_image") for result in outcomes.values()):
            evaluator = prepare_metric(metric_id, actual_device, cache_dir=settings.iqa_cache)
    except Exception as exc:
        error = str(exc)
    rows = []
    for sample in snapshot["samples"]:
        result = outcomes.get(sample["sample_key"], {})
        fused = result.get("artifacts", {}).get("fused_image")
        if metric["family"] not in sample["eligible_metrics"]:
            value = MetricValue(None, "failed", "Sample ineligible in the dataset manifest")
        elif not fused:
            value = MetricValue(None, "failed", result.get("error", "Fused image is missing"))
        elif evaluator is None:
            value = MetricValue(None, "failed", error)
        else:
            value = evaluator({"fused_image": attempt / fused, **{
                asset: data / sample[asset]["path"] for asset in ("infrared", "visible")
            }})
        rows.append({
            "sample_key": sample["sample_key"], "sample_id": sample["sample_id"],
            "condition": sample["condition"] or "", "scope": snapshot["scope"],
            "metric": metric_id, "family": metric["family"], "device": actual_device,
            "score": value.value, "status": value.status, "reason": value.reason,
            "fused_image": fused or "",
        })
    return rows


def _summaries(rows):
    groups = {"": rows}
    for row in rows:
        if row["condition"]:
            groups.setdefault(row["condition"], []).append(row)
    for condition, group in groups.items():
        counts = Counter(row["status"] for row in group)
        scores = [row["score"] for row in group if row["status"] == "ok"]
        yield {
            **{field: group[0][field] for field in ("scope", "metric", "family", "device")},
            "condition": condition, "planned_count": len(group),
            "success_count": sum(counts[status] for status in SUCCESS),
            "failed_count": counts["failed"], "undefined_count": counts["undefined"],
            "infinite_count": counts["positive_infinity"] + counts["negative_infinity"],
            "finite_count": len(scores), "mean": math.fsum(scores) / len(scores) if scores else None,
        }


def evaluate(settings, run):
    snapshot = run["snapshot"]
    root = settings.state_root / "runs"
    root.mkdir(parents=True, exist_ok=True)
    destination = root / run["id"]
    with TemporaryDirectory(prefix=f".{run['id']}-", dir=root) as temp:
        staging = Path(temp)
        attempt = staging / "publish"
        attempt.mkdir()
        _write_json(attempt / "config.json", snapshot)
        try:
            outcomes, data = _model_outputs(settings, snapshot, attempt, staging)
        except (OSError, RunnerError, RunInputError) as error:
            outcomes = {sample["sample_key"]: {"error": str(error)} for sample in snapshot["samples"]}
            data = staging / "input"
        artifact_index = {}
        for key, outcome in outcomes.items():
            artifact_index[key] = {
                "artifacts": {kind: {"path": path, "sha256": file_digest(attempt / path)}
                              for kind, path in outcome.get("artifacts", {}).items()},
                "error": outcome.get("error"),
            }
        _write_json(attempt / "artifacts.json", artifact_index)

        totals = Counter()
        metric_ids = [metric["id"] for metric in snapshot["metrics"]]
        runtime_changed = library_versions(metric_ids) != snapshot["metric_runtime"]
        with ((attempt / "samples.csv").open("w", newline="", encoding="utf-8") as detail_file,
              (attempt / "summary.csv").open("w", newline="", encoding="utf-8") as summary_file):
            details = csv.DictWriter(detail_file, fieldnames=SAMPLE_COLUMNS)
            details.writeheader()
            summaries = csv.DictWriter(summary_file, fieldnames=SUMMARY_COLUMNS)
            summaries.writeheader()
            for metric in snapshot["metrics"]:
                rows = _metric_rows(settings, snapshot, metric, outcomes, data, attempt, runtime_changed)
                details.writerows(rows)
                summaries.writerows(_summaries(rows))
                totals.update(row["status"] for row in rows)
        attempt.rename(destination)
    successful = sum(totals[status] for status in SUCCESS)
    status = "SUCCEEDED" if successful == totals.total() else "PARTIAL" if successful else "FAILED"
    return status, {
        "csv": ["samples.csv", "summary.csv"],
        "metric_status_counts": dict(totals), "planned_samples": len(snapshot["samples"]),
    }


def work_once(settings, store):
    run = store.claim()
    if run is None:
        return False
    try:
        status, result = evaluate(settings, run)
    except Exception as error:
        logger.exception("Evaluation run %s failed", run["id"])
        status, result = "FAILED", {"error": str(error)}
    store.finish(run["id"], status, result)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued run")
    args = parser.parse_args()
    settings = Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    if args.once:
        work_once(settings, store)
        return
    while True:
        if not work_once(settings, store):
            time.sleep(1)


if __name__ == "__main__":
    main()
