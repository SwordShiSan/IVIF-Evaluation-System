"""Restrict a deployment to samples staged from verified runs."""

import argparse
from collections import defaultdict
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from .auxiliary_assets import attach_auxiliary_inputs, load_auxiliary_manifest, load_input_auxiliary_manifest, stage_auxiliary_input
from .datasets import _summarize
from .run_inputs import RunInputError, Settings, checked_path, load_manifest, select_samples, stage_asset, stage_sample


TASK_POLICIES = {"llvip": ("fusion", "iqa")}


def _apply_task_policy(manifest):
    allowed = TASK_POLICIES.get(manifest["dataset_id"], tuple(manifest["protocol"]["allowed_metrics"]))
    metrics = [metric for metric in manifest["protocol"]["allowed_metrics"] if metric in allowed]
    if metrics == manifest["protocol"]["allowed_metrics"]:
        return manifest

    scopes = {}
    for scope, data in manifest["scopes"].items():
        samples = [dict(sample, eligible_metrics=[metric for metric in sample["eligible_metrics"]
                                                  if metric in metrics])
                   for sample in data["samples"]]
        summary = _summarize(samples, metrics)
        groups = defaultdict(list)
        for sample in samples:
            if sample["condition"] is not None:
                groups[sample["condition"]].append(sample)
        if groups:
            summary["conditions"] = {condition: _summarize(group, metrics)
                                     for condition, group in groups.items()}
        scopes[scope] = dict(summary, samples=samples)
    return dict(manifest, protocol=dict(manifest["protocol"], allowed_metrics=metrics), scopes=scopes)


def deployed_catalog(manifest):
    manifest = _apply_task_policy(manifest)
    path = os.getenv("IVIF_DEPLOYED_SAMPLES")
    if not path:
        return manifest
    inventory = json.loads(Path(path).read_bytes())
    record = inventory.get(manifest["dataset_id"])
    if not record or record["manifest_sha256"] != manifest["manifest_sha256"]:
        raise RunInputError("No deployed inventory matches the dataset manifest")
    keys = set(record.get("sample_keys", []))
    if not keys or len(keys) != len(record.get("sample_keys", [])):
        raise RunInputError("Deployed sample keys are missing or duplicated")
    scope_inventory = record.get("scopes", {})
    scopes = {}
    metrics = manifest["protocol"]["allowed_metrics"]
    for scope, data in manifest["scopes"].items():
        samples = [sample for sample in data["samples"] if sample["sample_key"] in keys]
        if not samples:
            continue
        declaration = scope_inventory.get(scope)
        if declaration is not None:
            declared_keys = set(declaration.get("sample_keys", []))
            if declared_keys != {sample["sample_key"] for sample in samples}:
                raise RunInputError(f"Deployed scope keys do not match the dataset manifest: {scope}")
            expected_count = len(data["samples"])
            scope_complete = len(samples) == expected_count
            if (declaration.get("deployed_count") != len(samples)
                    or declaration.get("expected_count") != expected_count
                    or declaration.get("complete") is not scope_complete):
                raise RunInputError(f"Deployed scope count is invalid: {scope}")
        summary = _summarize(samples, metrics)
        summary["deployed_count"] = len(samples)
        summary["deployment_complete"] = bool(declaration and len(samples) == len(data["samples"]))
        groups = defaultdict(list)
        for sample in samples:
            if sample["condition"] is not None:
                groups[sample["condition"]].append(sample)
        if groups:
            summary["conditions"] = {}
            condition_inventory = (declaration or {}).get("conditions")
            if declaration is not None and set(condition_inventory or {}) != set(data["conditions"]):
                raise RunInputError(f"Deployed condition keys do not match the dataset manifest: {scope}")
            for condition, group in groups.items():
                condition_summary = _summarize(group, metrics)
                condition_declaration = (condition_inventory or {}).get(condition)
                # Catalog condition entries are metric summaries, not sample rows.
                # Derive the expected denominator from the canonical scope samples.
                expected_count = sum(sample["condition"] == condition for sample in data["samples"])
                condition_complete = len(group) == expected_count
                if condition_declaration is not None:
                    condition_keys = {sample["sample_key"] for sample in group}
                    if (set(condition_declaration.get("sample_keys", [])) != condition_keys
                            or condition_declaration.get("deployed_count") != len(group)
                            or condition_declaration.get("expected_count") != expected_count
                            or condition_declaration.get("complete") is not condition_complete):
                        raise RunInputError(f"Deployed condition is invalid: {scope}/{condition}")
                condition_summary["deployed_count"] = len(group)
                condition_summary["deployment_complete"] = bool(condition_declaration and condition_complete)
                summary["conditions"][condition] = condition_summary
        scopes[scope] = dict(summary, samples=samples)
    known = {sample["sample_key"] for data in scopes.values() for sample in data["samples"]}
    if not known or known != keys:
        raise RunInputError("Deployed sample keys do not match the dataset manifest")
    default = manifest["default_scope"]
    protocol = dict(manifest["protocol"], allowed_metrics=metrics)
    return dict(manifest, protocol=protocol, scopes=scopes,
                default_scope=default if default in scopes else next(iter(scopes)),
                deployed_only=True)


