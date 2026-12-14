"""Prepare the official VIFB 21-pair test set for the generic asset importer."""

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
SOURCE_URL = "https://github.com/xingchenzhang/VIFB"
USE_TERMS = (
    "VIFB authors state that the test images are publicly available for research. "
    "Cite the VIFB paper, cited source datasets, and INO source link. The repository "
    "does not state a separate image-data license; keep this release for local research evaluation."
)


def _index(directory: Path) -> dict[str, Path]:
    result = {}
    for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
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
    infrared = _index(source_root / "input" / "IR")
    visible = _index(source_root / "input" / "VI")
    if set(infrared) != set(visible):
        missing_ir = sorted(set(visible) - set(infrared))
        missing_vis = sorted(set(infrared) - set(visible))
        raise ValueError(f"VIFB pairing mismatch: missing IR={missing_ir}; missing VIS={missing_vis}")
    if len(infrared) != 21:
        raise ValueError(f"Expected 21 VIFB test pairs, found {len(infrared)}")
    output = staging_root / output_name
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    temporary = staging_root / f".vifb-prepare-{hashlib.sha256(str(source_root).encode()).hexdigest()[:10]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary directory already exists: {temporary}")
    try:
        rows = []
        target_ir = temporary / "test" / "vifb" / "inf"
        target_vis = temporary / "test" / "vifb" / "vis"
        target_ir.mkdir(parents=True)
        target_vis.mkdir(parents=True)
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
                raise ValueError(f"Unreadable VIFB input pair: {ir.name}, {vi.name}") from error
            if ir_size != vis_size:
                raise ValueError(f"Dimension mismatch for {key}: IR={ir_size}, VIS={vis_size}")
            sample_id = re.sub(r"[^A-Za-z0-9_-]+", "-", ir.stem).strip("-")
            if not sample_id:
                raise ValueError(f"Invalid VIFB sample key: {ir.name}")
            target_ir_name = sample_id + ir.suffix.lower()
            target_vis_name = sample_id + vi.suffix.lower()
            shutil.copyfile(ir, target_ir / target_ir_name)
            shutil.copyfile(vi, target_vis / target_vis_name)
            rows.append({
                "sample_id": sample_id, "infrared_source": f"input/IR/{ir.name}",
                "visible_source": f"input/VI/{vi.name}",
                "infrared_sha256": _sha256(ir), "visible_sha256": _sha256(vi),
                "width": ir_size[0], "height": ir_size[1],
            })
        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        config = {
            "dataset_id": "vifb", "name": "VIFB 21-pair test set",
            "source_dir": output_name, "source_url": SOURCE_URL, "use_terms": USE_TERMS,
            "lineage": [
                "VIFB official benchmark repository, commit 22b2ea9d91499cc5962d9bdcae9c290270f0fade",
                "Authors state images are collected from the Internet and fusion-tracking datasets, then registered",
                "Composite benchmark; do not interpret it as an independent acquisition domain",
            ],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                         "classes": [], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": None,
                        "infrared_dir": "test/vifb/inf", "visible_dir": "test/vifb/vis",
                        "label_dir": None}],
        }
        (temporary / "dataset-import.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"dataset_id": "vifb", "source_commit": "22b2ea9d91499cc5962d9bdcae9c290270f0fade",
                  "paired_test_samples": len(rows), "source_pairs_sha256": _sha256(temporary / "source-map.csv"),
                  "license_note": "Research-use statement in README; no separate image-data license statement.",
                  "limitations": ["Mixed internet/tracking-dataset lineage.",
                                  "21 test pairs only; do not use for train/test separation claims."]}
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
                        help="Official VIFB checkout containing input/IR and input/VI")
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="vifb-prepared")
    args = parser.parse_args()
    print(json.dumps(prepare(args.source_root, args.staging_root, args.output_name),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
