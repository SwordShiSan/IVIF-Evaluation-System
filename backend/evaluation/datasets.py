"""Build deterministic, portable manifests from the local evaluation datasets."""

import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path, PurePosixPath

from .dataset_assets import AssetError, read_detection_label, read_image, read_segmentation_label
from .dataset_layouts import LAYOUTS, dataset_directory, index_directory, read_index
from .dataset_specs import DATASETS, DatasetSpec


SCHEMA_VERSION = 1
LABEL_SUFFIXES = {"yolo": ".txt", "mask": ".png"}


def _digest(document: dict) -> str:
    canonical = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _summarize(samples, metrics):
    eligible_counts = Counter(metric for sample in samples for metric in sample["eligible_metrics"])
    return {
        "planned_count": len(samples),
        "paired_count": sum(sample["paired"] for sample in samples),
        "annotated_count": sum(sample["label"] is not None for sample in samples),
        "eligible_counts": {metric: eligible_counts[metric] for metric in metrics},
    }


def _compare_scopes(scopes):
    if not {"val", "test"} <= scopes.keys():
        return None
    val = {sample["sample_id"]: sample for sample in scopes["val"]["samples"]}
    test = {sample["sample_id"]: sample for sample in scopes["test"]["samples"]}
    common = sorted(val.keys() & test.keys())
    different = {}
    for asset in ("infrared", "visible"):
        different[asset] = [
            key for key in common
            if val[key][asset] and test[key][asset]
            and val[key][asset]["sha256"] != test[key][asset]["sha256"]
        ]
    return {
        "common_count": len(common),
        "val_only": sorted(val.keys() - test.keys()),
        "test_only": sorted(test.keys() - val.keys()),
        "different_image_bytes": different,
    }


def build_manifest(data_root: Path, spec: DatasetSpec) -> tuple[dict, dict]:
    """Return a dataset manifest and its validation report without writing files."""
    metrics = spec.allowed_metrics
    scopes = {LAYOUTS[layout][0]: {"samples": []} for layout in spec.layouts}
    issues = []

    def issue(scope, condition, sample_id, asset, code, message, affected_metrics):
        issues.append({
            "dataset_id": spec.dataset_id, "scope": scope, "condition": condition,
            "sample_id": sample_id, "asset": asset, "code": code, "message": message,
            "affected_metrics": list(affected_metrics),
        })

    try:
        root = dataset_directory(data_root.resolve(), spec.relative_root)
    except (AssetError, OSError, RuntimeError) as error:
        issue(None, None, None, spec.relative_root, getattr(error, "code", "unreadable_directory"),
              "Cannot access the dataset root.", metrics)
    else:
        _validate_samples(root, spec, scopes, issue)

    summaries = {}
    for scope, contents in scopes.items():
        samples = contents["samples"]
        summary = _summarize(samples, metrics)
        groups = {}
        for sample in samples:
            if sample["condition"] is not None:
                groups.setdefault(sample["condition"], []).append(sample)
        if groups:
            summary["conditions"] = {
                condition: _summarize(group, metrics) for condition, group in groups.items()
            }
        contents.update(summary)
        summaries[scope] = summary

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": spec.dataset_id,
        "relative_root": spec.relative_root,
        "default_scope": "val" if "val" in scopes else "test",
        "protocol": {
            "allowed_metrics": list(metrics),
            "label_format": spec.label_format,
            "classes": list(spec.classes),
            "ignore_ids": list(spec.ignore_ids),
        },
        "scopes": scopes,
    }
    version = _digest(manifest)
    manifest["dataset_version"] = version

    def sample_key(scope, condition, sample_id):
        components = (spec.dataset_id, version, scope, condition, sample_id)
        return "/".join(component for component in components if component is not None)

    for scope, contents in scopes.items():
        for sample in contents["samples"]:
            sample["sample_key"] = sample_key(scope, sample["condition"], sample["sample_id"])
    for diagnostic in issues:
        diagnostic["sample_key"] = (
            sample_key(diagnostic["scope"], diagnostic["condition"], diagnostic["sample_id"])
            if diagnostic["sample_id"] is not None else None
        )
    manifest["manifest_sha256"] = _digest(manifest)
    report = {
        "dataset_version": version,
        "manifest_sha256": manifest["manifest_sha256"],
        "scopes": summaries,
        "scope_difference": _compare_scopes(scopes),
        "issues": issues,
    }
    return manifest, report


