"""Frozen, checkpoint-specific training declarations."""
import json
import os
from pathlib import Path
import re

from .run_inputs import RunInputError


def with_configured_training(package):
    """Attach operator declarations when freezing a new run."""
    filename = os.getenv("IVIF_TRAINING_DECLARATIONS")
    if filename and not package.get("training"):
        declarations = json.loads(Path(filename).read_text(encoding="utf-8"))
        key = package.get("weight_sha256") or package["code_sha256"]
        if key in declarations:
            return package | {"training": training_declaration(declarations[key], package.get("weight_sha256"))}
    return package


def training_declaration(value, digest):
    if not isinstance(value, dict) or value.get("status") not in {"declared", "untrained", "unknown"}:
        raise RunInputError("Specify a valid training declaration")
    status = value["status"]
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
            "source": "user", "datasets": entries}


def training_facts(snapshot):
    def fact(model):
        declaration = model.get("training") or {"status": "unknown", "datasets": []}
        rows = declaration["datasets"]
        dataset = snapshot["dataset_id"]
        same = [row for row in rows if row["dataset_id"] == dataset]
        if any(not row.get("split") or row["split"] == snapshot["scope"] for row in same):
            relation = "possible_overlap"
        elif same and snapshot.get("condition"):
            relation = "same_source_degradation"
        elif same:
            relation = "same_domain"
        elif any(row.get("parent_dataset") == dataset for row in rows):
            relation = "related_source"
        elif rows:
            relation = "different_declared_dataset"
        else:
            relation = declaration["status"]
        return declaration | {"relation": relation}

    downstream = snapshot.get("downstream")
    return {"fusion": fact(snapshot["model"]),
            "downstream": fact(downstream["model"]) if downstream else None}


def comparison_training_signature(snapshot, task):
    facts = training_facts(snapshot)
    entries = [facts["fusion"]]
    if task and facts["downstream"]:
        entries.append(facts["downstream"])
    if any(item["relation"] in {"unknown", "possible_overlap"} for item in entries):
        raise RunInputError("训练来源待核实或训练与评测范围可能重叠")
    return [(item["status"], item["datasets"]) for item in entries]
