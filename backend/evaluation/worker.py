"""Consume queued runs and publish fusion artifacts and CSV results."""

import argparse
import csv
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import select

from .api import library_versions
from .auxiliary_assets import stage_auxiliary_input
from .datasets import _write_json
from .metrics import TASK_FAMILIES, MetricValue, metric_device, prepare_metric
from .model_runner import DOWNSTREAM_ARTIFACTS, MODEL_INPUTS, RunnerError, infer_model
from .run_inputs import (
    RunInputError, Settings, checked_path, directory_digest, file_digest, stage_asset, stage_sample, verify_package,
)
from .run_store import RunStore, runs
from .task_metrics import (
    detection_matches, detection_summary, read_reference_yolo_targets, segmentation_confusion, segmentation_summary,
)

_last_cleanup = float("-inf")


SAMPLE_COLUMNS = (
    "sample_key", "sample_id", "condition", "scope", "metric", "family",
    "device", "score", "status", "reason", "fused_image",
)
SUMMARY_COLUMNS = (
    "condition", "scope", "metric", "family", "device", "planned_count",
    "success_count", "failed_count", "undefined_count", "infinite_count", "finite_count", "mean",
)
PROVENANCE_COLUMNS = ("task_source", "weight_source", "task_model_id", "task_weight_sha256",
                      "task_config_sha256", "task_inference_device")
TASK_TOTAL_COLUMNS = ("evaluated_count", "target_count", "valid_pixels", "scored_class_count")
TASK_CLASS_COLUMNS = (
    "family", "class_id", "class_name", "target_count", "prediction_count",
    "ap50", "ap50_95", "tp", "fp", "fn", "iou", "intersection", "union", "in_mean",
)
SUCCESS = {"ok", "positive_infinity", "negative_infinity"}
logger = logging.getLogger(__name__)