def build_full_inventory(settings):
    """Verify every manifest sample and declared native-task input before publication."""
    from .asset_catalog import published_dataset_ids
    from .run_store import RunStore

    store = RunStore(settings.state_root / "runs.sqlite3")
    inventory = {"schema_version": 2}
    auxiliary = {}
    for dataset_id in published_dataset_ids(settings, store):
        manifest = load_manifest(settings, dataset_id)
        entry = {
            "manifest_sha256": manifest["manifest_sha256"],
            "sample_keys": [],
            "scopes": {},
            "asset_kinds": ["infrared", "visible"],
        }
        if manifest["protocol"]["label_format"]:
            entry["asset_kinds"].append("label")
        if dataset_id in ("m3fd", "fmb"):
            if settings.auxiliary_root is None:
                raise RunInputError(f"IVIF_AUX_ROOT is required for native {dataset_id} evaluation")
            auxiliary[dataset_id] = load_auxiliary_manifest(settings.auxiliary_root, manifest)
            entry["asset_kinds"].extend(("vis_sam", "inf_sam"))

        for scope, contents in manifest["scopes"].items():
            scope_keys = []
            condition_keys = defaultdict(list)
            for raw in contents["samples"]:
                try:
                    sample, = select_samples(manifest, scope, raw["condition"], [raw["sample_id"]])
                    if sample["sample_key"] != raw["sample_key"] or not raw["paired"]:
                        raise RunInputError("Catalog identity or paired-image state is invalid")
                    stage_sample(settings.data_root, sample)
                    if raw.get("label"):
                        stage_asset(settings.data_root, sample, "label")
                    if dataset_id in ("m3fd", "fmb"):
                        names = attach_auxiliary_inputs(
                            auxiliary[dataset_id], sample, ("vis_sam", "inf_sam")
                        )
                        for name, asset in names.items():
                            stage_auxiliary_input(settings.auxiliary_root, name, asset)
                except (KeyError, OSError, ValueError) as error:
                    raise RunInputError(
                        f"Incomplete asset {dataset_id}/{scope}/{raw.get('condition')}/"
                        f"{raw.get('sample_id')}: {error}"
                    ) from error
                scope_keys.append(raw["sample_key"])
                if raw["condition"] is not None:
                    condition_keys[raw["condition"]].append(raw["sample_key"])

            if len(scope_keys) != len(set(scope_keys)):
                raise RunInputError(f"Duplicate sample keys in {dataset_id}/{scope}")
            entry["sample_keys"].extend(scope_keys)
            scope_record = {
                "sample_keys": scope_keys,
                "expected_count": len(contents["samples"]),
                "deployed_count": len(scope_keys),
                "complete": len(scope_keys) == len(contents["samples"]),
            }
            if condition_keys:
                scope_record["conditions"] = {
                    condition: {
                        "sample_keys": keys,
                        # Catalog condition summaries contain metric counts, not sample rows.
                        # Build this count from the verified samples traversed above.
                        "expected_count": len(keys),
                        "deployed_count": len(keys),
                        "complete": True,
                    }
                    for condition, keys in condition_keys.items()
                }
            entry["scopes"][scope] = scope_record
        if len(entry["sample_keys"]) != len(set(entry["sample_keys"])):
            raise RunInputError(f"Duplicate sample keys across scopes in {dataset_id}")
        entry["sample_keys"].sort()
        inventory[dataset_id] = entry
    return inventory


