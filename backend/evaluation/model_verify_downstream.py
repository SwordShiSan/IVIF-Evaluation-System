"""Replay downstream reference inference and validate the published results."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .model_runner import DOWNSTREAM_ARTIFACTS, INFERENCE_TIMEOUT, _bind, _docker_run, _weight_path
from .run_inputs import Settings, checked_path, file_digest, stage_asset, verify_package
from .run_store import RunStore, published_run_directory, runs


REFERENCE = Path(__file__).resolve().parents[1] / "scripts/stage4_reference_container.py"


def replay(settings, run_id):
    record = RunStore(settings.state_root / "runs.sqlite3").get(runs, run_id)
    if record is None:
        raise ValueError(f"Unknown run: {run_id}")
    published = published_run_directory(settings.state_root, record)
    config = json.loads((published / "config.json").read_bytes())
    artifacts = json.loads((published / "artifacts.json").read_bytes())
    downstream = config["downstream"]
    model, weight = verify_package(settings, downstream["model"])
    task = downstream["model"]["kind"]
    kind = DOWNSTREAM_ARTIFACTS[task]
    expected = json.loads((published / "task-results.json").read_bytes())[task]
    with TemporaryDirectory(prefix="ivif-reference-", dir=settings.state_root) as folder:
        root = Path(folder)
        source = root / "inputs"
        result = root / "outputs"
        result.mkdir()
        for name in ("images", "labels", "predictions"):
            (source / name).mkdir(parents=True)
        (source / "config.json").write_text(json.dumps(config), encoding="utf-8")
        for index, sample in enumerate(config["samples"]):
            sample_artifacts = artifacts[sample["sample_key"]]["artifacts"]
            for directory, key in (("images", "fused_image"), ("predictions", kind)):
                asset = sample_artifacts[key]
                original = checked_path(published, asset["path"])
                if file_digest(original) != asset["sha256"]:
                    raise ValueError(f"Published {key} digest differs for {sample['sample_key']}")
                shutil.copyfile(original, source / directory / f"{index:06d}{original.suffix}")
            verified_labels = root / "verified-labels"
            stage_asset(settings.data_root, sample, "label", verified_labels)
            label = verified_labels / sample["label"]["path"]
            label.rename(source / "labels" / f"{index:06d}{label.suffix}")
        mounts = [_bind(model, "/ivif/model"), _bind(weight, _weight_path(weight)),
                  _bind(REFERENCE, "/ivif/reference.py"), _bind(source, "/ivif/reference"),
                  _bind(result, "/ivif/result", writable=True)]
        _docker_run(downstream["image"], config["device"], ["-B", "/ivif/reference.py"],
                    mounts, INFERENCE_TIMEOUT)
        reference = json.loads((result / "reference.json").read_bytes())
    return compare(run_id, config["dataset_id"], task, expected, reference)


def compare(run_id, dataset, task, expected, reference):
    if task == "segmentation":
        if any(reference["pixel_differences"]) or reference["confusion_matrix"] != expected["confusion_matrix"]:
            raise ValueError("SegFormer reference mask or confusion matrix differs")
        differences = [abs(reference["miou"] - expected["miou"])]
        differences.extend(abs(row["iou"] - iou) for row, iou in
                           zip(expected["class_rows"], reference["class_iou"]) if iou is not None)
    else:
        differences = [reference["max_box_or_confidence_difference"]]
        differences.extend(abs(reference[metric] - expected[metric]) for metric in ("map50", "map50_95"))
        for status in ("tp", "fp", "fn"):
            if sum(row[status] for row in reference["match_counts"]) != sum(
                    row[status] for row in expected["class_rows"]):
                raise ValueError(f"YOLO {status} count differs at IoU 0.50")
        for row in expected["class_rows"]:
            ap = reference["class_ap"].get(str(row["class_id"]))
            if ap is not None:
                differences.extend((abs(ap[0] - row["ap50"]), abs(sum(ap) / len(ap) - row["ap50_95"])))
    if max(differences) > 1e-6:
        raise ValueError(f"Reference differs for {dataset}: {differences}")
    return {"run_id": run_id, "dataset": dataset, "reference": reference,
            "maximum_difference": max(differences)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", nargs="+")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    settings = Settings.from_env()
    results = [replay(settings, run_id) for run_id in args.run_id]
    args.report.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for result in results:
        print(result["dataset"], result["run_id"], result["maximum_difference"], flush=True)


if __name__ == "__main__":
    main()