def _model_outputs(settings, snapshot, attempt, staging):
    directory, weight = verify_package(settings, snapshot["model"])
    generated = directory.parent.name.casefold() == "ai-generated"
    package_copy = staging / "ai-generated" / directory.name if generated else staging / "package"
    if generated:
        package_copy.parent.mkdir()
    shutil.copytree(directory, package_copy, symlinks=True)
    if directory_digest(package_copy) != snapshot["model"]["code_sha256"]:
        raise RunInputError("Model package changed during staging")
    data = staging / "input"
    data.mkdir()

    outcomes = {}
    label_errors = {}
    verified = []
    context = snapshot.get("context")
    declared = context["inputs"] if context else snapshot["model"]["capabilities"]["inputs"]
    auxiliary = sorted(set(declared) - MODEL_INPUTS)
    for sample in snapshot["samples"]:
        if not any(metric["family"] in sample["eligible_metrics"] for metric in snapshot["metrics"]):
            outcomes[sample["sample_key"]] = {"error": "Sample ineligible in the dataset manifest"}
            continue
        try:
            stage_sample(settings.data_root, sample, data)
            for name in auxiliary:
                root = settings.auxiliary_for(name)
                if root is None:
                    raise RunInputError(f"Auxiliary root is required for {name}")
                stage_auxiliary_input(root, name, sample[name], data)
        except (OSError, ValueError) as error:
            outcomes[sample["sample_key"]] = {"error": str(error)}
            continue
        if snapshot.get("task_protocol"):
            try:
                stage_asset(settings.data_root, sample, "label", staging / "labels")
            except (OSError, ValueError) as error:
                label_errors[sample["sample_key"]] = str(error)
        verified.append(sample)

    if not verified:
        return outcomes, data, label_errors

    fusion_samples = verified
    preprocessor = snapshot.get("preprocessor")
    if preprocessor:
        pre_model = preprocessor["model"]
        try:
            pre_directory, pre_weight = verify_package(settings, pre_model)
            pre_copy = staging / "preprocessor-package"
            shutil.copytree(pre_directory, pre_copy, symlinks=True)
            if directory_digest(pre_copy) != pre_model["code_sha256"]:
                raise RunInputError("Preprocessor package changed during staging")
            groups = {}
            for sample in verified:
                condition = sample["condition"] if "input_by_condition" in preprocessor else preprocessor["condition"]
                modality = preprocessor.get("input_by_condition", {}).get(condition, preprocessor["input"])
                groups.setdefault((condition, modality), []).append(sample)
            transformed = []
            for (condition, modality), group in groups.items():
                artifact = "enhanced_" + modality
                response = infer_model(
                    pre_copy, pre_model["entry"], preprocessor["image"], data, pre_weight, attempt,
                    {"device": snapshot["device"], "seed": snapshot["seed"],
                     "samples": [{key: value for key, value in sample.items() if key != "label"}
                                 for sample in group],
                     "artifacts": [artifact], "inputs": [modality], "condition": condition,
                     "weight_sha256": pre_model["weight_sha256"]},
                )
                transformed.extend((result, modality, artifact) for result in response["samples"])
        except (OSError, RunnerError, RunInputError) as error:
            outcomes.update({sample["sample_key"]: {"error": f"预处理失败：{error}"} for sample in verified})
            return outcomes, data, label_errors

        fusion_samples = []
        for result, modality, artifact in transformed:
            key = result["sample_key"]
            original = next(sample for sample in verified if sample["sample_key"] == key)
            prior = {"sample_key": key, "artifacts": dict(result.get("artifacts", {}))}
            if result.get("metadata"):
                prior["metadata"] = {"preprocessor": result["metadata"]}
            if result.get("error"):
                prior["error"] = f"预处理失败：{result['error']}"
                outcomes[key] = prior
                continue
            enhanced_relative = prior["artifacts"].get(artifact)
            if not enhanced_relative:
                prior["error"] = "预处理器未生成声明的增强图像"
                outcomes[key] = prior
                continue
            enhanced = checked_path(attempt, enhanced_relative)
            filename = sha256(key.encode("utf-8")).hexdigest() + ".png"
            target = data / "preprocessed" / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(enhanced, target)
            replacement = dict(original)
            replacement[modality] = {
                **original[modality],
                "path": f"preprocessed/{filename}", "sha256": file_digest(target),
            }
            fusion_samples.append(replacement)
            outcomes[key] = prior

    model = snapshot["model"]
    for step in snapshot["plan"]:
        if step["provider"] != snapshot["model_id"]:
            continue
        if not fusion_samples:
            break
        try:
            prediction = infer_model(package_copy, model["entry"], snapshot["image"], data, weight, attempt, {
                "device": snapshot["device"], "seed": snapshot["seed"],
                "samples": [{key: value for key, value in sample.items() if key != "label"}
                            for sample in fusion_samples],
                "artifacts": step["artifacts"], "weight_sha256": model["weight_sha256"],
                "inputs": declared, **({"context": context} if context else {}),
            })
        except RunnerError as error:
            for sample in fusion_samples:
                key = sample["sample_key"]
                outcomes.setdefault(key, {"sample_key": key, "artifacts": {}})["error"] = str(error)
            break
        for item in prediction["samples"]:
            key = item["sample_key"]
            prior = outcomes.setdefault(key, {"sample_key": key, "artifacts": {}})
            prior.setdefault("artifacts", {}).update(item.get("artifacts", {}))
            if item.get("metadata"):
                prior.setdefault("metadata", {}).update(item["metadata"])
            if item.get("error"):
                prior["error"] = item["error"]
    return outcomes, data, label_errors