def check_submission(manifest, snapshot):
    available = deployed_catalog(manifest)
    if not available.get("deployed_only"):
        return
    scope = available["scopes"].get(snapshot["scope"], {})
    keys = {sample["sample_key"] for sample in scope.get("samples", [])}
    if any(sample["sample_key"] not in keys for sample in snapshot["samples"]):
        raise RunInputError("A previewed sample is no longer deployed")


def build_inventory(settings, state):
    inventory = {}
    manifests = {}
    auxiliary = {}
    with closing(sqlite3.connect((state / "runs.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        results = db.execute("SELECT result FROM runs WHERE status = 'SUCCEEDED'").fetchall()
    for (result,) in results:
        directory = checked_path(state, json.loads(result)["output_directory"], directory=True)
        config = json.loads((directory / "config.json").read_bytes())
        dataset = config["dataset_id"]
        if dataset not in manifests:
            manifests[dataset] = load_manifest(settings, dataset, config.get("dataset_version"))
        manifest = manifests[dataset]
        if manifest["manifest_sha256"] != config["manifest_sha256"]:
            raise RunInputError(f"Run and catalog digest differ for {dataset}")
        entry = inventory.setdefault(dataset, dict(manifest_sha256=manifest["manifest_sha256"], sample_keys=set()))
        for frozen in config["samples"]:
            sample, = select_samples(manifest, config["scope"], frozen["condition"], [frozen["sample_id"]])
            if sample["sample_key"] != frozen["sample_key"]:
                raise RunInputError(f"Sample identity changed: {frozen['sample_key']}")
            if sample["sample_key"] not in entry["sample_keys"]:
                stage_sample(settings.data_root, sample)
                if dataset != "llvip" and sample["label"] and sample["label"].get("path"):
                    stage_asset(settings.data_root, sample, "label")
                entry["sample_keys"].add(sample["sample_key"])
            if config.get("auxiliary_manifest_sha256"):
                names = tuple(name for name in ("vis_sam", "inf_sam", "segmif_mask") if name in frozen)
                if dataset not in auxiliary:
                    auxiliary[dataset] = load_input_auxiliary_manifest(
                        settings.auxiliary_root, manifest, names, settings.segmif_auxiliary_root)
                aux = auxiliary[dataset]
                if aux["manifest_sha256"] != config["auxiliary_manifest_sha256"]:
                    raise RunInputError(f"SAM digest changed for {dataset}")
                for name, asset in attach_auxiliary_inputs(aux, sample, names).items():
                    stage_auxiliary_input(settings.auxiliary_for(name), name, asset)
    if not inventory:
        raise RunInputError("No successful runs were found for the deployment")
    for entry in inventory.values():
        entry["sample_keys"] = sorted(entry["sample_keys"])
    return inventory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--all-catalog-samples", action="store_true",
                        help="Build and verify an inventory from every dataset catalog sample")
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.all_catalog_samples:
        document = build_full_inventory(settings)
        output = args.output
    else:
        document = build_inventory(settings, args.state)
        output = args.output
    with output.open("x", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2)
        stream.write("\n")
