"""Rank comparable published results using their frozen evidence."""

from collections import defaultdict

from .datasets import _digest
from .metrics import METRICS, TASK_FAMILIES
from .review import ReviewError
from .training import comparison_training_signature


# Stage-three MTFusion reference contexts have fixed postprocessing and scoring.
NATIVE_PROTOCOLS = {"m3fd-detection": "mtfusion-m3fd-conf001-nms050",
                    "fmb-segmentation": "mtfusion-fmb-class-argmax"}
FUSION_LIBRARIES = {"Pillow", "numpy", "scipy", "scikit-image", "scikit-learn", "opencv-python",
                    "opencv-python-headless"}
IQA_LIBRARIES = {"Pillow", "pyiqa", "torch", "torchvision"}


def _signature(review, summary, row, metric, condition):
    snapshot = review.snapshot
    family = METRICS[metric].family
    keys = [sample["sample_key"] for sample in snapshot["samples"]
            if not condition or sample.get("condition") == condition]
    if (not keys or row["planned_count"] != len(keys) or row["finite_count"] !=
            (1 if family in TASK_FAMILIES else len(keys)) or row["success_count"] != len(keys)
            or any(row.get(name) for name in ("failed_count", "undefined_count", "infinite_count"))
            or row["mean"] is None):
        raise ValueError("指标覆盖不完整或存在非有限结果")
    if snapshot.get("protocol_version") not in (1, 2, 3) or not snapshot.get("metric_runtime"):
        raise ValueError("历史快照缺少可确认的指标协议")
    dataset = [snapshot[name] for name in ("dataset_id", "dataset_version", "manifest_sha256", "scope")]
    scoring = [metric, row["device"]]
    normalized_keys = sorted(keys)
    if family in TASK_FAMILIES:
        task = snapshot.get("task_protocol") or {}
        details = summary["tasks"][family]
        if not task.get("classes") or row.get("evaluated_count") != len(keys):
            raise ValueError("任务协议或聚合分母不完整")
        if family == "detection":
            denominator = row.get("target_count")
        else:
            denominator = [row.get("valid_pixels"), [
                item["class_id"] for item in details["class_rows"] if item["in_mean"]
            ]]
        scoring.extend([task["classes"], task["ignore_ids"], task["exclude_from_mean"], denominator])
        origin = task.get("source")
        if origin == "cascade":
            fields = ("weight_sha256", "config_sha256", "image", "device")
            if not all(task.get(field) for field in fields):
                raise ValueError("级联权重、配置或设备缺少冻结证据")
            scoring.extend([origin, *(task[field] for field in fields)])
        elif origin == "native":
            context = (snapshot.get("context") or {}).get("id")
            if context not in NATIVE_PROTOCOLS:
                raise ValueError("历史原生后处理协议无法确认")
            # Native MTFusion preserves reference order and a shared RNG sequence.
            normalized_keys = keys
            scoring.extend([origin, context, NATIVE_PROTOCOLS[context], snapshot["device"], snapshot["seed"]])
        else:
            raise ValueError("任务预测来源无法确认")
    else:
        libraries = FUSION_LIBRARIES if family == "fusion" else IQA_LIBRARIES
        versions = {key: value for key, value in snapshot["metric_runtime"].items() if key in libraries}
        if not versions:
            raise ValueError("指标环境缺少冻结记录")
        scoring.append(versions)
        if family == "iqa":
            resources = snapshot.get("iqa_assets", {})
            if metric not in resources:
                raise ValueError("IQA 资源缺少冻结摘要")
            scoring.append(resources[metric])
    evidence = {"dataset": dataset, "condition": condition, "sample_keys": normalized_keys,
                "scoring": scoring}
    return _digest(evidence), dataset, normalized_keys


def compare(reviews, metric, condition, *, strict_training=False):
    if metric not in METRICS:
        raise ValueError("未知指标")
    entries = []
    groups = defaultdict(list)
    signatures = {}
    training_signatures = {}
    for review in reviews:
        entry = {key: review.info.get(key) for key in ("id", "source", "status", "model_name",
                                                       "dataset_id", "scope", "condition", "task_protocol")}
        entry.update(row=None, rank=None, group=None, reason=None, comparisons=[])
        try:
            summary = review.summary()
            row = next((item for item in summary["rows"]
                        if item["metric"] == metric and item["condition"] == condition), None)
            entry["row"] = row
            if row is None:
                raise ValueError("此运行没有该指标或条件")
            signature, dataset, keys = _signature(review, summary, row, metric, condition)
            if strict_training:
                training = comparison_training_signature(review.snapshot, METRICS[metric].family in TASK_FAMILIES)
                training_signatures[entry["source"], entry["id"]] = training
                signature = _digest([signature, training])
        except (ReviewError, ValueError) as error:
            entry["reason"] = str(error)
        else:
            entry["group"] = signature[:12]
            groups[signature].append(entry)
            signatures[entry["source"], entry["id"]] = (signature, dataset, keys)
        entries.append(entry)
    higher_better = METRICS[metric].higher_better
    for group in groups.values():
        if len(group) < 2:
            group[0]["reason"] = "当前没有同组运行"
            continue
        ordered = sorted(group, key=lambda item: item["row"]["mean"], reverse=higher_better)
        previous = None
        for position, entry in enumerate(ordered, 1):
            score = entry["row"]["mean"]
            if score != previous:
                rank = position
            entry["rank"], previous = rank, score
    for entry in entries:
        left = signatures.get((entry["source"], entry["id"]))
        if left is None:
            continue
        for other in entries:
            right = signatures.get((other["source"], other["id"]))
            if right is None or left[0] == right[0]:
                continue
            if left[1:] != right[1:]:
                reason = "数据版本、范围或样本集合不同"
            elif strict_training and training_signatures[entry["source"], entry["id"]] != (
                    training_signatures[other["source"], other["id"]]):
                reason = "训练数据或监督条件不同"
            else:
                a, b = entry["task_protocol"] or {}, other["task_protocol"] or {}
                if METRICS[metric].family not in TASK_FAMILIES:
                    reason = "指标设备、依赖或资源协议不同"
                elif a.get("source") != b.get("source"):
                    reason = "原生与级联任务协议分别排名"
                elif a.get("source") == "cascade" and a.get("weight_sha256") != b.get("weight_sha256"):
                    reason = "级联权重不同"
                else:
                    reason = "任务配置、设备或计分分母不同"
            entry["comparisons"].append({"id": other["id"], "source": other["source"], "reason": reason})
    return {"metric": metric, "condition": condition, "higher_better": higher_better,
            "training_policy": "strict" if strict_training else "legacy", "runs": entries}