def _downstream_outputs(settings, snapshot, outcomes, attempt, staging):
    downstream = snapshot["downstream"]
    context = downstream["context"]
    artifact, = context["artifacts"]
    model = downstream["model"]
    package_copy = staging / "downstream-package"
    images = staging / "downstream-input"
    images.mkdir()
    samples = []
    for sample in snapshot["samples"]:
        outcome = outcomes.get(sample["sample_key"], {})
        relative = outcome.get("artifacts", {}).get("fused_image")
        if not relative:
            continue
        image = checked_path(attempt, relative)
        shutil.copyfile(image, images / image.name)
        asset = {"path": image.name, "sha256": file_digest(image),
                 **{key: sample["visible"][key] for key in ("width", "height")}}
        samples.append({key: sample[key] for key in ("sample_key", "sample_id", "condition")}
                       | {"fused_image": asset})
    if not samples:
        return
    try:
        directory, weight = verify_package(settings, model)
        shutil.copytree(directory, package_copy)
        if directory_digest(package_copy) != model["code_sha256"]:
            raise RunInputError("Downstream package changed during staging")
        response = infer_model(
            package_copy, model["entry"], downstream["image"], images, weight, attempt,
            {"device": snapshot["device"], "seed": snapshot["seed"], "samples": samples,
             "artifacts": [artifact], "inputs": ["fused_image"], "context": context,
             "weight_sha256": model["weight_sha256"]},
        )
    except (OSError, RunnerError, RunInputError) as error:
        for sample in samples:
            outcomes[sample["sample_key"]].setdefault("artifact_errors", {})[artifact] = str(error)
        return
    input_assets = {sample["sample_key"]: sample["fused_image"] for sample in samples}
    for result in response["samples"]:
        key = result["sample_key"]
        outcome = outcomes[key]
        outcome.setdefault("artifacts", {}).update(result["artifacts"])
        if result.get("error"):
            outcome.setdefault("artifact_errors", {})[artifact] = result["error"]
        outcome.setdefault("metadata", {})["downstream"] = {
            "model_id": downstream["model_id"], "input_sha256": input_assets[key]["sha256"],
            "inference": result.get("metadata", {}),
        }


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
        scores = [row["score"] for row in group if row["status"] == "ok" and row["score"] is not None]
        yield {
            **{field: group[0][field] for field in ("scope", "metric", "family", "device")},
            "condition": condition, "planned_count": len(group),
            "success_count": sum(counts[status] for status in SUCCESS),
            "failed_count": counts["failed"], "undefined_count": counts["undefined"],
            "infinite_count": counts["positive_infinity"] + counts["negative_infinity"],
            "finite_count": len(scores), "mean": math.fsum(scores) / len(scores) if scores else None,
        }


def _detection_sample(prediction, sample, label_path, protocol):
    detections = json.loads(prediction.read_bytes())
    visible = sample["visible"]
    dimensions = (visible["width"], visible["height"])
    targets = read_reference_yolo_targets(label_path, dimensions)
    matches = detection_matches(
        detections, targets, class_count=len(protocol["classes"]), image_size=dimensions,
    )
    return matches, {"details": matches.details}


def _segmentation_sample(prediction, _sample, label_path, protocol):
    matrix = segmentation_confusion(prediction, label_path, class_count=len(protocol["classes"]),
                                    ignore_ids=protocol["ignore_ids"])
    return matrix, {
        "valid_pixels": int(matrix.sum()), "correct_pixels": int(matrix.trace()),
        "confusion_matrix": matrix.tolist(),
    }


def _task_result(snapshot, family, outcomes, staging, attempt, label_errors, runtime_changed):
    protocol = snapshot["task_protocol"]
    artifact = DOWNSTREAM_ARTIFACTS[family]
    samples = {}
    contributions = []
    evaluate = {"detection": _detection_sample, "segmentation": _segmentation_sample}[family]
    for sample in snapshot["samples"]:
        key = sample["sample_key"]
        outcome = outcomes.get(key, {})
        prediction = outcome.get("artifacts", {}).get(artifact)
        entry = {"prediction": prediction or "", "status": "ok", "reason": ""}
        try:
            if runtime_changed:
                raise ValueError("Metric library versions differ from the frozen preview")
            if key in label_errors:
                raise ValueError(label_errors[key])
            if family not in sample["eligible_metrics"]:
                raise ValueError("Sample ineligible in the dataset manifest")
            if not prediction:
                reason = outcome.get("artifact_errors", {}).get(artifact, outcome.get("error"))
                raise ValueError(reason or f"Missing {artifact} prediction")
            label = staging / "labels" / sample["label"]["path"]
            contribution, evidence = evaluate(attempt / prediction, sample, label, protocol)
            contributions.append(contribution)
            entry.update(evidence)
        except (ValueError, OSError, SyntaxError, OverflowError, TypeError) as error:
            entry.update(status="failed", reason=str(error))
        samples[key] = entry

    if family == "detection":
        result = detection_summary(contributions, protocol["classes"])
    else:
        result = segmentation_summary(contributions, protocol["classes"],
                                      exclude_from_mean=protocol["exclude_from_mean"])
    failed = len(samples) - len(contributions)
    if failed:
        for key in {"map50", "map50_95", "miou"} & result.keys():
            result[key] = None
        for row in result["class_rows"]:
            for key in {"ap50", "ap50_95", "iou"} & row.keys():
                row[key] = None
    return {**result, "protocol": protocol, "samples": samples, "failed_count": failed,
            "planned_count": len(samples), "evaluated_count": len(contributions)}


