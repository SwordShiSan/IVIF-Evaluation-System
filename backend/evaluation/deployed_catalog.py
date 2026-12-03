"""Restrict a deployment to samples staged from verified runs."""

import argparse
from collections import defaultdict
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from .auxiliary_assets import attach_auxiliary_inputs, load_auxiliary_manifest, stage_auxiliary_input
from .datasets import _summarize
from .run_inputs import RunInputError, Settings, checked_path, load_manifest, select_samples, stage_asset, stage_sample


def deployed_catalog(manifest):
    path = os.getenv("IVIF_DEPLOYED_SAMPLES")
    if not path:
        return manifest
    inventory = json.loads(Path(path).read_bytes())
    record = inventory.get(manifest["dataset_id"])
    if not record or record["manifest_sha256"] != manifest["manifest_sha256"]:
        raise RunInputError("No deployed inventory matches the dataset manifest")
    keys = set(record["sample_keys"])
    scopes = {}
    metrics = manifest["protocol"]["allowed_metrics"]
    if manifest["dataset_id"] == "llvip":
        metrics = [metric for metric in metrics if metric != "detection"]
    for scope, data in manifest["scopes"].items():
        samples = [sample for sample in data["samples"] if sample["sample_key"] in keys]
        if not samples:
            continue
        if manifest["dataset_id"] == "llvip":
            samples = [dict(sample, eligible_metrics=[metric for metric in sample["eligible_metrics"]
                                                      if metric in metrics]) for sample in samples]
        summary = _summarize(samples, metrics)
        groups = defaultdict(list)
        for sample in samples:
            if sample["condition"] is not None:
                groups[sample["condition"]].append(sample)
        if groups:
            summary["conditions"] = {condition: _summarize(group, metrics) for condition, group in groups.items()}
        scopes[scope] = dict(summary, samples=samples)
    known = {sample["sample_key"] for data in scopes.values() for sample in data["samples"]}
    if not known or known != keys:
        raise RunInputError("Deployed sample keys do not match the dataset manifest")
    default = manifest["default_scope"]
    protocol = dict(manifest["protocol"], allowed_metrics=metrics)
    return dict(manifest, protocol=protocol, scopes=scopes,
                default_scope=default if default in scopes else next(iter(scopes)),
                deployed_only=True)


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
            manifests[dataset] = load_manifest(settings, dataset)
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
                if dataset not in auxiliary:
                    auxiliary[dataset] = load_auxiliary_manifest(settings.auxiliary_root, manifest)
                aux = auxiliary[dataset]
                if aux["manifest_sha256"] != config["auxiliary_manifest_sha256"]:
                    raise RunInputError(f"SAM digest changed for {dataset}")
                for name, asset in attach_auxiliary_inputs(aux, sample, ("vis_sam", "inf_sam")).items():
                    stage_auxiliary_input(settings.auxiliary_root, name, asset)
    if not inventory:
        raise RunInputError("No successful runs were found for the deployment")
    for entry in inventory.values():
        entry["sample_keys"] = sorted(entry["sample_keys"])
    return inventory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    document = build_inventory(Settings.from_env(), args.state)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2)
        stream.write("\n")
