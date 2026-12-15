"""Prepare the 30 published BTIFD subjective-test LWIR/VIS pairs for evaluation."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path

from PIL import Image

SOURCE_URL = "https://data.mendeley.com/datasets/btnws5tbcm/2"
ARCHIVE_SHA256 = "ef41ec6a90d89d854a87ae90814cb2db09ba888fee471acd7a0c07301729748e"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def index(directory: Path, modality: str) -> dict[int, Path]:
    pattern = re.compile(rf"^(\d+)_ori_{modality}\.png$", re.IGNORECASE)
    result = {}
    for path in directory.iterdir():
        match = pattern.fullmatch(path.name)
        if not path.is_file() or not match:
            continue
        key = int(match.group(1))
        if key in result:
            raise ValueError(f"Duplicate {modality} sample {key}")
        result[key] = path
    return result


def prepare(source: Path, staging: Path, output_name: str = "btifd-prepared") -> dict:
    source, staging = source.resolve(strict=True), staging.resolve(strict=True)
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    ir, vis = index(source / "LWIR", "LWIR"), index(source / "VIS", "VIS")
    if set(ir) != set(vis) or len(ir) != 30:
        raise ValueError(f"Expected 30 matching BTIFD test pairs, got {len(ir)} LWIR and {len(vis)} VIS")
    output, temporary = staging / output_name, staging / ("." + output_name + ".tmp")
    if output.exists() or temporary.exists():
        raise FileExistsError(f"Output or temporary path already exists: {output}, {temporary}")
    temporary.mkdir()
    try:
        target_ir, target_vis = temporary / "test/btifd/inf", temporary / "test/btifd/vis"
        target_ir.mkdir(parents=True)
        target_vis.mkdir(parents=True)
        rows = []
        for key in sorted(ir):
            with Image.open(ir[key]) as image:
                image.load()
                ir_size = image.size
            with Image.open(vis[key]) as image:
                image.load()
                vis_size = image.size
            if ir_size != vis_size:
                raise ValueError(f"BTIFD sample {key} size mismatch: {ir_size} vs {vis_size}")
            sample = f"{key:05d}"
            shutil.copyfile(ir[key], target_ir / (sample + ".png"))
            shutil.copyfile(vis[key], target_vis / (sample + ".png"))
            rows.append({"sample_id": sample, "infrared_source": "LWIR/" + ir[key].name,
                         "visible_source": "VIS/" + vis[key].name,
                         "infrared_sha256": sha256(ir[key]), "visible_sha256": sha256(vis[key]),
                         "width": ir_size[0], "height": ir_size[1]})
        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        config = {
            "dataset_id": "btifd", "name": "BTIFD bimodal LWIR–VIS test pairs",
            "source_dir": output_name, "source_url": SOURCE_URL,
            "use_terms": "CC BY 4.0. Cite the BTIFD dataset and associated publication.",
            "lineage": [f"Official Mendeley Data v2 archive SHA-256 {ARCHIVE_SHA256}",
                        "30 published subjective-test triplets; use LWIR and VIS, omit NIR and reference outputs",
                        "No detection or segmentation annotations are supplied by this protocol"],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                         "classes": [], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": None, "infrared_dir": "test/btifd/inf",
                        "visible_dir": "test/btifd/vis", "label_dir": None}],
        }
        (temporary / "dataset-import.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"dataset_id": "btifd", "paired_test_samples": len(rows), "archive_sha256": ARCHIVE_SHA256,
                  "source_pairs_sha256": sha256(temporary / "source-map.csv"), "source_url": SOURCE_URL}
        (temporary / "preparation-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        temporary.replace(output)
        return report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="BTIFD Source_images directory")
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="btifd-prepared")
    args = parser.parse_args()
    print(json.dumps(prepare(args.source_root, args.staging_root, args.output_name), indent=2))


if __name__ == "__main__":
    main()