def _task_rows(snapshot, metric, result, outcomes):
    rows = []
    protocol = result["protocol"]
    provenance = dict(zip(PROVENANCE_COLUMNS, (
        protocol["source"], protocol.get("weight_source", "native"),
        protocol.get("model_id", snapshot["model_id"]), protocol.get("weight_sha256"),
        protocol.get("config_sha256", snapshot["model"]["code_sha256"]),
        protocol.get("device", snapshot["device"]),
    )))
    for sample in snapshot["samples"]:
        key = sample["sample_key"]
        entry = result["samples"][key]
        rows.append({
            "sample_key": key, "sample_id": sample["sample_id"],
            "condition": sample["condition"] or "", "scope": snapshot["scope"],
            "metric": metric["id"], "family": metric["family"], "device": "cpu",
            "score": None, "status": entry["status"], "reason": entry["reason"],
            "fused_image": outcomes.get(key, {}).get("artifacts", {}).get("fused_image", ""),
            "prediction": entry["prediction"],
            **provenance,
        })
    summary, = _summaries(rows)
    score = result[metric["id"]]
    summary.update(mean=score, finite_count=int(score is not None),
                   undefined_count=int(score is None and not result["failed_count"]), **provenance)
    summary.update({key: result[key] for key in TASK_TOTAL_COLUMNS if key in result})
    return rows, summary


def _write_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def _detection_rows(result):
    for key, sample in result["samples"].items():
        if "details" not in sample:
            continue
        details = sample["details"]
        for pair in details["matches"]:
            yield {"sample_key": key, "status": "tp", **pair}
        for index in details["unmatched_prediction_indices"]:
            yield {"sample_key": key, "status": "fp", "prediction_index": index}
        for index in details["unmatched_target_indices"]:
            yield {"sample_key": key, "status": "fn", "target_index": index}


def _export_task_results(attempt, task_results):
    _write_json(attempt / "task-results.json", {
        family: {key: value for key, value in result.items() if key != "pr_curves"}
        for family, result in task_results.items()
    })
    _write_csv(attempt / "classes.csv", TASK_CLASS_COLUMNS, (
        {"family": family, **row} for family, result in task_results.items() for row in result["class_rows"]
    ))
    files = ["classes.csv"]
    if "detection" in task_results:
        files.append("pr-curves.csv")
        _write_csv(attempt / files[-1], ("class_id", "class_name", "iou_threshold", "rank", "score",
                                        "precision", "recall"), task_results["detection"]["pr_curves"])
        files.append("detection-matches.csv")
        _write_csv(attempt / files[-1], ("sample_key", "status", "target_index", "prediction_index",
                                      "class_id", "iou"), _detection_rows(task_results["detection"]))
    if "segmentation" in task_results:
        files.append("confusion-matrix.csv")
        _write_csv(attempt / files[-1], ("target_id", "prediction_id", "pixels"), (
            {"target_id": target, "prediction_id": prediction, "pixels": pixels}
            for target, row in enumerate(task_results["segmentation"]["confusion_matrix"])
            for prediction, pixels in enumerate(row)
        ))
    return files


