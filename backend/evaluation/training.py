"""Frozen, checkpoint-specific training declarations."""
import json
import os
from pathlib import Path
import re

from .run_inputs import RunInputError


def with_configured_training(package):
    """Attach operator declarations when freezing a new run."""
    filename = os.getenv("IVIF_TRAINING_DECLARATIONS")
    path = Path(filename) if filename else Path(__file__).resolve().parents[1] / "deployment" / "training-declarations.json"
    existing = package.get("training")
    # Explicit declarations attached by an algorithm owner take precedence.
    # System-generated unknown/untrained labels are only fallbacks and may be
    # upgraded by the operator's checkpoint-SHA binding.
    if not existing or existing.get("source") == "system" or existing.get("status") == "unknown":
        declarations = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        key = package.get("weight_sha256") or package["code_sha256"]
        if key in declarations:
            return package | {"training": training_declaration(declarations[key], package.get("weight_sha256"))}
    if not existing or existing.get("source") == "system":
        package_id = package.get("package")
        if isinstance(package_id, dict):
            package_id = package_id.get("package")
        if package_id == "pixel_average" and not package.get("weight_sha256"):
            declaration = {"schema_version": 1, "status": "untrained", "weight_sha256": None,
                           "source": "system", "datasets": []}
        else:
            declaration = {"schema_version": 1, "status": "unknown",
                           "weight_sha256": package.get("weight_sha256"),
                           "source": "system", "datasets": []}
        return package | {"training": declaration}
    return package


def training_declaration(value, digest):
    if not isinstance(value, dict) or value.get("status") not in {"declared", "untrained", "unknown"}:
        raise RunInputError("Specify a valid training declaration")
    status = value["status"]
    role = value.get("role")
    input_domain = value.get("input_domain")
    if role is not None and (not isinstance(role, str) or role not in {"fusion", "downstream_baseline", "preprocessor"}):
        raise RunInputError("Invalid model role in training declaration")
    if input_domain is not None and (not isinstance(input_domain, str)
                                     or input_domain not in {"source_pair", "fused_image"}):
        raise RunInputError("Invalid model input domain in training declaration")
    evaluation_profile = value.get("evaluation_profile", "standard")
    if evaluation_profile not in {"standard", "generalization"}:
        raise RunInputError("Invalid evaluation profile in training declaration")
    if role == "downstream_baseline" and input_domain != "fused_image":
        raise RunInputError("A downstream baseline must declare fused_image input")
    datasets = value.get("datasets", [])
    if not isinstance(datasets, list) or len(datasets) > 30 or bool(datasets) != (status == "declared"):
        raise RunInputError("Declare one or more training datasets for a trained checkpoint")
    if status == "untrained" and digest:
        raise RunInputError("A package with a checkpoint cannot be declared untrained")
    entries = []
    for row in datasets:
        if not isinstance(row, dict) or not isinstance(row.get("dataset_id"), str) or not re.fullmatch(
                r"[a-z0-9-]{1,60}", row["dataset_id"]):
            raise RunInputError("Invalid training dataset identifier")
        entry = {"dataset_id": row["dataset_id"]}
        for key in ("version", "split", "task", "parent_dataset"):
            field = row.get(key)
            if field is not None and (not isinstance(field, str) or not field.strip() or len(field) > 100):
                raise RunInputError(f"Invalid training {key}")
            entry[key] = field
        entries.append(entry)
    entries.sort(key=lambda row: tuple(value or "" for value in row.values()))
    return {"schema_version": 1, "status": status, "weight_sha256": digest,
            "source": "user", "role": role, "input_domain": input_domain,
            "evaluation_profile": evaluation_profile, "datasets": entries}


def training_facts(snapshot):
    labels = {
        "untrained": "无需训练",
        "unknown": "训练来源未知",
        "same_dataset_same_split": "训练集与测试集划分相同，可能有数据重叠",
        "same_dataset_split_unknown": "训练与测试来自同一数据集，划分待确认",
        "same_dataset_different_split": "同一数据集的不同划分",
        "different_dataset_generalization": "跨数据集泛化评测",
        "related_dataset_generalization": "相关数据集泛化评测",
    }

    def fact(model):
        declaration = model.get("training") or {"status": "unknown", "datasets": []}
        package = model.get("package")
        package_id = package.get("package") if isinstance(package, dict) else package
        if (declaration["status"] == "unknown" and not model.get("weight_sha256")
                and package_id == "pixel_average"):
            # Pixel average is a deterministic, parameter-free baseline. This
            # records a system fact rather than guessing training provenance.
            declaration = {"schema_version": 1, "status": "untrained", "weight_sha256": None,
                           "source": "system", "datasets": []}
        rows = declaration["datasets"]
        dataset = snapshot["dataset_id"]
        same = [row for row in rows if row["dataset_id"] == dataset]
        if declaration.get("evaluation_profile") == "generalization":
            category = "declared_generalization"
            relation = "generalization"
        elif declaration["status"] == "untrained":
            category = "untrained"
            relation = "untrained"
        elif declaration["status"] != "declared":
            category = "unknown"
            relation = "unknown"
        elif any(row.get("split") == snapshot["scope"] for row in same):
            category = "same_dataset_same_split"
            relation = "possible_overlap"
        elif same:
            known_splits = [row.get("split") for row in same]
            if any(split is None for split in known_splits):
                category = "same_dataset_split_unknown"
                relation = "same_domain"
            else:
                category = "same_dataset_different_split"
                relation = "same_source_degradation" if snapshot.get("condition") else "same_domain"
        elif any(row.get("parent_dataset") == dataset for row in rows):
            category = "related_dataset_generalization"
            relation = "related_source"
        elif rows:
            category = "different_dataset_generalization"
            relation = "different_declared_dataset"
        else:
            category = "unknown"
            relation = "unknown"
        return declaration | {"relation": relation, "category": category,
                              "category_label": ("泛化性方法（训练来源不作准入限制）"
                                                 if category == "declared_generalization" else labels[category]),
                              "possible_overlap": category in {
                                  "same_dataset_same_split", "same_dataset_split_unknown"}}

    downstream = snapshot.get("downstream")
    preprocessor = snapshot.get("preprocessor")
    return {"fusion": fact(snapshot["model"]),
            "downstream": fact(downstream["model"]) if downstream else None,
            "preprocessor": fact(preprocessor["model"]) if preprocessor else None}


def comparison_training_signature(snapshot, task):
    """Return provenance labels for reports; provenance never gates comparison."""
    facts = training_facts(snapshot)
    entries = [facts["fusion"]]
    if task and facts["downstream"]:
        entries.append(facts["downstream"])
    return [(item["category"], item["status"], item["datasets"], item.get("evaluation_profile", "standard"))
            for item in entries]
