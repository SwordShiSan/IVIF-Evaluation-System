"""Create an AIRST-CS test-only dataset package for the generic importer."""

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
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from PIL import Image, UnidentifiedImageError


SOURCE_URL = "https://data.mendeley.com/datasets/xv8t5byb5y/1"
DOI = "10.17632/xv8t5byb5y.1"
LICENSE = "Creative Commons Attribution 4.0 International (CC BY 4.0)"
SOURCE_PREFIX = PurePosixPath("AIRST-CS/AIRST-CS")
EXPECTED_SIZE = (640, 512)
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
SAMPLE_ID = re.compile(r"[A-Za-z0-9_.-]{1,100}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _index_test_members(archive: zipfile.ZipFile, kind: str, modality: str):
    directory = SOURCE_PREFIX / kind / modality / "test"
    result = {}
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        path = PurePosixPath(name)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError(f"Unsafe ZIP member path: {info.filename}")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError(f"Symbolic link is not allowed: {info.filename}")
        if info.is_dir() or path.parent != directory:
            continue
        if kind == "images" and path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        if kind == "labels" and path.suffix.lower() != ".txt":
            continue
        sample_id = path.stem
        if not SAMPLE_ID.fullmatch(sample_id):
            raise ValueError(f"Unsupported sample ID: {sample_id}")
        if sample_id in result:
            raise ValueError(f"Duplicate {kind}/{modality}/test sample ID: {sample_id}")
        result[sample_id] = info
    return result


def _verify_image(archive: zipfile.ZipFile, info: zipfile.ZipInfo,
                  sample_id: str, modality: str, expected_size: tuple[int, int]):
    data = archive.read(info)
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            size, mode = image.size, image.mode
            if size != expected_size:
                raise ValueError(f"Unexpected {modality} size for {sample_id}: {size}")
            if mode != "RGB":
                raise ValueError(f"Expected RGB {modality} image for {sample_id}, got {mode}")
    except (OSError, UnidentifiedImageError) as error:
        raise ValueError(f"Unreadable {modality} image: {sample_id}") from error
    return data, size


def _verify_yolo_label(data: bytes, sample_id: str):
    class_counts = Counter()
    for line_number, line in enumerate(data.decode("utf-8-sig", errors="strict").splitlines(), 1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) != 5:
            raise ValueError(f"Malformed YOLO label {sample_id}:{line_number}")
        try:
            class_id = int(fields[0])
            cx, cy, width, height = map(float, fields[1:])
        except ValueError as error:
            raise ValueError(f"Invalid YOLO label value {sample_id}:{line_number}") from error
        if class_id not in (0, 1):
            raise ValueError(f"Unexpected class ID {class_id} in {sample_id}:{line_number}")
        if (not all(math.isfinite(value) and 0 <= value <= 1
                    for value in (cx, cy, width, height))
                or width <= 0 or height <= 0
                or cx - width / 2 < -1e-6 or cx + width / 2 > 1 + 1e-6
                or cy - height / 2 < -1e-6 or cy + height / 2 > 1 + 1e-6):
            raise ValueError(f"Invalid normalized YOLO box {sample_id}:{line_number}")
        class_counts[class_id] += 1
    if not class_counts:
        raise ValueError(f"AIRST-CS test sample has an empty label: {sample_id}")
    return class_counts


def build_test_only_archive(source_archive: Path, output_archive: Path,
                            expected_pairs: int = 370,
                            expected_size: tuple[int, int] = EXPECTED_SIZE) -> dict:
    """Validate only the official test split and write a compact test-only package."""
    source_archive = source_archive.resolve(strict=True)
    output_archive = output_archive.resolve()
    if source_archive == output_archive:
        raise ValueError("Source and output archives must be different files")
    if output_archive.exists():
        raise FileExistsError(f"Output already exists: {output_archive}")
    if not zipfile.is_zipfile(source_archive):
        raise ValueError("AIRST-CS source must be a ZIP archive")
    if expected_pairs < 1:
        raise ValueError("expected_pairs must be positive")
    output_archive.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_archive.with_name(f".{output_archive.name}.tmp")
    if temporary.exists():
        raise FileExistsError(f"Temporary output already exists: {temporary}")

    try:
        with zipfile.ZipFile(source_archive) as source:
            infrared = _index_test_members(source, "images", "infrared")
            visible = _index_test_members(source, "images", "visible")
            ir_labels = _index_test_members(source, "labels", "infrared")
            vis_labels = _index_test_members(source, "labels", "visible")
            ids = set(infrared)
            if len(ids) != expected_pairs:
                raise ValueError(f"Expected {expected_pairs} official test pairs; found {len(ids)}")
            for label, keys in (("visible images", set(visible)),
                                ("infrared labels", set(ir_labels)),
                                ("visible labels", set(vis_labels))):
                if keys != ids:
                    raise ValueError(
                        f"AIRST-CS test ID mismatch for {label}: "
                        f"missing={sorted(ids-keys)[:5]}, extra={sorted(keys-ids)[:5]}"
                    )

            rows = []
            class_counts = Counter()
            ir_hashes, vis_hashes = defaultdict(list), defaultdict(list)
            duplicate_labels = {}
            package_root = "airst-cs-prepared"
            with zipfile.ZipFile(temporary, "w", allowZip64=True) as target:
                for sample_id in sorted(ids):
                    ir_bytes, dimensions = _verify_image(
                        source, infrared[sample_id], sample_id, "infrared", expected_size)
                    vis_bytes, visible_dimensions = _verify_image(
                        source, visible[sample_id], sample_id, "visible", expected_size)
                    if dimensions != visible_dimensions:
                        raise ValueError(f"Modality dimension mismatch for {sample_id}")

                    ir_label = source.read(ir_labels[sample_id])
                    vis_label = source.read(vis_labels[sample_id])
                    if ir_label != vis_label:
                        raise ValueError(f"Infrared/visible labels differ for {sample_id}")
                    per_sample = _verify_yolo_label(ir_label, sample_id)
                    class_counts.update(per_sample)

                    ir_digest, vis_digest = _sha256(ir_bytes), _sha256(vis_bytes)
                    ir_hashes[ir_digest].append(sample_id)
                    vis_hashes[vis_digest].append(sample_id)
                    duplicate_labels[sample_id] = _sha256(ir_label)

                    ir_suffix = PurePosixPath(infrared[sample_id].filename).suffix.lower()
                    vis_suffix = PurePosixPath(visible[sample_id].filename).suffix.lower()
                    base = PurePosixPath(package_root) / "test" / "airst-cs"
                    ir_name = str(base / "inf" / f"{sample_id}{ir_suffix}")
                    vis_name = str(base / "vis" / f"{sample_id}{vis_suffix}")
                    label_name = str(base / "labels" / f"{sample_id}.txt")
                    target.writestr(ir_name, ir_bytes, compress_type=zipfile.ZIP_STORED)
                    target.writestr(vis_name, vis_bytes, compress_type=zipfile.ZIP_STORED)
                    target.writestr(label_name, ir_label, compress_type=zipfile.ZIP_DEFLATED)
                    rows.append({
                        "sample_id": sample_id,
                        "infrared_source_member": infrared[sample_id].filename,
                        "visible_source_member": visible[sample_id].filename,
                        "label_source_member": ir_labels[sample_id].filename,
                        "infrared_sha256": ir_digest,
                        "visible_sha256": vis_digest,
                        "label_sha256": _sha256(ir_label),
                        "width": dimensions[0], "height": dimensions[1],
                        "box_count": sum(per_sample.values()),
                        "car_count": per_sample[0], "ship_count": per_sample[1],
                        "evaluation_excluded": "0",
                    })

                duplicate_pair_groups = []
                for digest, same_ids in sorted(ir_hashes.items()):
                    if len(same_ids) < 2:
                        continue
                    vis_digest = _sha256(source.read(visible[same_ids[0]]))
                    if sorted(same_ids) != sorted(vis_hashes.get(vis_digest, [])):
                        continue
                    duplicate_pair_groups.append({
                        "sample_ids": sorted(same_ids),
                        "kept_sample_id": min(same_ids),
                        "excluded_sample_ids": sorted(same_ids)[1:],
                        "infrared_sha256": digest,
                        "visible_sha256": vis_digest,
                        "labels_identical": len({duplicate_labels[key] for key in same_ids}) == 1,
                    })

                exclusions = []
                for group in duplicate_pair_groups:
                    kept_id = group["kept_sample_id"]
                    for excluded_id in group["excluded_sample_ids"]:
                        annotation_status = (
                            "identical" if group["labels_identical"] else "different"
                        )
                        exclusions.append({
                            "scope": "test", "condition": None,
                            "sample_id": excluded_id,
                            "reason": (
                                f"Exact duplicate IR/VIS image pair of {kept_id}; "
                                f"the source archive has {annotation_status} box annotations, "
                                "so only the lexicographically first sample is evaluated."
                            ),
                        })
                excluded_ids = {item["sample_id"] for item in exclusions}
                for row in rows:
                    if row["sample_id"] in excluded_ids:
                        row["evaluation_excluded"] = "1"

                source_sha256 = _file_sha256(source_archive)
                config = {
                    "dataset_id": "airst-cs",
                    "name": "AIRST-CS official scene-level test split (370 RGB-IR pairs)",
                    "source_dir": package_root,
                    "source_url": SOURCE_URL,
                    "use_terms": (
                        f"{LICENSE}; attribute the dataset authors and cite DOI {DOI}."
                    ),
                    "lineage": [
                        "Only the official scene-level test split is packaged; no train or val files are copied.",
                        "Official test scope contains 370 registered 640x512 RGB-IR pairs.",
                        "The source archive stores labels for both modalities; they were byte-identical, so one copy is retained.",
                        "Source YOLO class IDs were visually verified as 0=car and 1=ship; the official record names both classes but omits numeric order.",
                        "Exact duplicate image-pair groups remain in source assets for audit, but duplicate IDs are explicitly excluded from the evaluation manifest.",
                        "Detection metrics remain disabled until a downstream detector with the AIRST-CS car/ship protocol is registered.",
                    ],
                    "protocol": {
                        "allowed_metrics": ["fusion", "iqa"],
                        "label_format": "yolo",
                        "classes": ["car", "ship"],
                        "ignore_ids": [],
                    },
                    "default_scope": "test",
                    "scopes": [{
                        "scope": "test", "condition": None,
                        "infrared_dir": "test/airst-cs/inf",
                        "visible_dir": "test/airst-cs/vis",
                        "label_dir": "test/airst-cs/labels",
                    }],
                    "exclusions": exclusions,
                }
                report = {
                    "dataset_id": "airst-cs",
                    "source_url": SOURCE_URL,
                    "source_doi": DOI,
                    "license": LICENSE,
                    "source_archive_bytes": source_archive.stat().st_size,
                    "source_archive_sha256": source_sha256,
                    "official_split": "test",
                    "official_test_pairs": expected_pairs,
                    "prepared_pairs": len(rows),
                    "evaluable_pairs": len(rows) - len(exclusions),
                    "excluded_samples": exclusions,
                    "modality_label_files_identical": True,
                    "sample_id_set_sha256": hashlib.sha256(
                        "\n".join(sorted(ids)).encode("utf-8")).hexdigest(),
                    "evaluated_sample_id_set_sha256": hashlib.sha256(
                        "\n".join(sorted(ids - excluded_ids)).encode("utf-8")).hexdigest(),
                    "source_class_id_box_counts": {
                        "0": class_counts[0], "1": class_counts[1],
                    },
                    "evaluated_class_id_box_counts": {
                        "0": sum(row["car_count"] for row in rows if row["evaluation_excluded"] == "0"),
                        "1": sum(row["ship_count"] for row in rows if row["evaluation_excluded"] == "0"),
                    },
                    "class_mapping": {"0": "car", "1": "ship"},
                    "class_mapping_basis": (
                        "Manual visual verification of visible-image boxes for both IDs; "
                        "numeric order is not specified by the Mendeley record."
                    ),
                    "exact_duplicate_pair_groups": duplicate_pair_groups,
                    "limitations": [
                        "Detection metrics are not enabled until a compatible detector is registered.",
                        "Exact duplicate image pairs have different box annotations; one representative per pair is evaluated.",
                    ],
                }
                target.writestr(
                    f"{package_root}/dataset-import.json",
                    json.dumps(config, ensure_ascii=False, indent=2),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                target.writestr(
                    f"{package_root}/preparation-report.json",
                    json.dumps(report, ensure_ascii=False, indent=2),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                csv_buffer = io.StringIO(newline="")
                writer = csv.DictWriter(csv_buffer, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
                target.writestr(
                    f"{package_root}/source-map.csv",
                    "\ufeff" + csv_buffer.getvalue(),
                    compress_type=zipfile.ZIP_DEFLATED,
                )

        with zipfile.ZipFile(temporary) as check:
            bad_member = check.testzip()
            if bad_member:
                raise ValueError(f"Test-only package CRC check failed: {bad_member}")
            names = check.namelist()
            if any("/train/" in f"/{name}" or "/val/" in f"/{name}" for name in names):
                raise ValueError("Test-only package unexpectedly contains train/val paths")
            if sum("/inf/" in name for name in names) != expected_pairs:
                raise ValueError("Test-only package infrared count mismatch")
            if sum("/vis/" in name for name in names) != expected_pairs:
                raise ValueError("Test-only package visible count mismatch")
            if sum("/labels/" in name and name.endswith(".txt") for name in names) != expected_pairs:
                raise ValueError("Test-only package label count mismatch")

        temporary.replace(output_archive)
        report["test_only_archive"] = str(output_archive)
        report["test_only_archive_bytes"] = output_archive.stat().st_size
        report["test_only_archive_sha256"] = _file_sha256(output_archive)
        return report
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-archive", type=Path, required=True,
                        help="Official AIRST-CS archive; only official test members are read into output")
    parser.add_argument("--output-archive", type=Path, required=True,
                        help="New compact archive containing only the official test split")
    parser.add_argument("--expected-pairs", type=int, default=370)
    args = parser.parse_args()
    print(json.dumps(build_test_only_archive(args.source_archive, args.output_archive,
                                             expected_pairs=args.expected_pairs),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