def evaluate(settings, run, progress=None):
    snapshot = run["snapshot"]
    root = settings.state_root / "runs"
    root.mkdir(parents=True, exist_ok=True)
    attempt_number = run.get("attempt_count", 1)
    destination_name = f"{run['id']}.attempt-{attempt_number}"
    destination = root / destination_name
    metrics = snapshot["metrics"]
    phases = 2 + int(bool(snapshot.get("downstream"))) + int(any(
        metric["family"] in TASK_FAMILIES for metric in metrics
    )) + len(metrics) + 1
    phase_index = 0

    def report(stage, label):
        nonlocal phase_index
        phase_index += 1
        if progress:
            progress({"stage": stage, "label": label, "phase_index": min(phase_index, phases),
                      "phase_count": phases, "updated_at": datetime.now(timezone.utc).isoformat()})

    with TemporaryDirectory(prefix=f".{run['id']}-", dir=root) as temp:
        staging = Path(temp)
        # Keep published files outside the disposable input tree. The database
        # exposes this attempt only after validation and lease-fenced finish.
        attempt = destination
        attempt.mkdir()
        _write_json(attempt / "config.json", snapshot)
        report("input_validation", "核对并准备输入")
        report("model_inference", "融合模型推理")
        try:
            outcomes, data, label_errors = _model_outputs(settings, snapshot, attempt, staging)
        except (OSError, RunnerError, RunInputError) as error:
            outcomes = {sample["sample_key"]: {"error": str(error)} for sample in snapshot["samples"]}
            data = staging / "input"
            label_errors = {}
        if snapshot.get("downstream"):
            report("downstream_inference", "下游任务推理")
            _downstream_outputs(settings, snapshot, outcomes, attempt, staging)
        artifact_index = {}
        for key, outcome in outcomes.items():
            artifact_index[key] = {
                "artifacts": {kind: {"path": path, "sha256": file_digest(attempt / path)}
                              for kind, path in outcome.get("artifacts", {}).items()},
                "error": outcome.get("error"),
                **{field: outcome[field] for field in ("metadata", "artifact_errors") if field in outcome},
            }
        _write_json(attempt / "artifacts.json", artifact_index)

        totals = Counter()
        metric_ids = [metric["id"] for metric in snapshot["metrics"]]
        runtime_changed = library_versions(metric_ids) != snapshot["metric_runtime"]
        families = sorted({metric["family"] for metric in snapshot["metrics"]} & TASK_FAMILIES)
        if families:
            report("task_scoring", "检测 / 分割指标计算")
        task_results = {family: _task_result(snapshot, family, outcomes, staging, attempt,
                                             label_errors, runtime_changed) for family in families}
        sample_columns = (*SAMPLE_COLUMNS, "prediction", *PROVENANCE_COLUMNS) if task_results else SAMPLE_COLUMNS
        summary_columns = (*SUMMARY_COLUMNS, *PROVENANCE_COLUMNS, *TASK_TOTAL_COLUMNS) if task_results else SUMMARY_COLUMNS
        csv_files = ["samples.csv", "summary.csv"]
        if task_results:
            csv_files.extend(_export_task_results(attempt, task_results))
        with ((attempt / "samples.csv").open("w", newline="", encoding="utf-8") as detail_file,
              (attempt / "summary.csv").open("w", newline="", encoding="utf-8") as summary_file):
            details = csv.DictWriter(detail_file, fieldnames=sample_columns)
            details.writeheader()
            summaries = csv.DictWriter(summary_file, fieldnames=summary_columns)
            summaries.writeheader()
            for metric in metrics:
                report("metric", f"计算 {metric['id']} 指标")
                family = metric["family"]
                if family in task_results:
                    rows, summary = _task_rows(snapshot, metric, task_results[family], outcomes)
                    summaries.writerow(summary)
                else:
                    rows = _metric_rows(settings, snapshot, metric, outcomes, data, attempt, runtime_changed)
                    summaries.writerows(_summaries(rows))
                details.writerows(rows)
                totals.update(row["status"] for row in rows)
        report("publishing", "校验并发布结果")
    # Network filesystems can expose a directory before its contents. Never
    # publish a successful record pointing at an empty or incomplete result.
    for name in ("config.json", "samples.csv", "summary.csv", "artifacts.json"):
        path = destination / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RunInputError(f"Published result is missing or empty: {name}")
    for outcome in artifact_index.values():
        for artifact in outcome["artifacts"].values():
            if not (destination / artifact["path"]).is_file():
                raise RunInputError(f"Published artifact is missing: {artifact['path']}")
    successful = sum(totals[status] for status in SUCCESS)
    status = "SUCCEEDED" if successful == totals.total() else "PARTIAL" if successful else "FAILED"
    return status, {
        "output_directory": f"runs/{destination_name}", "attempt_count": attempt_number,
        "csv": csv_files,
        "metric_status_counts": dict(totals), "planned_samples": len(snapshot["samples"]),
        **({"task_summary": {
            family: {key: value for key, value in result.items()
                     if key in {"map50", "map50_95", "miou", "evaluated_count", "failed_count",
                                "target_count", "prediction_count", "valid_pixels", "correct_pixels",
                                "scored_class_count"}}
            for family, result in task_results.items()
        }} if task_results else {}),
    }


