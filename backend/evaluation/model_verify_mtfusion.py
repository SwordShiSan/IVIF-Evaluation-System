"""Compare a published native run with the supplied MTFusion eval.py functions."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops

from .model_runner import RunnerError, _bind, _docker_run, _entry_mounts, INFERENCE_TIMEOUT
from .model_stage_mtfusion import TEMPLATE, replace_once, stage
from .run_inputs import checked_path, directory_digest, file_digest


REFERENCE_SOURCES = (
    "dataloader/RGBXDataset.py", "dataloader/__init__.py", "utils/post_prob.py",
    "utils/count_metric.py", "utils/coco_eval.py", "utils/misc.py", "utils/metric.py",
    "utils/visualize.py", "utils/yolo_eval.py",
)


def stage_reference(source, package, code_sha256, registered_package=None):
    if registered_package is None:
        stage(source, package)
    else:
        shutil.copytree(registered_package, package, symlinks=True)
    if code_sha256 and directory_digest(package) != code_sha256:
        raise ValueError("Staged MTFusion package differs from the frozen run.")
    for relative in REFERENCE_SOURCES:
        target = package / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    script = (source / "eval.py").read_text(encoding="utf-8")
    script = replace_once(
        script, "state_dict = torch.load(model_file)",
        'state_dict = torch.load(model_file, map_location="cpu", weights_only=True, mmap=True)',
    )
    script = replace_once(
        script, "YoloPostProcess(nc=args.detect_num_classes)",
        "YoloPostProcess(nc=args.detect_num_classes, device=args.device)",
    )
    script = script.replace("/nas/lailihao103/projects/MTFusion/data/text/", "/ivif/model/data/text/")
    script = script.replace(".cuda(non_blocking=True)", ".to(args.device, non_blocking=True)")
    script = script.replace("num_workers=4,", "num_workers=0,")
    script = script.replace(" = random.choice(task_", " = record_choice(task_")
    (package / "original_eval.py").write_text(script, encoding="utf-8")
    shutil.copyfile(TEMPLATE / "reference_adapter.py", package / "reference_adapter.py")


def stage_inputs(samples, target, data_root, auxiliary_root):
    names = []
    for sample in samples:
        filename = Path(sample["visible"]["path"]).name
        names.append(filename)
        paths = (("vis", "visible"), ("inf", "infrared"), ("vis_sam", "vis_sam"),
                 ("inf_sam", "inf_sam"), ("labels", "label"))
        for folder, key in paths:
            asset = sample[key]
            root = auxiliary_root if key.endswith("_sam") else data_root
            source = checked_path(root, asset["path"])
            if file_digest(source) != asset["sha256"]:
                raise ValueError(f"Reference input digest changed: {asset['path']}")
            destination = target / folder / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    (target / "val.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    return [{"filename": name, "sample_key": sample["sample_key"]}
            for name, sample in zip(names, samples, strict=True)]


def _pixels_difference(first, second):
    with Image.open(first) as actual, Image.open(second) as expected:
        difference = ImageChops.difference(actual, expected).getextrema()
        channels = (difference,) if isinstance(difference[0], int) else difference
        return max(high for _, high in channels)


def compare(run, reference_root, reference):
    published = json.loads((run / "artifacts.json").read_bytes())
    checks = []
    for original in reference:
        key = original["sample_key"]
        actual = published[key]
        checks.append({"sample_key": key, "artifacts": {},
                       "prompts_match": all(actual["metadata"][key] == value
                                            for key, value in original["metadata"].items())})
        for artifact, relative in original["artifacts"].items():
            baseline = checked_path(reference_root, relative)
            expected = actual["artifacts"][artifact]
            path = checked_path(run, expected["path"])
            if file_digest(path) != expected["sha256"]:
                raise ValueError(f"Published artifact digest changed: {expected['path']}")
            if artifact == "detections":
                xs, ys = json.loads(path.read_bytes()), json.loads(baseline.read_bytes())
                classes_match = [x["class_id"] for x in xs] == [y["class_id"] for y in ys]
                delta = max(
                    (abs(a - b) for x, y in zip(xs, ys)
                     for a, b in zip([*x["xyxy"], x["score"]], [*y["xyxy"], y["score"]], strict=True)),
                    default=0,
                ) if len(xs) == len(ys) else None
                diff = {"classes_match": classes_match, "max_coordinate_or_score_difference": delta,
                        "prediction_count": len(xs), "reference_count": len(ys)}
            else:
                diff = {"max_pixel_difference": _pixels_difference(path, baseline)}
            checks[-1]["artifacts"][artifact] = diff
    return checks


def verify(args):
    snapshot = json.loads((args.actual_run / "config.json").read_bytes())
    digest = file_digest(args.weight)
    if digest != snapshot["model"]["weight_sha256"]:
        raise ValueError("Supplied checkpoint differs from the frozen run.")
    with TemporaryDirectory(prefix="verify-mtfusion-", dir=args.actual_run.parent) as folder:
        root = Path(folder)
        package, inputs, result = root / "package", root / "input", root / "result"
        stage_reference(args.source, package, snapshot["model"]["code_sha256"], args.model_package)
        result.mkdir()
        context = snapshot["context"]
        dataset_name = {"m3fd-detection": "M3FD", "fmb-segmentation": "FMB"}[context["id"]]
        samples = stage_inputs(snapshot["samples"], inputs / dataset_name,
                               args.data_root, args.auxiliary_root)
        device = snapshot["device"]
        request = {
            "samples": samples, "context": context, "device": device, "seed": snapshot["seed"],
            "weight_path": "/ivif/checkpoint", "weight_sha256": digest,
            "data_root": f"/ivif/input/{dataset_name}", "output_dir": "/ivif/result",
        }
        request_file = root / "request.json"
        request_file.write_text(json.dumps(request), encoding="utf-8")
        entry = "reference_adapter.py"
        mounts = _entry_mounts(package, entry, result)
        mounts.extend([_bind(inputs, "/ivif/input"), _bind(request_file, "/ivif/request.json"),
                       _bind(args.weight, "/ivif/checkpoint")])
        _docker_run(snapshot["image"], device, ["-B", "/ivif/bootstrap.py", "infer", entry],
                    mounts, INFERENCE_TIMEOUT)
        original = json.loads((result / "response.json").read_bytes())["samples"]
        return {"device": device, "image": snapshot["image"], "seed": request["seed"],
                "checkpoint_sha256": digest, "original_eval_sha256": file_digest(args.source / "eval.py"),
                "results": compare(args.actual_run, result, original),
                "reference_metrics": json.loads((result / "reference-metrics.json").read_bytes())}


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("actual-run", "source", "data-root", "auxiliary-root", "weight"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--model-package", type=Path, help="Original registered package for an older run")
    args = parser.parse_args()
    try:
        report = verify(args)
    except (OSError, KeyError, ValueError, RunnerError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    for row in report["results"]:
        if not row["prompts_match"]:
            raise SystemExit(1)
        for diff in row["artifacts"].values():
            if (diff.get("max_pixel_difference", 0) != 0 or not diff.get("classes_match", True)
                    or diff.get("max_coordinate_or_score_difference", 0) != 0):
                raise SystemExit(1)


if __name__ == "__main__":
    main()
