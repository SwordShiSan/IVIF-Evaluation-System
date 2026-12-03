"""Compare AdaFusion adapter output with the original test.py pipeline."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops

from .dataset_assets import resolve_asset
from .datasets import _digest
from .hashing import file_digest
from .model_runner import RunnerError, infer_model, resolve_runtime_image, sample_seed
from .model_stage_adafusion import stage
from .run_inputs import checked_path, directory_digest


def verify(args):
    catalog = json.loads(args.manifest.read_text(encoding="utf-8"))
    catalog_digest = catalog.pop("manifest_sha256")
    if _digest(catalog) != catalog_digest:
        raise ValueError("The sample manifest no longer matches its frozen digest.")
    scope = args.scope or catalog["default_scope"]
    requested_ids = set(args.samples)
    selected = [
        sample for sample in catalog["scopes"][scope]["samples"]
        if sample["sample_id"] in requested_ids and sample["condition"] == args.condition
    ]
    if len(selected) != len(requested_ids):
        raise ValueError("The requested sample IDs must exist uniquely in this scope and condition.")
    dataset = checked_path(args.data_root, catalog["relative_root"], directory=True)
    image = resolve_runtime_image(args.image)
    with args.weight.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    seed = 0
    published = None
    snapshot = None
    if args.actual_run:
        snapshot = json.loads((args.actual_run / "config.json").read_text(encoding="utf-8"))
        if (snapshot["image"], snapshot["device"], snapshot["model"]["weight_sha256"]) != (
                image, args.device, digest):
            raise ValueError("The published run uses a different image, device, or checkpoint.")
        if (snapshot["manifest_sha256"], snapshot["scope"], snapshot["condition"]) != (
                catalog_digest, scope, args.condition):
            raise ValueError("The published run uses a different manifest, scope, or condition.")
        seed = snapshot["seed"]
        published = json.loads((args.actual_run / "artifacts.json").read_text(encoding="utf-8"))
    with TemporaryDirectory(prefix="ivif-reference-") as folder:
        work = Path(folder)
        package = work / "adafusion"
        staged_inputs = work / "input"
        staged_inputs.mkdir()
        stage(args.source, package)
        if snapshot and directory_digest(package) != snapshot["model"]["code_sha256"]:
            raise ValueError("The staged AdaFusion package differs from the published run's source.")
        shutil.copyfile(args.source / "test.py", package / "original_test.py")
        reference_template = Path(__file__).resolve().parents[1] / "examples/model_packages/adafusion/reference_adapter.py"
        shutil.copyfile(reference_template, package / "reference_adapter.py")
        request = {"device": args.device, "seed": seed, "artifacts": ["fused_image"],
                   "weight_sha256": digest, "samples": []}
        for sample in selected:
            frozen = {"sample_key": sample["sample_key"], "condition": sample["condition"]}
            for modality in ("infrared", "visible"):
                relative = sample[modality]["path"]
                target = staged_inputs / relative
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(resolve_asset(dataset, relative), target)
                frozen[modality] = sample[modality]
            request["samples"].append(frozen)

        outputs = {}
        entries = ("reference_adapter.py", "adapter.py") if published is None else ("reference_adapter.py",)
        for name in entries:
            destination = work / Path(name).stem
            result = infer_model(package, name, image, staged_inputs, args.weight, destination, request)
            if any("error" in item for item in result["samples"]):
                raise RunnerError(str(result["samples"]))
            outputs[name] = [destination / item["artifacts"]["fused_image"] for item in result["samples"]]

        if published is not None:
            outputs["adapter.py"] = []
            for sample in selected:
                artifact = published[sample["sample_key"]]["artifacts"]["fused_image"]
                path = resolve_asset(args.actual_run, artifact["path"])
                with path.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != artifact["sha256"]:
                        raise ValueError("The published run's image no longer matches its recorded digest.")
                outputs["adapter.py"].append(path)

        checks = []
        for sample, adapter, reference in zip(selected, outputs["adapter.py"], outputs["reference_adapter.py"], strict=True):
            with Image.open(adapter) as actual, Image.open(reference) as expected:
                difference = ImageChops.difference(actual.convert("RGB"), expected.convert("RGB"))
                error = max(maximum for _, maximum in difference.getextrema())
            key = sample["sample_key"]
            checks.append({"sample_key": key, "seed": sample_seed(seed, key), "max_pixel_difference": error})
        return {"device": args.device, "image": image, "results": checks}


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("manifest", "data-root", "source", "weight"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--scope")
    parser.add_argument("--condition")
    parser.add_argument("--sample", dest="samples", action="append", required=True)
    parser.add_argument("--image", default="ivif-evaluation-runtime:cpu")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--actual-run", type=Path, help="Compare the reference output to a published run")
    parser.add_argument("--max-pixel-difference", type=int, default=0,
                        help="Allowed difference for any 8-bit RGB channel (default: exact)")
    args = parser.parse_args()
    if not 0 <= args.max_pixel_difference <= 255:
        parser.error("--max-pixel-difference must be between 0 and 255")
    try:
        report = verify(args)
    except (OSError, KeyError, ValueError, RunnerError) as error:
        parser.error(str(error))
    report["max_pixel_difference_allowed"] = args.max_pixel_difference
    print(json.dumps(report, ensure_ascii=True, indent=2))
    if any(item["max_pixel_difference"] > args.max_pixel_difference for item in report["results"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