def _lease_options():
    return (max(10, int(os.getenv("IVIF_WORKER_LEASE_SECONDS", "30"))),
            max(1, int(os.getenv("IVIF_WORKER_MAX_ATTEMPTS", "2"))),
            max(60, int(os.getenv("IVIF_WORKER_RUN_TIMEOUT_SECONDS", "7200"))))


def _claim(settings, store, device=None):
    lease, attempts, _ = _lease_options()
    return store.claim(f"{os.getenv('HOSTNAME', 'worker')}:{os.getpid()}:{uuid4().hex[:8]}",
                       lease_seconds=lease, max_attempts=attempts, device=device)


def cleanup_stale_attempts(settings, store):
    """Remove old orphaned scratch only after its run has become terminal.

    A lease may expire temporarily during I/O or a heartbeat delay. A RUNNING
    record must never be treated as permission to delete its working directory.
    A grace period also protects a newly created directory from a stale DB read.
    """
    root = (settings.state_root / "runs").resolve()
    root.mkdir(parents=True, exist_ok=True)
    with store.engine.connect() as connection:
        records = dict(connection.execute(select(runs.c.id, runs.c.status)).all())
    cutoff = time.time() - 24 * 60 * 60

    def removable(path, run_id):
        if records.get(run_id) in ("RUNNING", "QUEUED"):
            return False
        try:
            return path.stat().st_mtime < cutoff
        except FileNotFoundError:
            return False

    removed = []
    for path in root.iterdir():
        if re.fullmatch(r"\.[a-f0-9]{32}-.+", path.name) is None or not path.is_dir() or path.is_symlink():
            continue
        run_id = path.name[1:33]
        if not removable(path, run_id):
            continue
        if path.resolve().parent != root:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path.name)

    control = (settings.state_root / "worker-control").resolve()
    if control.is_dir():
        for path in control.iterdir():
            if path.suffix not in {".json", ".result.json"} or path.is_symlink() or not path.is_file():
                continue
            run_id = path.name[:32]
            if removable(path, run_id) and path.resolve().parent == control:
                path.unlink(missing_ok=True)
    return removed


def _finish_attempt(store, run, status, result):
    if store.finish(run["id"], run["lease_token"], status, result):
        return True
    directory = result.get("output_directory")
    if directory:
        root = store.engine.url.database
        # The worker owns only its uniquely named attempt output; a stale attempt is never referenced.
        state_root = Path(root).parent
        safe = state_root / directory
        if safe.parent == state_root / "runs" and safe.name == f"{run['id']}.attempt-{run['attempt_count']}":
            shutil.rmtree(safe, ignore_errors=True)
    return False


