"""Prepare the author's paired RoadScene test images for the generic importer."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path

from PIL import Image, UnidentifiedImageError


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
SOURCE_URL = "https://github.com/hanna-xu/RoadScene"
COMMIT = "ab71420f8fc96396eeb97eecf3694909b3feb656"
USE_TERMS = (
    "The dataset README requests citation of FusionDN (AAAI 2020), but gives no separate image-data license. "
    "Keep this copy for local research evaluation; do not redistribute it."
)


def _index(directory: Path) -> dict[str, Path]:
    result = {}
    for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        key = path.stem.casefold()
        if key in result:
            raise ValueError(f"Duplicate sample key in {directory.name}: {path.stem}")
        result[key] = path
    return result


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare(source_root: Path, staging_root: Path, output_name: str) -> dict:
    source_root = source_root.resolve(strict=True)
    staging_root = staging_root.resolve(strict=True)
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    infrared = _index(source_root / "cropinfrared")
    visible = _index(source_root / "crop_LR_visible")
    if set(infrared) != set(visible):
        raise ValueError(f"RoadScene pairing mismatch: missing IR={sorted(set(visible)-set(infrared))}; "
                         f"missing VIS={sorted(set(infrared)-set(visible))}")
    if len(infrared) != 221:
        raise ValueError(f"Expected 221 RoadScene pairs, found {len(infrared)}")
    output = staging_root / output_name
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    temporary = staging_root / f".roadscene-prepare-{hashlib.sha256(str(source_root).encode()).hexdigest()[:10]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary directory already exists: {temporary}")
    try:
        target_ir = temporary / "test" / "roadscene" / "inf"
        target_vis = temporary / "test" / "roadscene" / "vis"
        target_ir.mkdir(parents=True)
        target_vis.mkdir(parents=True)
        rows = []
        for key in sorted(infrared):
            ir, vi = infrared[key], visible[key]
            try:
                with Image.open(ir) as image:
                    image.load()
                    ir_size = image.size
                with Image.open(vi) as image:
                    image.load()
                    vis_size = image.size
            except (OSError, UnidentifiedImageError) as error:
                raise ValueError(f"Unreadable RoadScene pair: {ir.name}, {vi.name}") from error
            if ir_size != vis_size:
                raise ValueError(f"Dimension mismatch for {key}: IR={ir_size}, VIS={vis_size}")
            sample_id = re.sub(r"[^A-Za-z0-9_-]+", "-", ir.stem).strip("-")
            if not sample_id:
                raise ValueError(f"Invalid RoadScene sample ID: {ir.name}")
            ir_name, vi_name = sample_id + ir.suffix.lower(), sample_id + vi.suffix.lower()
            shutil.copyfile(ir, target_ir / ir_name)
            shutil.copyfile(vi, target_vis / vi_name)
            rows.append({"sample_id": sample_id, "infrared_source": f"cropinfrared/{ir.name}",
                         "visible_source": f"crop_LR_visible/{vi.name}",
                         "infrared_sha256": _sha256(ir), "visible_sha256": _sha256(vi),
                         "width": ir_size[0], "height": ir_size[1]})
        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        config = {
            "dataset_id": "roadscene", "name": "RoadScene 221-pair aligned benchmark",
            "source_dir": output_name, "source_url": SOURCE_URL, "use_terms": USE_TERMS,
            "lineage": [
                f"Official author repository hanna-xu/RoadScene, commit {COMMIT}",
                "Images are selected from FLIR video, thermal-background denoised, registered, and cropped",
                "Use cropinfrared paired with crop_LR_visible; crop_HR_visible is upscaled and not the fusion input",
                "This collection is derived from FLIR; it is not an independent source domain",
            ],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                         "classes": [], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": None,
                        "infrared_dir": "test/roadscene/inf", "visible_dir": "test/roadscene/vis",
                        "label_dir": None}],
        }
        (temporary / "dataset-import.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"dataset_id": "roadscene", "source_commit": COMMIT,
                  "paired_test_samples": len(rows),
                  "source_pairs_sha256": _sha256(temporary / "source-map.csv"),
                  "visible_source_directory": "crop_LR_visible",
                  "limitations": ["Research citation requested; no separate image-data license statement.",
                                  "FLIR-derived source lineage; do not count as independent FLIR observations."]}
        (temporary / "preparation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        return report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True,
                        help="RoadScene checkout containing cropinfrared and crop_LR_visible")
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="roadscene-prepared")
    args = parser.parse_args()
    print(json.dumps(prepare(args.source_root, args.staging_root, args.output_name),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
