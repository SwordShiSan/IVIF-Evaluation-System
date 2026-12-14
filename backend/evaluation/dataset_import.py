"""Validate and publish operator-staged image-fusion dataset releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from uuid import uuid4

from .dataset_assets import AssetError, read_detection_label, read_image, read_segmentation_label
from .dataset_specs import DATASETS
from .datasets import _digest, _summarize, _write_json
from .run_inputs import RunInputError, checked_path, file_digest, text_field
from .run_store import dataset_catalog, now


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
FAMILIES = {"fusion", "iqa", "detection", "segmentation"}
TASK_FAMILY = {"yolo": "detection", "mask": "segmentation"}
MAX_SCOPES = 50
MAX_FILES = 1_000_000
MAX_ISSUES = 5_000
RESERVED_IDS = {item.dataset_id for item in DATASETS}
STORAGE_LAYOUT = "paired-modalities-v1"


def _canonical_directory_component(value):
    if value not in {"", ".", ".."} and len(value) <= 32:
        return value
    return f"{value[:16]}-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:12]}"


def _canonical_asset_path(scope, condition, field, sample_id, suffix):
    """Map a source-specific path to the stable published directory layout."""
    stem = quote(sample_id, safe="-_.~")
    device_name = stem.split(".", 1)[0].casefold()
    reserved_names = {"", ".", "..", "con", "prn", "aux", "nul",
                      *(f"com{index}" for index in range(1, 10)),
                      *(f"lpt{index}" for index in range(1, 10))}
    if device_name in reserved_names:
        stem = hashlib.sha256(sample_id.encode("utf-8")).hexdigest()[:24]
    elif len(stem) > 40:
        stem = f"{stem[:20]}-{hashlib.sha256(sample_id.encode('utf-8')).hexdigest()[:12]}"
    directories = [_canonical_directory_component(scope)]
    if condition:
        directories.append(_canonical_directory_component(condition))
    directories.append({"infrared": "infrared", "visible": "visible", "label": "labels"}[field])
    return (PurePosixPath(*directories) / f"{stem}{suffix.lower()}").as_posix()


def _relative_directory(value, field):
    value = text_field(value, field)
    if "\\" in value or ":" in value or "\0" in value:
        raise RunInputError(f"{field} must be a relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RunInputError(f"{field} must be a relative POSIX path")
    return path.as_posix()


def normalize_import_config(settings, value):
    if not settings.asset_staging_root or not settings.asset_staging_root.is_dir():
        raise RunInputError("请先配置并创建 IVIF_ASSET_STAGING_ROOT 暂存目录")
    if not settings.asset_root:
        raise RunInputError("请先配置 IVIF_ASSET_ROOT 共享资产目录")
    if not isinstance(value, dict):
        raise RunInputError("数据集配置必须是 JSON 对象")

    dataset_id = text_field(value.get("dataset_id"), "dataset_id").strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?", dataset_id):
        raise RunInputError("dataset_id 仅可包含小写字母、数字和短横线")
    if dataset_id in RESERVED_IDS:
        raise RunInputError("不能覆盖系统内置数据集 ID")
    name = text_field(value.get("name"), "name")
    source_dir = _relative_directory(value.get("source_dir"), "source_dir")
    source_url = text_field(value.get("source_url"), "source_url")
    if not source_url.startswith(("https://", "http://", "doi:")):
        raise RunInputError("source_url 必须为可核验的网页地址或 DOI")
    use_terms = text_field(value.get("use_terms"), "use_terms")
    lineage = value.get("lineage", [])
    if (not isinstance(lineage, list) or len(lineage) > 100
            or not all(isinstance(item, str) and 0 < len(item) <= 200 for item in lineage)):
        raise RunInputError("lineage 必须是最多 100 项的字符串列表")

    protocol = value.get("protocol")
    if not isinstance(protocol, dict):
        raise RunInputError("protocol 必须是 JSON 对象")
    label_format = protocol.get("label_format")
    if label_format not in (None, "yolo", "mask"):
        raise RunInputError("label_format 仅支持 yolo、mask 或空值")
    classes = protocol.get("classes", [])
    if (not isinstance(classes, list) or len(classes) > 256
            or not all(isinstance(item, str) and 0 < len(item) <= 128 for item in classes)
            or len(set(classes)) != len(classes)):
        raise RunInputError("classes 必须是无重复的类别名称列表")
    ignore_ids = protocol.get("ignore_ids", [])
    if (not isinstance(ignore_ids, list) or len(ignore_ids) > 256
            or not all(type(item) is int and 0 <= item <= 255 for item in ignore_ids)
            or len(set(ignore_ids)) != len(ignore_ids)):
        raise RunInputError("ignore_ids 必须是无重复的 0-255 整数列表")
    allowed = protocol.get("allowed_metrics", ["fusion", "iqa"])
    if (not isinstance(allowed, list) or not allowed or not all(item in FAMILIES for item in allowed)
            or len(set(allowed)) != len(allowed)):
        raise RunInputError("allowed_metrics 包含未知或重复的指标类别")
    # Annotation availability is separate from task-metric eligibility. Retain
    # and validate labels even when no compatible downstream evaluator is registered.
    if label_format and not classes:
        raise RunInputError("标签协议必须提供有序类别名称")
    for label, family in TASK_FAMILY.items():
        if family in allowed and label_format != label:
            raise RunInputError(f"{family} 指标需要对应的 {label} 标签格式")
    if label_format is None and (classes or ignore_ids):
        raise RunInputError("无标签数据集不能声明类别或忽略 ID")
    if label_format == "yolo" and ignore_ids:
        raise RunInputError("YOLO 检测协议不支持 ignore_ids")
    if label_format == "mask" and any(item >= len(classes) for item in ignore_ids):
        raise RunInputError("分割 ignore_ids 必须小于类别数")

    scopes = value.get("scopes")
    if not isinstance(scopes, list) or not 1 <= len(scopes) <= MAX_SCOPES:
        raise RunInputError(f"scopes 必须包含 1 至 {MAX_SCOPES} 个范围")
    normalized_scopes, seen = [], set()
    for item in scopes:
        if not isinstance(item, dict):
            raise RunInputError("每个 scope 必须是 JSON 对象")
        scope = text_field(item.get("scope"), "scope")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", scope):
            raise RunInputError("scope 仅可包含小写字母、数字、下划线和短横线")
        if re.search(r"(^|[-_])train(?:ing)?($|[-_])", scope):
            raise RunInputError("数据集目录只接受官方评测范围；train/training 范围不可导入")
        condition = item.get("condition")
        if condition is not None:
            condition = text_field(condition, "condition")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", condition):
                raise RunInputError("condition 仅可包含字母、数字、点、下划线和短横线")
        identity = (scope, condition)
        if identity in seen:
            raise RunInputError("同一范围和退化条件不能重复配置")
        seen.add(identity)
        infrared_dir = _relative_directory(item.get("infrared_dir"), "infrared_dir")
        visible_dir = _relative_directory(item.get("visible_dir"), "visible_dir")
        label_dir = item.get("label_dir")
        if label_dir is not None:
            label_dir = _relative_directory(label_dir, "label_dir")
        if bool(label_format) != bool(label_dir):
            raise RunInputError("声明标签格式时必须配置 label_dir；无标签协议不得配置 label_dir")
        normalized_scopes.append({"scope": scope, "condition": condition,
                                  "infrared_dir": infrared_dir,
                                  "visible_dir": visible_dir, "label_dir": label_dir})

    default_scope = value.get("default_scope", normalized_scopes[0]["scope"])
    if default_scope not in {item["scope"] for item in normalized_scopes}:
        raise RunInputError("default_scope 不存在于 scopes")
    exclusions = value.get("exclusions", [])
    if not isinstance(exclusions, list) or len(exclusions) > 100_000:
        raise RunInputError("exclusions 必须是列表")
    normalized_exclusions = {}
    for item in exclusions:
        if not isinstance(item, dict):
            raise RunInputError("每条 exclusion 必须提供 scope、sample_id 和 reason")
        scope = text_field(item.get("scope"), "exclusion.scope")
        condition = item.get("condition")
        if condition is not None:
            condition = text_field(condition, "exclusion.condition")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", condition):
                raise RunInputError("exclusion.condition 格式无效")
        key = (scope, condition, text_field(item.get("sample_id"), "exclusion.sample_id"))
        reason = text_field(item.get("reason"), "exclusion.reason")
        if key in normalized_exclusions:
            raise RunInputError("同一范围内的样本不能重复排除")
        normalized_exclusions[key] = reason

    return {
        "dataset_id": dataset_id, "name": name, "source_dir": source_dir,
        "source": {"url": source_url, "use_terms": use_terms, "lineage": lineage},
        "protocol": {"allowed_metrics": allowed, "label_format": label_format,
                     "classes": classes, "ignore_ids": ignore_ids},
        "default_scope": default_scope, "scopes": normalized_scopes,
        "exclusions": [{"scope": scope, "condition": condition,
                        "sample_id": sample_id, "reason": reason}
                       for (scope, condition, sample_id), reason in normalized_exclusions.items()],
    }


def _safe_source(settings, relative):
    root = settings.asset_staging_root.resolve()
    source = checked_path(root, relative, directory=True)
    if source == root:
        raise RunInputError("source_dir 必须位于暂存根目录的子目录中")
    if source.is_symlink() or getattr(source, "is_junction", lambda: False)():
        raise RunInputError("暂存数据集目录不能是链接")
    count = 0
    for directory, dirs, files in os.walk(source, followlinks=False):
        current = Path(directory)
        for name in [*dirs, *files]:
            path = current / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise RunInputError(f"暂存数据集包含链接: {path.relative_to(source).as_posix()}")
            if not path.is_dir():
                count += 1
                if count > MAX_FILES:
                    raise RunInputError(f"数据集文件数超过上限 {MAX_FILES}")
    return source


def _index_images(root, relative, scope, issue, modality):
    directory = root.joinpath(*PurePosixPath(relative).parts)
    if not directory.is_dir() or directory.is_symlink():
        issue(scope, None, relative, "missing_directory", f"{modality} 图像目录不存在")
        return {}
    index = defaultdict(list)
    for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            issue(scope, path.stem, relative, "linked_input", "图像目录包含链接")
        elif path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
            index[path.stem.casefold()].append((path.stem, f"{relative}/{path.name}"))
    return index


def validate_dataset_import(settings, raw_config):
    _catalog_roots(settings)
    config = normalize_import_config(settings, raw_config)
    source_root = _safe_source(settings, config["source_dir"])
    report = {"dataset_id": config["dataset_id"], "name": config["name"],
              "issues": [], "issue_count": 0, "excluded": [], "scopes": {},
              "publishable": False}
    exclusions = {(item["scope"], item["sample_id"]): item["reason"]
                  for item in config["exclusions"] if item.get("condition") is None}
    conditioned_exclusions = {(item["scope"], item["condition"], item["sample_id"]): item["reason"]
                              for item in config["exclusions"] if item.get("condition") is not None}
    samples_by_scope = defaultdict(list)
    source_asset_paths = {}
    encountered = set()
    all_asset_hashes = []
    issue_total = 0

    def issue(scope, sample_id, asset, code, message):
        nonlocal issue_total
        issue_total += 1
        if len(report["issues"]) < MAX_ISSUES:
            report["issues"].append({"scope": scope, "sample_id": sample_id, "asset": asset,
                                     "code": code, "severity": "error", "message": message})

    for entry in config["scopes"]:
        scope, condition = entry["scope"], entry["condition"]
        ir = _index_images(source_root, entry["infrared_dir"], scope, issue, "红外")
        vi = _index_images(source_root, entry["visible_dir"], scope, issue, "可见光")
        labels = {}
        if entry["label_dir"]:
            label_path = source_root.joinpath(*PurePosixPath(entry["label_dir"]).parts)
            if not label_path.is_dir() or label_path.is_symlink():
                issue(scope, None, entry["label_dir"], "missing_directory", "标签目录不存在")
            else:
                suffix = ".txt" if config["protocol"]["label_format"] == "yolo" else ".png"
                for path in sorted(label_path.iterdir(), key=lambda item: item.name.casefold()):
                    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                        issue(scope, path.stem, entry["label_dir"], "linked_input", "标签目录包含链接")
                    elif path.is_file() and path.suffix.lower() == suffix:
                        labels.setdefault(path.stem.casefold(), []).append((path.stem,
                                                     f"{entry['label_dir']}/{path.name}"))
        ids = sorted(set(ir) | set(vi) | set(labels))
        before = issue_total
        valid_before = len(samples_by_scope[scope])
        for normalized_id in ids:
            sources = ir.get(normalized_id, [])
            visibles = vi.get(normalized_id, [])
            annotations = labels.get(normalized_id, [])
            candidate = (sources or visibles or annotations)[0][0]
            encountered.add((scope, condition, candidate))
            errors_before = issue_total
            if len(sources) != 1:
                issue(scope, candidate, entry["infrared_dir"],
                      "duplicate_key" if len(sources) > 1 else "missing_file",
                      "红外图像存在重复键" if len(sources) > 1 else "缺少红外图像")
            if len(visibles) != 1:
                issue(scope, candidate, entry["visible_dir"],
                      "duplicate_key" if len(visibles) > 1 else "missing_file",
                      "可见光图像存在重复键" if len(visibles) > 1 else "缺少可见光图像")
            if entry["label_dir"] and len(annotations) != 1:
                issue(scope, candidate, entry["label_dir"],
                      "duplicate_key" if len(annotations) > 1 else "missing_label",
                      "标签存在重复键" if len(annotations) > 1 else "缺少标签")
            if len(sources) == 1 and sources[0][0] != candidate:
                issue(scope, candidate, sources[0][1], "case_mismatch", "红外文件名大小写与样本键不同")
            if len(visibles) == 1 and visibles[0][0] != candidate:
                issue(scope, candidate, visibles[0][1], "case_mismatch", "可见光文件名大小写与样本键不同")
            if len(annotations) == 1 and annotations[0][0] != candidate:
                issue(scope, candidate, annotations[0][1], "case_mismatch", "标签文件名大小写与样本键不同")
            infrared = visible = annotation = None
            if len(sources) == 1 and len(visibles) == 1:
                try:
                    infrared = read_image(source_root, sources[0][1])
                    visible = read_image(source_root, visibles[0][1])
                    if (infrared["width"], infrared["height"]) != (visible["width"], visible["height"]):
                        raise AssetError("size_mismatch", "IR 与 VIS 图像尺寸不一致")
                except (AssetError, OSError) as error:
                    issue(scope, candidate, sources[0][1], getattr(error, "code", "invalid_image"), str(error))
                    infrared = visible = None
            if len(annotations) == 1 and visible is not None:
                try:
                    label_format = config["protocol"]["label_format"]
                    if label_format == "yolo":
                        annotation = read_detection_label(source_root, annotations[0][1],
                            image_size=(visible["width"], visible["height"]),
                            num_classes=len(config["protocol"]["classes"]))
                    elif label_format == "mask":
                        annotation = read_segmentation_label(source_root, annotations[0][1],
                            image_size=(visible["width"], visible["height"]),
                            num_classes=len(config["protocol"]["classes"]),
                            ignore_ids=config["protocol"]["ignore_ids"])
                except (AssetError, OSError) as error:
                    issue(scope, candidate, annotations[0][1], getattr(error, "code", "invalid_label"), str(error))

            for diagnostic in report["issues"][errors_before:]:
                diagnostic.setdefault("condition", condition)
            excluded_reason = (conditioned_exclusions.get((scope, condition, candidate))
                               or exclusions.get((scope, candidate)))
            sample_has_error = issue_total > errors_before
            if excluded_reason and sample_has_error:
                report["excluded"].append({"scope": scope, "sample_id": candidate,
                                           "condition": condition, "reason": excluded_reason})
                continue
            if excluded_reason and not sample_has_error:
                report["excluded"].append({"scope": scope, "sample_id": candidate,
                                           "condition": condition, "reason": excluded_reason})
                continue
            if sample_has_error or infrared is None or visible is None:
                continue
            if entry["label_dir"] and annotation is None:
                continue
            eligible = list(config["protocol"]["allowed_metrics"])
            source_paths = {"infrared": sources[0][1], "visible": visibles[0][1]}
            if annotation:
                source_paths["label"] = annotations[0][1]
            for field, asset in (("infrared", infrared), ("visible", visible), ("label", annotation)):
                if asset is not None:
                    asset["path"] = _canonical_asset_path(
                        scope, condition, field, candidate, Path(source_paths[field]).suffix,
                    )
            source_asset_paths[(scope, condition, candidate)] = source_paths
            samples_by_scope[scope].append({
                "sample_id": candidate, "condition": condition,
                "original_name": f"{candidate}{Path(sources[0][1]).suffix}",
                "infrared": infrared, "visible": visible, "label": annotation,
                "paired": True, "eligible_metrics": eligible,
            })
            all_asset_hashes.extend(asset["sha256"] for asset in (infrared, visible, annotation) if asset)

        report["scopes"].setdefault(scope, {"input_pairs": 0, "valid_pairs": 0,
                                            "excluded_count": 0, "conditions": []})
        summary = report["scopes"][scope]
        summary["input_pairs"] += len(ids)
        summary["valid_pairs"] += len(samples_by_scope[scope]) - valid_before
        summary["excluded_count"] += sum(1 for item in report["excluded"] if item["scope"] == scope)
        if condition not in summary["conditions"]:
            summary["conditions"].append(condition)
        if issue_total - before:
            summary.setdefault("issue_count", 0)
            summary["issue_count"] += issue_total - before

    for item in config["exclusions"]:
        scope, condition, sample_id = item["scope"], item.get("condition"), item["sample_id"]
        found = ((scope, condition, sample_id) in encountered if condition is not None
                 else any(key_scope == scope and key_sample == sample_id
                          for key_scope, _condition, key_sample in encountered))
        if not found:
            issue(scope, sample_id, None, "unknown_exclusion", "排除列表中的样本键未出现在源目录")
            if condition is not None and report["issues"] and report["issues"][-1]["code"] == "unknown_exclusion":
                report["issues"][-1]["condition"] = condition

    if issue_total > len(report["issues"]):
        report["issues_truncated"] = issue_total - len(report["issues"])
    report["issue_count"] = issue_total
    report["scopes"] = {key: value for key, value in report["scopes"].items() if value["input_pairs"]}
    report["excluded_count"] = len(report["excluded"])

    unresolved = []
    excluded_keys = {(item["scope"], item.get("condition"), item["sample_id"])
                     for item in report["excluded"]}
    for issue_item in report["issues"]:
        if issue_item.get("sample_id") is None or (
            issue_item["scope"], issue_item.get("condition"), issue_item["sample_id"]
        ) not in excluded_keys:
            unresolved.append(issue_item)
    protocol = dict(config["protocol"], name=config["name"], source=config["source"])
    manifest_without_keys = {
        "schema_version": 1, "dataset_id": config["dataset_id"], "dataset_name": config["name"],
        "relative_root": "", "default_scope": config["default_scope"], "protocol": protocol,
        "storage_layout": STORAGE_LAYOUT, "scopes": {},
    }
    content = {
        "dataset_id": config["dataset_id"], "source": config["source"],
        "protocol": protocol, "storage_layout": STORAGE_LAYOUT,
        "scopes": {scope: [
            {"sample_id": sample["sample_id"], "condition": sample["condition"],
             "infrared": sample["infrared"]["sha256"], "visible": sample["visible"]["sha256"],
             "label": sample["label"]["sha256"] if sample["label"] else None}
            for sample in rows]
            for scope, rows in sorted(samples_by_scope.items())},
    }
    dataset_version = _digest(content)
    relative_root = f"managed/{config['dataset_id']}/{dataset_version}"
    manifest_without_keys["relative_root"] = relative_root
    manifest_without_keys["dataset_version"] = dataset_version
    metrics = config["protocol"]["allowed_metrics"]
    for scope, rows in samples_by_scope.items():
        for sample in rows:
            parts = [config["dataset_id"], dataset_version, scope]
            if sample["condition"]:
                parts.append(sample["condition"])
            parts.append(sample["sample_id"])
            sample["sample_key"] = "/".join(parts)
        summary = _summarize(rows, metrics)
        summary["conditions"] = {}
        for condition in sorted({sample["condition"] for sample in rows if sample["condition"] is not None}):
            group = [sample for sample in rows if sample["condition"] == condition]
            summary["conditions"][condition] = _summarize(group, metrics)
        manifest_without_keys["scopes"][scope] = dict(summary, samples=rows)
    manifest_without_keys["manifest_sha256"] = _digest(manifest_without_keys)
    report["dataset_version"] = dataset_version
    report["manifest_sha256"] = manifest_without_keys["manifest_sha256"]
    report["publishable"] = bool(samples_by_scope) and not unresolved
    report["unresolved_issue_count"] = max(len(unresolved), report.get("issues_truncated", 0))
    report["excluded_samples"] = len(report["excluded"])
    report["sample_counts"] = {scope: len(rows) for scope, rows in samples_by_scope.items()}
    report["source_digest"] = _digest({"assets": sorted(all_asset_hashes), "source": config["source"]})
    report["exclusions"] = config["exclusions"]
    report["storage_layout"] = STORAGE_LAYOUT
    return {"config": config, "manifest": manifest_without_keys, "report": report,
            "source_asset_paths": source_asset_paths}


def _catalog_roots(settings):
    if not settings.asset_root or not settings.asset_staging_root:
        raise RunInputError("请配置 IVIF_ASSET_ROOT 与 IVIF_ASSET_STAGING_ROOT 后再管理数据集")
    asset_root = settings.asset_root.resolve()
    staging_root = settings.asset_staging_root.resolve()
    if staging_root == asset_root or not staging_root.is_relative_to(asset_root):
        raise RunInputError("IVIF_ASSET_STAGING_ROOT 必须位于 IVIF_ASSET_ROOT 下")
    protected = [settings.data_root.resolve(), settings.catalog_root.resolve(),
                 settings.model_root.resolve(), settings.state_root.resolve(), settings.iqa_cache.resolve()]
    if any(asset_root.is_relative_to(path) or path.is_relative_to(asset_root) for path in protected):
        raise RunInputError("IVIF_ASSET_ROOT 不能与数据、清单、模型、运行状态或 IQA 缓存目录重叠")
    for index, left in enumerate(protected):
        for right in protected[index + 1:]:
            if left.is_relative_to(right) or right.is_relative_to(left):
                raise RunInputError("数据、清单、模型、运行状态和 IQA 缓存目录不能互相包含")
        if staging_root.is_relative_to(left) or left.is_relative_to(staging_root):
            raise RunInputError("暂存目录不能包含或位于数据、清单、模型、运行状态和 IQA 缓存目录中")


def _copy_assets(settings, config, manifest, source_asset_paths, job_id):
    source_root = _safe_source(settings, config["source_dir"])
    version = manifest["dataset_version"]
    relative_root = manifest["relative_root"]
    destination = checked_path(settings.data_root, relative_root, directory=True) if (
        settings.data_root / relative_root
    ).is_dir() else settings.data_root.resolve() / relative_root
    root = settings.data_root.resolve()
    parent = root
    for part in PurePosixPath(relative_root).parts[:-1]:
        parent = parent / part
        if parent.exists() and (parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()):
            raise RunInputError("发布目录不能经过符号链接或 junction")
        if parent.exists() and not parent.resolve().is_relative_to(root):
            raise RunInputError("发布目录超出数据根目录")
    root.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep the temporary path short for Windows workstations whose system temp
    # directory may already be deeply nested. It remains on the data volume, so
    # the final directory rename is atomic on the target filesystem.
    temporary = root / f".ivif-import-{job_id[:12]}"
    if temporary.exists():
        raise RunInputError("临时发布目录已存在，请重新提交发布任务")
    temporary.mkdir(parents=True)
    try:
        for scope_name, scope in manifest["scopes"].items():
            for sample in scope["samples"]:
                source_paths = source_asset_paths.get(
                    (scope_name, sample["condition"], sample["sample_id"]),
                )
                if source_paths is None:
                    raise RunInputError(f"缺少样本源文件映射: {sample['sample_key']}")
                for field in ("infrared", "visible", "label"):
                    asset = sample.get(field)
                    if not asset:
                        continue
                    relative = asset["path"]
                    source_relative = source_paths[field]
                    source = checked_path(source_root, source_relative)
                    if file_digest(source) != asset["sha256"]:
                        raise RunInputError(f"暂存文件摘要变化: {source_relative}")
                    target = temporary.joinpath(*PurePosixPath(relative).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                    if file_digest(target) != asset["sha256"]:
                        raise RunInputError(f"复制后的文件摘要不一致: {relative}")
        if destination.exists():
            raise RunInputError("相同数据集版本已经存在；请从目录中选择新的源版本")
        temporary.replace(destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def publish_dataset_release(settings, store, config, job_id):
    _catalog_roots(settings)
    validated = validate_dataset_import(settings, config)
    if not validated["report"]["publishable"]:
        raise RunInputError("数据集仍有未解决的问题，不能发布")
    manifest, report = validated["manifest"], validated["report"]
    dataset_id, version = manifest["dataset_id"], manifest["dataset_version"]
    release_id = f"{dataset_id}:{version}"
    existing = store.get(dataset_catalog, release_id)
    if existing and existing["status"] == "PUBLISHED":
        report_path = f"reports/{version}-cleaning.json"
        legacy_report = f"reports/datasets/{dataset_id}/{version}/cleaning-report.json"
        if not (settings.asset_root / report_path).is_file() and (settings.asset_root / legacy_report).is_file():
            report_path = legacy_report
        return {"dataset_id": dataset_id, "version": version, "dataset_version": version,
                "manifest_sha256": existing["manifest_sha256"], "status": "PUBLISHED",
                "idempotent": True,
                "cleaning_report": report_path}

    _copy_assets(settings, validated["config"], manifest,
                 validated["source_asset_paths"], job_id)
    relative_manifest = f"versions/{dataset_id}/{version}.json"
    version_path = settings.catalog_root / relative_manifest
    version_path.parent.mkdir(parents=True, exist_ok=True)
    active_path = settings.catalog_root / f"{dataset_id}.json"
    previous_active = active_path.read_bytes() if active_path.is_file() else None
    inventory_value = os.getenv("IVIF_DEPLOYED_SAMPLES")
    inventory_target = None
    previous_inventory = None
    # Keep report paths short enough for Windows installs whose temp/base paths
    # can already be deep. The full digest remains in the filename and record.
    report_root = settings.asset_root / "reports"
    report_root.mkdir(parents=True, exist_ok=True)
    report_path = report_root / f"{version}-cleaning.json"
    try:
        _write_json(version_path, manifest)
        _write_json(active_path, manifest)
        _write_json(report_path, report)
        _write_json(report_root / f"{version}-manifest.json", manifest)
        if inventory_value:
            inventory_target = Path(inventory_value).expanduser()
            if inventory_target.is_symlink() or not inventory_target.is_file():
                raise RunInputError("IVIF_DEPLOYED_SAMPLES 必须指向现有普通 JSON 文件")
            previous_inventory = inventory_target.read_bytes()
            inventory = json.loads(previous_inventory)
            if not isinstance(inventory, dict):
                raise RunInputError("已部署样本清单格式无效")
            sample_keys, scope_records = [], {}
            for scope_name, scope in manifest["scopes"].items():
                keys = [sample["sample_key"] for sample in scope["samples"]]
                sample_keys.extend(keys)
                grouped = defaultdict(list)
                for sample in scope["samples"]:
                    if sample["condition"] is not None:
                        grouped[sample["condition"]].append(sample["sample_key"])
                scope_record = {"sample_keys": keys, "expected_count": len(keys),
                                "deployed_count": len(keys), "complete": True}
                if grouped:
                    scope_record["conditions"] = {
                        condition: {"sample_keys": condition_keys,
                                    "expected_count": len(condition_keys),
                                    "deployed_count": len(condition_keys), "complete": True}
                        for condition, condition_keys in grouped.items()
                    }
                scope_records[scope_name] = scope_record
            inventory[dataset_id] = {
                "manifest_sha256": manifest["manifest_sha256"],
                "sample_keys": sorted(sample_keys), "scopes": scope_records,
                "asset_kinds": ["infrared", "visible"] + (
                    ["label"] if manifest["protocol"]["label_format"] else []),
            }
            _write_json(inventory_target, inventory)
        timestamp = now()
        source = validated["config"]["source"] | {
            "source_digest": report["source_digest"], "name": validated["config"]["name"]}
        cleaning = {key: value for key, value in report.items()
                    if key not in {"issues", "exclusions"}}
        with store.engine.begin() as connection:
            connection.execute(dataset_catalog.insert().values(
                release_id=release_id, dataset_id=dataset_id, version=version,
                status="PUBLISHED", manifest_sha256=manifest["manifest_sha256"],
                manifest_path=relative_manifest, source=source, cleaning_report=cleaning,
                created_at=timestamp, published_at=timestamp, updated_at=timestamp,
            ))
    except BaseException:
        if previous_active is None:
            active_path.unlink(missing_ok=True)
        else:
            temporary = active_path.with_suffix(".rollback.tmp")
            temporary.write_bytes(previous_active)
            temporary.replace(active_path)
        if inventory_target is not None and previous_inventory is not None:
            temporary = inventory_target.with_name(f".{inventory_target.name}.{job_id}.rollback")
            temporary.write_bytes(previous_inventory)
            temporary.replace(inventory_target)
        version_path.unlink(missing_ok=True)
        shutil.rmtree(settings.data_root / manifest["relative_root"], ignore_errors=True)
        raise
    return {"dataset_id": dataset_id, "version": version, "dataset_version": version,
            "manifest_sha256": manifest["manifest_sha256"], "status": "PUBLISHED",
            "report_path": str(report_path.relative_to(settings.asset_root).as_posix()),
            "cleaning_report": str(report_path.relative_to(settings.asset_root).as_posix())}