def work_once(settings, store, *, device=None):
    """Synchronous worker entrypoint retained for deterministic unit tests."""
    lease_seconds, max_attempts, _ = _lease_options()
    run = _claim(settings, store, device)
    if run is None:
        return False
    stopped = Event()

    def heartbeat():
        while not stopped.wait(max(1, lease_seconds // 3)):
            if not store.renew(run["id"], run["lease_token"], lease_seconds=lease_seconds):
                stopped.set()

    keeper = Thread(target=heartbeat, daemon=True)
    keeper.start()
    progress = lambda payload: store.set_progress(run["id"], run["lease_token"], payload)
    try:
        status, result = evaluate(settings, run, progress=progress)
    except Exception as error:
        logger.exception("Evaluation run %s failed", run["id"])
        status, result = "FAILED", {"error": str(error)}
    finally:
        stopped.set()
        keeper.join(timeout=lease_seconds)
    _finish_attempt(store, run, status, result)
    return True


def _attempt_child(configuration_path):
    configuration_path = Path(configuration_path)
    configuration = json.loads(configuration_path.read_text(encoding="utf-8"))
    settings = Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    progress = lambda payload: store.set_progress(configuration["id"], configuration["lease_token"], payload)
    status, result = evaluate(settings, configuration, progress=progress)
    response = configuration_path.with_suffix(".result.json")
    response.write_text(json.dumps({"status": status, "result": result}, ensure_ascii=False), encoding="utf-8")


def supervised_work_once(settings, store, *, device=None):
    """Run a lease-fenced attempt in a child process the supervisor can terminate."""
    lease_seconds, max_attempts, timeout_seconds = _lease_options()
    global _last_cleanup
    if time.monotonic() - _last_cleanup > 600:
        cleanup_stale_attempts(settings, store)
        _last_cleanup = time.monotonic()
    if device and device.startswith("cuda:"):
        queued = store.device_queue_counts().get(device, {}).get("queued_runs", 0)
        if not queued:
            return False
        from .fleet import gpu_has_memory
        if not gpu_has_memory(device):
            return False
    run = _claim(settings, store, device)
    if run is None:
        return False
    if device and device.startswith("cuda:"):
        from .fleet import gpu_uuid
        expected = (run.get("snapshot", {}).get("execution_node") or {}).get("gpu_uuid")
        actual = gpu_uuid(device)
        if expected and actual != expected:
            _finish_attempt(store, run, "FAILED", {"error": "Selected GPU UUID changed after preview"})
            return True
    control = settings.state_root / "worker-control"
    control.mkdir(parents=True, exist_ok=True)
    token = uuid4().hex
    config_path = control / f"{run['id']}-{run['attempt_count']}-{token}.json"
    result_path = config_path.with_suffix(".result.json")
    config_path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    process = None
    error = None
    started = time.monotonic()
    next_heartbeat = started + max(1, lease_seconds // 3)
    try:
        environment = os.environ.copy()
        if device:
            environment["IVIF_WORKER_DEVICE"] = device
        process = subprocess.Popen([sys.executable, "-B", "-m", "evaluation.worker",
                                    "--attempt-child", str(config_path)],
                                   cwd=Path(__file__).resolve().parents[1],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", errors="replace", env=environment)
        while process.poll() is None:
            now = time.monotonic()
            if now - started > timeout_seconds:
                error = f"Evaluation attempt timed out after {timeout_seconds} seconds"
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
                break
            if now >= next_heartbeat:
                if not store.renew(run["id"], run["lease_token"], lease_seconds=lease_seconds):
                    error = "Worker lease was reclaimed by another attempt"
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)
                    break
                next_heartbeat = now + max(1, lease_seconds // 3)
            time.sleep(0.25)
        stderr = process.stderr.read()[-4000:] if process.stderr else ""
        if error is None:
            if process.returncode:
                error = f"Worker attempt exited with code {process.returncode}: {stderr.strip()}"
            elif not result_path.is_file():
                error = "Worker attempt exited without a result record"
        if error is None:
            response = json.loads(result_path.read_text(encoding="utf-8"))
            _finish_attempt(store, run, response["status"], response["result"])
        else:
            store.release_for_retry(run["id"], run["lease_token"], error, max_attempts=max_attempts)
            own = settings.state_root / "runs" / f"{run['id']}.attempt-{run['attempt_count']}"
            shutil.rmtree(own, ignore_errors=True)
            logger.error("Evaluation run %s attempt %d failed: %s", run["id"], run["attempt_count"], error)
    except Exception as failure:
        store.release_for_retry(run["id"], run["lease_token"], str(failure), max_attempts=max_attempts)
        logger.exception("Evaluation run %s attempt %d failed", run["id"], run["attempt_count"])
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        config_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    return True


def main():
    from .asset_catalog import recover_catalog_jobs, run_catalog_job
    from .ai_jobs import recover_interrupted_jobs, run_ai_job
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued run")
    parser.add_argument("--device", default=os.getenv("IVIF_WORKER_DEVICE"),
                        help="Claim only the queue for this CPU or CUDA device")
    parser.add_argument("--attempt-child", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.attempt_child:
        _attempt_child(args.attempt_child)
        return
    settings = Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    if args.once:
        if not supervised_work_once(settings, store, device=args.device) and args.device in (None, "cpu") \
                and not run_ai_job(settings, store):
            run_catalog_job(settings, store)
        return
    if args.device in (None, "cpu"):
        recover_interrupted_jobs(store)
        recover_catalog_jobs(store)
    while True:
        did_work = supervised_work_once(settings, store, device=args.device)
        if args.device in (None, "cpu"):
            did_work = run_ai_job(settings, store) or did_work
            did_work = run_catalog_job(settings, store) or did_work
        if not did_work:
            time.sleep(1)


if __name__ == "__main__":
    main()
