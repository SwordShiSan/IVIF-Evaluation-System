"""Prepare the official site-disjoint FLC-Rural test split for IVIF evaluation."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import shutil
import stat
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image, UnidentifiedImageError


SOURCE_URL = "https://doi.org/10.5281/zenodo.22744783"
LICENSE = "Creative Commons Attribution 4.0 International (CC BY 4.0)"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
EXPECTED_IMAGE_SIZE = (680, 480)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _official_checksum(checksum_file: Path, archive_path: Path) -> str:
    for line in checksum_file.read_text(encoding="utf-8-sig").splitlines():
        fields = line.strip().split()
        if len(fields) == 2 and fields[1].lstrip("*") == archive_path.name:
            expected = fields[0].lower()
            actual = _sha256_file(archive_path)
            if actual != expected:
                raise ValueError(f"Official SHA-256 mismatch for {archive_path.name}")
            return actual
    raise ValueError(f"No official SHA-256 entry for {archive_path.name}")


def _members(archive: zipfile.ZipFile, modality: str) -> dict[str, zipfile.ZipInfo]:
    suffix = ("images", "test", modality)
    result: dict[str, zipfile.ZipInfo] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        path_text = info.filename.replace("\\", "/")
        path = PurePosixPath(path_text)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError(f"Unsafe ZIP member path: {info.filename}")
        unix_mode = info.external_attr >> 16
        if stat.S_ISLNK(unix_mode):
            raise ValueError(f"Symbolic link is not allowed in ZIP: {info.filename}")
        if len(path.parts) < 5 or tuple(part.casefold() for part in path.parts[-4:-1]) != suffix:
            continue
        if path.suffix.casefold() not in IMAGE_SUFFIXES:
            continue
        key = path.stem
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", key):
            raise ValueError(f"Unsupported sample ID in ZIP: {key}")
        if key in result:
            raise ValueError(f"Duplicate {modality} sample ID in ZIP: {key}")
        result[key] = info
    return result


def _read_csv_index(path: Path, key_name: str, expected_split: str | None = None) -> dict[str, dict]:
    result = {}
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = row.get(key_name, "")
            if not key:
                raise ValueError(f"Missing {key_name} in {path.name}")
            if expected_split is not None and row.get("split") != expected_split:
                continue
            if key in result:
                raise ValueError(f"Duplicate metadata sample ID: {key}")
            result[key] = row
    return result


def _read_test_ids(metadata_root: Path) -> list[str]:
    split_path = metadata_root / "metadata" / "split_test.txt"
    ids = [line.strip() for line in split_path.read_text(encoding="utf-8-sig").splitlines()
           if line.strip()]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("Official test split is empty or contains duplicate sample IDs")
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", item) for item in ids):
        raise ValueError("Official test split contains an invalid sample ID")
    return ids


def _decode_visible(data: bytes, sample_id: str) -> tuple[Image.Image, tuple[int, int], str]:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if image.size != EXPECTED_IMAGE_SIZE:
                raise ValueError(f"Unexpected RGB size for {sample_id}: {image.size}")
            original_mode = image.mode
            rgb = image.convert("RGB")
            return rgb, image.size, original_mode
    except (OSError, UnidentifiedImageError) as error:
        raise ValueError(f"Unreadable RGB image: {sample_id}") from error


def _normalize_thermal(data: bytes, sample_id: str) -> tuple[Image.Image, str, str]:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if image.size != EXPECTED_IMAGE_SIZE:
                raise ValueError(f"Unexpected LWIR size for {sample_id}: {image.size}")
            original_mode = image.mode
            pixels = np.asarray(image)
    except (OSError, UnidentifiedImageError) as error:
        raise ValueError(f"Unreadable LWIR image: {sample_id}") from error

    if pixels.ndim == 2 and pixels.dtype in (np.dtype("uint16"), np.dtype("int32")):
        if pixels.size and (int(pixels.min()) < 0 or int(pixels.max()) > 65535):
            raise ValueError(f"LWIR values are outside uint16 range: {sample_id}")
        normalized = np.rint(pixels.astype(np.float64) * (255.0 / 65535.0)).astype(np.uint8)
        return Image.fromarray(normalized), original_mode, "uint16 linear scale 0..65535 to uint8 0..255"
    if pixels.ndim == 2 and pixels.dtype == np.uint8:
        return Image.fromarray(pixels), original_mode, "uint8 grayscale preserved"
    if pixels.ndim == 3 and pixels.shape[2] == 3 and pixels.dtype == np.uint8:
        return Image.fromarray(pixels), original_mode, "uint8 pseudocolour preserved"
    raise ValueError(f"Unsupported LWIR representation for {sample_id}: mode={original_mode}, dtype={pixels.dtype}")


def _label_summary(data: bytes, sample_id: str) -> tuple[int, dict[str, int]]:
    counts: Counter[str] = Counter()
    rows = 0
    text = data.decode("utf-8-sig", errors="strict")
    for line_number, line in enumerate(text.splitlines(), 1):
        values = line.strip().split()
        if not values:
            continue
        if len(values) != 5:
            raise ValueError(f"Malformed YOLO label {sample_id}:{line_number}")
        try:
            class_id = int(values[0])
            cx, cy, width, height = map(float, values[1:])
        except ValueError as error:
            raise ValueError(f"Invalid YOLO class ID {sample_id}:{line_number}") from error
        if class_id not in (0, 1):
            raise ValueError(f"Unexpected YOLO class ID {class_id} in {sample_id}:{line_number}")
        if (not all(math.isfinite(value) and 0 <= value <= 1 for value in (cx, cy, width, height))
                or width <= 0 or height <= 0
                or min(cx - width / 2, cy - height / 2) < -1e-6
                or max(cx + width / 2, cy + height / 2) > 1 + 1e-6):
            raise ValueError(f"Invalid normalized YOLO box in {sample_id}:{line_number}")
        counts["human" if class_id == 0 else "animal"] += 1
        rows += 1
    return rows, dict(sorted(counts.items()))


def prepare(rgb_archive_path: Path, thermal_archive_path: Path, metadata_root: Path,
            checksum_file: Path, staging_root: Path,
            output_name: str = "flc-rural-prepared") -> dict:
    rgb_archive_path = rgb_archive_path.resolve(strict=True)
    thermal_archive_path = thermal_archive_path.resolve(strict=True)
    metadata_root = metadata_root.resolve(strict=True)
    checksum_file = checksum_file.resolve(strict=True)
    staging_root = staging_root.resolve(strict=True)
    if not zipfile.is_zipfile(rgb_archive_path) or not zipfile.is_zipfile(thermal_archive_path):
        raise ValueError("FLC-Rural RGB and thermal sources must be official ZIP archives")
    if not (metadata_root / "metadata" / "split_test.txt").is_file():
        raise ValueError("metadata_root must be the extracted FLC-Rural root")
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    output = staging_root / output_name
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    temporary = staging_root / f".flc-rural-prepare-{hashlib.sha256(str(output).encode()).hexdigest()[:10]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary directory already exists: {temporary}")

    try:
        rgb_sha = _official_checksum(checksum_file, rgb_archive_path)
        thermal_sha = _official_checksum(checksum_file, thermal_archive_path)
        test_ids = _read_test_ids(metadata_root)
        split_manifest = _read_csv_index(metadata_root / "metadata" / "scenario_manifest.csv",
                                         "image_stem", expected_split="test")
        alignment = _read_csv_index(metadata_root / "metadata" / "alignment_quality.csv", "image_stem")
        if set(test_ids) != set(split_manifest):
            raise ValueError("Official split_test.txt and scenario manifest do not agree")
        if set(test_ids) - set(alignment):
            raise ValueError("Alignment metadata is missing one or more official test samples")

        test_labels = metadata_root / "labels" / "test"
        label_paths = {path.stem: path for path in test_labels.glob("*.txt") if path.is_file()}
        if set(test_ids) != set(label_paths):
            raise ValueError("Official test split and label files do not agree")

        temporary.mkdir(parents=True, exist_ok=False)
        target_ir = temporary / "test" / "flc-rural" / "inf"
        target_vis = temporary / "test" / "flc-rural" / "vis"
        target_labels = temporary / "test" / "flc-rural" / "labels"
        target_ir.mkdir(parents=True)
        target_vis.mkdir(parents=True)
        target_labels.mkdir(parents=True)

        rows = []
        class_counts: Counter[str] = Counter()
        thermal_16bit_count = 0
        thermal_pseudocolour_count = 0
        with zipfile.ZipFile(rgb_archive_path) as rgb_zip, zipfile.ZipFile(thermal_archive_path) as thermal_zip:
            rgb_members = _members(rgb_zip, "rgb")
            thermal_members = _members(thermal_zip, "ir")
            if set(test_ids) != set(rgb_members) or set(test_ids) != set(thermal_members):
                raise ValueError(
                    "Archive sample IDs do not match official test split: "
                    f"rgb_missing={sorted(set(test_ids)-set(rgb_members))[:5]}, "
                    f"ir_missing={sorted(set(test_ids)-set(thermal_members))[:5]}, "
                    f"rgb_extra={sorted(set(rgb_members)-set(test_ids))[:5]}, "
                    f"ir_extra={sorted(set(thermal_members)-set(test_ids))[:5]}"
                )
            for sample_id in sorted(test_ids):
                rgb_info = rgb_members[sample_id]
                thermal_info = thermal_members[sample_id]
                rgb_bytes = rgb_zip.read(rgb_info)
                thermal_bytes = thermal_zip.read(thermal_info)
                visible, _, rgb_original_mode = _decode_visible(rgb_bytes, sample_id)
                thermal, original_mode, thermal_transform = _normalize_thermal(thermal_bytes, sample_id)
                label_bytes = label_paths[sample_id].read_bytes()
                box_count, sample_class_counts = _label_summary(label_bytes, sample_id)
                class_counts.update(sample_class_counts)
                if original_mode.startswith("I;16") or original_mode == "I":
                    thermal_16bit_count += 1
                elif "pseudocolour" in thermal_transform:
                    thermal_pseudocolour_count += 1

                rgb_path = target_vis / f"{sample_id}.png"
                thermal_path = target_ir / f"{sample_id}.png"
                label_path = target_labels / f"{sample_id}.txt"
                visible.save(rgb_path, format="PNG")
                thermal.save(thermal_path, format="PNG")
                label_path.write_bytes(label_bytes)

                scene = split_manifest[sample_id]
                quality = alignment[sample_id]
                rows.append({
                    "sample_id": sample_id,
                    "source_rgb_member": rgb_info.filename,
                    "source_thermal_member": thermal_info.filename,
                    "source_label": f"labels/test/{sample_id}.txt",
                    "rgb_source_sha256": hashlib.sha256(rgb_bytes).hexdigest(),
                    "thermal_source_sha256": hashlib.sha256(thermal_bytes).hexdigest(),
                    "thermal_prepared_sha256": _sha256_file(thermal_path),
                    "label_sha256": hashlib.sha256(label_bytes).hexdigest(),
                    "rgb_prepared_sha256": _sha256_file(rgb_path),
                    "rgb_original_mode": rgb_original_mode,
                    "thermal_original_mode": original_mode,
                    "thermal_transform": thermal_transform,
                    "width": EXPECTED_IMAGE_SIZE[0], "height": EXPECTED_IMAGE_SIZE[1],
                    "scenario_id": scene.get("scenario_id"),
                    "scenario_name": scene.get("scenario_name"),
                    "place_id": scene.get("place_id"),
                    "conditions": scene.get("conditions"),
                    "legacy_scenario_name": scene.get("legacy_scenario_name"),
                    "alignment_residual_px": quality.get("residual_px"),
                    "alignment_dx_px": quality.get("dx_px"),
                    "alignment_dy_px": quality.get("dy_px"),
                    "alignment_ecc_cc": quality.get("ecc_cc"),
                    "alignment_reliable": quality.get("reliable"),
                    "alignment_quality_flag": quality.get("quality_flag"),
                    "box_count": box_count,
                    "box_classes": json.dumps(sample_class_counts, sort_keys=True),
                })

        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

        config = {
            "dataset_id": "flc-rural",
            "name": "FLC-Rural v1.2 official site-disjoint test split (v1.1 images)",
            "source_dir": output_name,
            "source_url": SOURCE_URL,
            "use_terms": LICENSE + "; attribute the authors and cite DOI 10.5281/zenodo.22744783",
            "lineage": [
                "Only official sites 15-20 test split is included; training images are not staged",
                "Official split_test.txt and scenario_manifest.csv were cross-checked by sample ID",
                "Original image archives are v1.1; v1.2 metadata updates scene names and alignment records",
                "RGB and LWIR share the released 680x480 working frame; pairs retain reported residual misalignment",
                "16-bit LWIR is linearly mapped from 0..65535 to uint8 0..255 for the 8-bit fusion protocol",
                "Official labels use YOLO xywh normalized boxes in the LWIR working frame; classes are human then animal",
                "The site split is disjoint; official README notes test site 20 revisits the scene from training site 3",
            ],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": "yolo",
                         "classes": ["human", "animal"], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": None,
                        "infrared_dir": "test/flc-rural/inf", "visible_dir": "test/flc-rural/vis",
                        "label_dir": "test/flc-rural/labels"}],
        }
        (temporary / "dataset-import.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        alignment_residuals = []
        for row in rows:
            raw_residual = (row["alignment_residual_px"] or "").strip()
            if not raw_residual:
                continue
            try:
                residual = float(raw_residual)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid alignment residual for {row['sample_id']}: {raw_residual!r}"
                ) from exc
            if not math.isfinite(residual) or residual < 0:
                raise ValueError(
                    f"Invalid alignment residual for {row['sample_id']}: {raw_residual!r}"
                )
            alignment_residuals.append(residual)

        report = {
            "dataset_id": "flc-rural", "source_url": SOURCE_URL, "license": LICENSE,
            "rgb_archive_sha256": rgb_sha, "thermal_archive_sha256": thermal_sha,
            "prepared_pairs": len(rows), "test_sample_ids_sha256": hashlib.sha256(
                "\n".join(sorted(test_ids)).encode("utf-8")).hexdigest(),
            "pairs_with_boxes": sum(row["box_count"] > 0 for row in rows),
            "box_count": sum(row["box_count"] for row in rows),
            "class_box_counts": dict(sorted(class_counts.items())),
            "thermal_16bit_to_8bit_count": thermal_16bit_count,
            "thermal_pseudocolour_passthrough_count": thermal_pseudocolour_count,
            "alignment_quality_flagged_count": sum(row["alignment_quality_flag"] == "1" for row in rows),
            "alignment_residual_measurement_count": len(alignment_residuals),
            "alignment_residual_missing_count": len(rows) - len(alignment_residuals),
            "mean_alignment_residual_px": (
                round(sum(alignment_residuals) / len(alignment_residuals), 4)
                if alignment_residuals else None
            ),
            "prepared_pairs_sha256": hashlib.sha256(
                json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
            "limitation": "Near-aligned rather than perfectly registered; detection requires a model trained for the human/animal protocol.",
        }
        (temporary / "preparation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        return report
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rgb-archive", type=Path, required=True)
    parser.add_argument("--thermal-archive", type=Path, required=True)
    parser.add_argument("--metadata-root", type=Path, required=True,
                        help="Extracted FLC-Rural directory containing metadata/ and labels/")
    parser.add_argument("--checksum-file", type=Path, required=True,
                        help="Official SHA256SUMS.txt from the Zenodo record")
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="flc-rural-prepared")
    args = parser.parse_args()
    report = prepare(args.rgb_archive, args.thermal_archive, args.metadata_root,
                     args.checksum_file, args.staging_root, args.output_name)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
