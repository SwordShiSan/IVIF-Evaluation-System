"""Prepare the official NII-CU MAPD validation split without extracting train data."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

from PIL import Image, UnidentifiedImageError


SOURCE_URL = "https://www.nii-cu-multispectral.org/"
DATASET_URL = (
    "https://www.dropbox.com/scl/fo/g1unaotzqxs71o978236n/"
    "ADoTYur1wKZRvaiwLAw48II?rlkey=bw9zyqlvlco73a8cmoxaoimck"
)
LICENSE = "CC BY-NC-SA 3.0 Unported; research/non-commercial use only; share-alike and attribution apply."
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _archive_members(archive: zipfile.ZipFile, kind: str) -> dict[str, zipfile.ZipInfo]:
    if kind == "rgb":
        suffix = ("rgb-t", "images", "rgb", "val")
    elif kind == "thermal":
        suffix = ("rgb-t", "images", "thermal", "val")
    else:
        suffix = ("rgb-t", "labels", "val")
    found: dict[str, zipfile.ZipInfo] = {}
    duplicates: list[str] = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        parts = tuple(part.casefold() for part in PurePosixPath(info.filename.replace("\\", "/")).parts)
        if len(parts) <= len(suffix) or parts[-len(suffix) - 1:-1] != suffix:
            continue
        path = PurePosixPath(info.filename.replace("\\", "/"))
        if kind in {"rgb", "thermal"}:
            if path.suffix.casefold() not in IMAGE_SUFFIXES:
                continue
            key = path.stem.casefold()
        else:
            if path.suffix.casefold() not in {".csv", ".tsv", ".txt"}:
                continue
            key = path.stem.casefold()
        if key in found:
            duplicates.append(key)
        found[key] = info
    if duplicates:
        raise ValueError(f"Duplicate {kind} validation sample IDs: {sorted(set(duplicates))[:10]}")
    return found


def _copy_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> str:
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(info) as source, target.open("xb") as destination:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
            destination.write(block)
    return digest.hexdigest()


def _annotation_summary(archive: zipfile.ZipFile, info: zipfile.ZipInfo,
                       image_size: tuple[int, int]) -> tuple[int, dict[str, int]]:
    objects = Counter()
    count = 0
    with archive.open(info) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8-sig", errors="strict", newline="")
        for row_number, row in enumerate(csv.reader(text, delimiter="\t"), 1):
            if not row or all(not item.strip() for item in row):
                continue
            if row_number == 1 and row[0].strip().casefold() == "x1":
                continue
            if len(row) < 7:
                raise ValueError(f"Malformed annotation row {row_number} in {info.filename}")
            try:
                x1, y1, x2, y2 = map(float, row[:4])
                kind, occluded, bad = map(int, row[4:7])
            except ValueError as error:
                raise ValueError(f"Invalid annotation row {row_number} in {info.filename}") from error
            if not all(map(lambda number: number == number and abs(number) != float("inf"),
                           (x1, y1, x2, y2))) or x2 <= x1 or y2 <= y1:
                raise ValueError(f"Invalid box coordinates in {info.filename}:{row_number}")
            if x1 < 0 or y1 < 0 or x2 > image_size[0] or y2 > image_size[1]:
                raise ValueError(f"Out-of-image box coordinates in {info.filename}:{row_number}")
            if kind not in (0, 1, 2) or occluded not in (0, 1) or bad not in (0, 1):
                raise ValueError(f"Invalid MAPD annotation flags in {info.filename}:{row_number}")
            objects[f"type_{kind}"] += 1
            objects[f"occluded_{occluded}"] += 1
            objects[f"bad_{bad}"] += 1
            count += 1
    return count, dict(sorted(objects.items()))


def prepare(archive_path: Path, staging_root: Path, output_name: str = "nii-cu-mapd-prepared") -> dict:
    archive_path = archive_path.resolve(strict=True)
    staging_root = staging_root.resolve(strict=True)
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("archive_path must point to a valid ZIP archive")
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    output = staging_root / output_name
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    temporary = staging_root / f".nii-cu-mapd-prepare-{hashlib.sha256(str(archive_path).encode()).hexdigest()[:10]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary directory already exists: {temporary}")

    try:
        temporary.mkdir(parents=True, exist_ok=False)
        with zipfile.ZipFile(archive_path) as source:
            rgb = _archive_members(source, "rgb")
            thermal = _archive_members(source, "thermal")
            labels = _archive_members(source, "labels")
            keys = set(rgb)
            if not keys:
                raise ValueError("No rgb-t/images/rgb/val images found in the MAPD archive")
            if keys != set(thermal) or keys != set(labels):
                raise ValueError(
                    "MAPD validation keys differ: "
                    f"missing thermal={sorted(keys-set(thermal))[:10]}, "
                    f"missing labels={sorted(keys-set(labels))[:10]}, "
                    f"extra thermal={sorted(set(thermal)-keys)[:10]}, "
                    f"extra labels={sorted(set(labels)-keys)[:10]}"
                )

            rows = []
            thermal_resampled_pairs = 0
            target_ir = temporary / "val" / "nii-cu-mapd" / "inf"
            target_vis = temporary / "val" / "nii-cu-mapd" / "vis"
            target_ir.mkdir(parents=True, exist_ok=True)
            for key in sorted(keys):
                rgb_info, thermal_info, label_info = rgb[key], thermal[key], labels[key]
                sample_id = PurePosixPath(rgb_info.filename.replace("\\", "/")).stem
                if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", sample_id):
                    raise ValueError(f"Unsupported sample ID: {sample_id}")
                vis_path = target_vis / (sample_id + PurePosixPath(rgb_info.filename).suffix.lower())
                vis_sha = _copy_member(source, rgb_info, vis_path)
                try:
                    with Image.open(vis_path) as image:
                        image.load()
                        vis_size = image.size
                    thermal_bytes = source.read(thermal_info)
                    ir_sha = hashlib.sha256(thermal_bytes).hexdigest()
                    with Image.open(io.BytesIO(thermal_bytes)) as image:
                        image.load()
                        ir_size = image.size
                except (OSError, UnidentifiedImageError) as error:
                    raise ValueError(f"Unreadable aligned pair {sample_id}") from error
                if ir_size == vis_size:
                    ir_path = target_ir / (sample_id + PurePosixPath(thermal_info.filename).suffix.lower())
                    with ir_path.open("xb") as output_stream:
                        output_stream.write(thermal_bytes)
                    thermal_preparation = "none; original thermal bytes preserved"
                else:
                    visible_ratio = vis_size[0] / vis_size[1]
                    thermal_ratio = ir_size[0] / ir_size[1]
                    relative_aspect_error = abs(visible_ratio - thermal_ratio) / visible_ratio
                    if relative_aspect_error > 0.01:
                        raise ValueError(
                            f"RGB/Thermal aspect mismatch for {sample_id}: "
                            f"{vis_size} vs {ir_size} (relative error {relative_aspect_error:.4%})"
                        )
                    ir_path = target_ir / (sample_id + ".png")
                    with Image.open(io.BytesIO(thermal_bytes)) as image:
                        image.load()
                        image.resize(vis_size, Image.Resampling.BICUBIC).save(ir_path, format="PNG")
                    thermal_resampled_pairs += 1
                    thermal_preparation = (
                        "Pillow BICUBIC resampling to the RGB image's native dimensions; PNG output"
                    )
                thermal_prepared_sha = _sha256_file(ir_path)
                annotation_count, annotation_flags = _annotation_summary(source, label_info, vis_size)
                annotation_suffix = PurePosixPath(label_info.filename).suffix.lower() or ".tsv"
                annotation_path = temporary / "annotations" / "raw-val" / (sample_id + annotation_suffix)
                annotation_sha = _copy_member(source, label_info, annotation_path)
                rows.append({
                    "sample_id": sample_id,
                    "rgb_source": rgb_info.filename,
                    "thermal_source": thermal_info.filename,
                    "annotation_source": label_info.filename,
                    "annotation_prepared": annotation_path.relative_to(temporary).as_posix(),
                    "rgb_sha256": vis_sha,
                    "thermal_sha256": ir_sha,
                    "thermal_prepared_sha256": thermal_prepared_sha,
                    "thermal_original_size": f"{ir_size[0]}x{ir_size[1]}",
                    "thermal_prepared_size": f"{vis_size[0]}x{vis_size[1]}",
                    "thermal_preparation": thermal_preparation,
                    "annotation_sha256": annotation_sha,
                    "annotation_rows": annotation_count,
                    "annotation_flags": json.dumps(annotation_flags, sort_keys=True),
                    "width": vis_size[0],
                    "height": vis_size[1],
                })

        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        config = {
            "dataset_id": "nii-cu-mapd",
            "name": "NII-CU Multispectral Aerial Person Detection Dataset (official val split)",
            "source_dir": output_name,
            "source_url": SOURCE_URL,
            "use_terms": LICENSE + " Original release page and download: " + DATASET_URL,
            "lineage": [
                "Cite Speth et al., Journal of Field Robotics 2022; source license is CC BY-NC-SA 3.0",
                "Only the official rgb-t/val split is prepared; training data are excluded",
                "The overlapping 4-channel subset is excluded and not counted again",
                "Thermal images are aligned by the authors but have lower native resolution than RGB",
                "Thermal images with under 1% aspect-ratio error are resampled to the RGB grid using Pillow BICUBIC and saved as PNG",
                "Original thermal SHA-256, dimensions, and source path remain in source-map.csv",
                "Raw person boxes and per-image provenance are preserved separately; detection is disabled without a compatible evaluator",
            ],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                         "classes": [], "ignore_ids": []},
            "default_scope": "val",
            "scopes": [{"scope": "val", "condition": None,
                        "infrared_dir": "val/nii-cu-mapd/inf", "visible_dir": "val/nii-cu-mapd/vis",
                        "label_dir": None}],
        }
        (temporary / "dataset-import.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {
            "dataset_id": "nii-cu-mapd", "source_page": SOURCE_URL, "download_page": DATASET_URL,
            "license": LICENSE, "source_archive_sha256": _sha256_file(archive_path),
            "source_archive_bytes": archive_path.stat().st_size,
            "official_scope": "rgb-t/images/{rgb,thermal}/val and labels/val",
            "excluded_overlap": "The 4-channel subset duplicates the rgb-t sequence and is not counted separately.",
            "prepared_pairs": len(rows),
            "thermal_resampled_pairs": thermal_resampled_pairs,
            "thermal_resampling": "Pillow BICUBIC to RGB native grid, PNG output; only when aspect-ratio error <= 1%",
            "pairs_with_boxes": sum(row["annotation_rows"] > 0 for row in rows),
            "annotation_rows": sum(row["annotation_rows"] for row in rows),
            "annotation_flag_totals": dict(sorted(sum((Counter(json.loads(row["annotation_flags"]))
                                                          for row in rows), Counter()).items())),
            "prepared_pairs_sha256": hashlib.sha256(
                json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "scope_note": "Only official val images are staged; no train images are used for evaluation.",
            "task_limit": "Detection labels are preserved in source-map.csv; no compatible aerial evaluator is currently registered, so only fusion and IQA are enabled.",
        }
        (temporary / "preparation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        return report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True,
                        help="Official NII_CU_MAPD_dataset.zip downloaded from the author page")
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="nii-cu-mapd-prepared")
    args = parser.parse_args()
    print(json.dumps(prepare(args.archive, args.staging_root, args.output_name),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
