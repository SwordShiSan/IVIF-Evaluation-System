"""Compare a persisted MMIF-EMMA run against an isolated author-path replay."""

import argparse
import json
from pathlib import Path, PurePosixPath

from PIL import Image, ImageChops

from evaluation.model_runner import _bind, _bubblewrap_run
from evaluation.run_inputs import Settings, file_digest


REFERENCE_SCRIPT = Path(__file__).resolve().parents[1] / "examples/model_packages/emma/reference.py"


def _input_path(value):
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Input paths must be safe paths relative to the configured data root")
    return "/ivif/input/" + path.as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-report", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--weight", type=Path, required=True)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--infrared-path", required=True)
    parser.add_argument("--visible-path", required=True)
    parser.add_argument("--device", default="cuda:3")
    parser.add_argument("--reference-output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    run_report = json.loads(args.run_report.read_text(encoding="utf-8"))
    matching = [item for item in run_report["fused_images"]
                if item["sample_key"].endswith("/" + args.sample)]
    if len(matching) != 1:
        raise ValueError(f"Expected one persisted fused image for sample {args.sample}")
    actual_path = Path(run_report["samples_csv"]).parent / matching[0]["path"]
    if file_digest(actual_path) != matching[0]["sha256"]:
        raise RuntimeError("Persisted system output failed its recorded SHA-256 check")

    settings = Settings.from_env()
    args.reference_output.parent.mkdir(parents=True, exist_ok=True)
    mounts = [
        _bind(args.source_root, "/ivif/model"),
        _bind(settings.data_root, "/ivif/input"),
        _bind(args.weight, "/ivif/checkpoint"),
        _bind(REFERENCE_SCRIPT, "/ivif/reference.py"),
        _bind(args.reference_output.parent, "/ivif/result", writable=True),
    ]
    _bubblewrap_run(
        args.device,
        ["/ivif/reference.py", "--infrared", _input_path(args.infrared_path),
         "--visible", _input_path(args.visible_path), "--checkpoint", "/ivif/checkpoint",
         "--output", "/ivif/result/" + args.reference_output.name,
         "--device", args.device],
        mounts,
        timeout=1800,
    )

    with Image.open(actual_path) as actual, Image.open(args.reference_output) as reference:
        actual.load()
        reference.load()
        if actual.size != reference.size:
            raise RuntimeError(f"Image sizes differ: {actual.size} vs {reference.size}")
        dimensions = list(actual.size)
        difference = ImageChops.difference(actual.convert("RGB"), reference.convert("RGB"))
        extrema = difference.getextrema()
        max_pixel_difference = max(channel[1] for channel in extrema)
        difference_pixels = sum(1 for pixel in difference.getdata() if pixel != (0, 0, 0))

    report = {
        "sample_id": args.sample,
        "device": args.device,
        "system_image_sha256": file_digest(actual_path),
        "author_reference_sha256": file_digest(args.reference_output),
        "dimensions": dimensions,
        "pixel_exact": max_pixel_difference == 0,
        "max_pixel_difference": max_pixel_difference,
        "differing_pixel_count": difference_pixels,
        "pixel_count": dimensions[0] * dimensions[1],
        "reference_output": str(args.reference_output),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report | {"report": str(args.report)}, ensure_ascii=False), flush=True)
    if not report["pixel_exact"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