def _validate_samples(root, spec, scopes, issue):
    metrics = spec.allowed_metrics
    task_metric = spec.task_metric
    training_keys = (
        read_index(root, "train.txt", "train", issue, ())
        if "val" in spec.layouts else {}
    )
    labels = (
        index_directory(root, "labels", {LABEL_SUFFIXES[spec.label_format]},
                        None, None, issue, (task_metric,))
        if task_metric else {}
    )

    @lru_cache(maxsize=None)
    def image(path):
        return read_image(root, path)

    @lru_cache(maxsize=None)
    def label(path, size):
        arguments = {"image_size": size, "num_classes": len(spec.classes)}
        if spec.label_format == "yolo":
            return read_detection_label(root, path, **arguments)
        return read_segmentation_label(root, path, ignore_ids=spec.ignore_ids, **arguments)

    for layout in spec.layouts:
        _, read_layout = LAYOUTS[layout]
        for files in read_layout(root, issue, metrics, training_keys):
            def log(path, code, message, affected_metrics):
                issue(files.scope, files.condition, files.sample_id, path,
                      code, message, affected_metrics)

            infrared = _read_asset(image, files.infrared, log, metrics)
            visible = _read_asset(image, files.visible, log, metrics)
            paired = infrared is not None and visible is not None and not files.ambiguous
            if paired and _size(infrared) != _size(visible):
                log(files.infrared, "size_mismatch", "The IR and VIS image dimensions differ.", metrics)
                paired = False

            annotation = None
            if task_metric:
                paths = labels.get(files.sample_id.casefold(), [])
                if len(paths) > 1:
                    log("labels", "duplicate_key", f"Multiple label files: {', '.join(paths)}.",
                        (task_metric,))
                elif not paths:
                    suffix = LABEL_SUFFIXES[spec.label_format]
                    log(f"labels/{files.sample_id}{suffix}", "missing_file",
                        "The sample has no label file.", (task_metric,))
                elif PurePosixPath(paths[0]).stem != files.sample_id:
                    log(paths[0], "case_mismatch", "The label stem case differs from the sample ID.",
                        (task_metric,))
                elif visible:
                    annotation = _read_asset(label, paths[0], log, (task_metric,), _size(visible))

            eligible = [
                metric for metric in metrics if paired and not files.training_overlap
                and (metric != task_metric or annotation is not None)
            ]
            scopes[files.scope]["samples"].append({
                "sample_id": files.sample_id,
                "condition": files.condition,
                "original_name": files.original_name,
                "infrared": infrared,
                "visible": visible,
                "label": annotation,
                "paired": paired,
                "eligible_metrics": eligible,
            })


def _size(asset):
    return asset["width"], asset["height"]


def _read_asset(reader, path, issue, metrics, *args):
    if path is None:
        return None
    try:
        return reader(path, *args)
    except AssetError as error:
        issue(path, error.code, str(error), metrics)
        return None


def _write_json(path, document):
    # Publish each file atomically, with the catalog report written last.
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def write_catalog(data_root: Path, output: Path, specs=DATASETS) -> dict:
    """Export one JSON per dataset and a report with matching manifest digests."""
    data_root = data_root.resolve(strict=True)
    output = output.resolve()
    if not data_root.is_dir():
        raise ValueError("The data root must be a directory.")
    if output.is_relative_to(data_root):
        raise ValueError("The output directory must be outside the input data root.")
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema_version": SCHEMA_VERSION, "datasets": {}}
    for spec in specs:
        manifest, validation = build_manifest(data_root, spec)
        filename = f"{spec.dataset_id}.json"
        _write_json(output / filename, manifest)
        report["datasets"][spec.dataset_id] = {"manifest": filename, **validation}
    _write_json(output / "validation-report.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args(argv)
    try:
        report = write_catalog(arguments.data_root, arguments.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for dataset_id, dataset in report["datasets"].items():
        counts = ", ".join(
            f"{scope}={summary['paired_count']}/{summary['planned_count']}"
            for scope, summary in dataset["scopes"].items()
        )
        print(f"{dataset_id}: {counts} ({len(dataset['issues'])} issues)")


if __name__ == "__main__":
    main()
