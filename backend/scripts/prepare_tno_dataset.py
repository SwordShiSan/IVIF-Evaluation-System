"""Prepare a reproducible, filename-audited static-pair slice from TNO v2.

This is a source-specific preparation helper, not a claim that every frame in
the multiband archive is included. Video-sequence folders and modality sets
without an unambiguous same-scene pair are left out and recorded in the map.
The generated folder can be selected by the generic dataset manager.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import stat
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from PIL import Image, UnidentifiedImageError


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
IR_TOKENS = {"ir", "lwir", "tir", "thermal"}
VIS_TOKENS = {"vis", "rgb", "photo"}
MODALITY_DIRECTORIES = {"dhv", "rgb", "visible", "vis", "thermal", "ir", "infrared"}
SOURCE_URL = "https://figshare.com/articles/dataset/TNO_Image_Fusion_Dataset/1008029"
USE_TERMS = "TNO Figshare v2; CC BY 4.0; attribute TNO, Soesterberg, The Netherlands; cite DOI 10.6084/m9.figshare.1008029.v2. Research use as stated by the dataset author."


def _tokens(filename: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", Path(filename).stem.lower()))


def _is_modality_directory(path: PurePosixPath) -> bool:
    return any(part.casefold() in MODALITY_DIRECTORIES for part in path.parts)


def _score(filename: str, family: str) -> tuple[int, str]:
    tokens = _tokens(filename)
    if family == "ir":
        score = 0 if "lwir" in tokens or "thermal" in tokens else 1 if "ir" in tokens else 2
        if "nir" in tokens:
            score += 10
    else:
        # Prefer explicit modality labels over scene-name fragments and generic
        # camera exports such as ``photo.bmp``. TNO's ``heather`` scene includes
        # both ``hei_vis-rg`` and ``VIS_hei_vis_r``; the latter is the explicitly
        # labelled visible input.
        stem_tokens = list(re.findall(r"[a-z0-9]+", Path(filename).stem.lower()))
        score = (0 if stem_tokens and stem_tokens[0] == "vis" else
                 1 if stem_tokens and stem_tokens[-1] == "vis" else
                 2 if "vis" in tokens else
                 3 if "rgb" in tokens else 4)
        if "ref" in tokens:
            score += 10
    return score, filename.casefold()


def _classify(filename: str, family: str) -> bool:
    tokens = set(re.findall(r"[a-z0-9]+", Path(filename).stem.lower()))
    ordered = list(re.findall(r"[a-z0-9]+", Path(filename).stem.lower()))
    wanted, opposite = ((IR_TOKENS, VIS_TOKENS) if family == "ir"
                        else (VIS_TOKENS, IR_TOKENS))
    # Prefer explicit modality labels at the beginning or end of a filename.
    # TNO has infrared ``IR_hei_vis_g.bmp`` where the scene identifier itself
    # contains ``vis``; it must not be treated as a visible source.
    first = ordered[0] if ordered else ""
    last = ordered[-1] if ordered else ""
    wanted_anchored = first in wanted or last in wanted
    opposite_anchored = first in opposite or last in opposite
    if wanted_anchored:
        return True
    if opposite_anchored:
        return False
    return bool(tokens & wanted) and not bool(tokens & opposite)


def _system(path: PurePosixPath) -> str:
    root = path.parts[1].casefold() if len(path.parts) > 1 else "unknown"
    return {
        "athena_images": "athena",
        "dhv_images": "dhv",
        "fel_images": "fel",
        "triclobs_images": "triclobs",
        "tank": "tank",
    }.get(root, re.sub(r"[^a-z0-9]+", "-", root).strip("-") or "unknown")


def _sample_id(relative_directory: PurePosixPath) -> str:
    # A sample is uniquely identified by its source scene directory. Omitting
    # verbose sensor filenames keeps versioned Windows worker staging paths
    # below MAX_PATH while retaining a stable suffix for collision resistance.
    original = "--".join(relative_directory.parts[1:])
    readable = re.sub(r"[^A-Za-z0-9_-]+", "-", original).strip("-").lower()[:36]
    digest = hashlib.sha256(original.encode("utf-8")).hexdigest()[:10]
    return f"{readable or 'scene'}-{digest}"


def _image_size(data: bytes, member: str) -> tuple[int, int]:
    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            return image.size
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError(f"Unreadable image in source archive: {member}") from error


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def prepare(archive_path: Path, staging_root: Path, output_name: str) -> dict:
    archive_path = archive_path.resolve(strict=True)
    staging_root = staging_root.resolve(strict=True)
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    output = staging_root / output_name
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    temporary = staging_root / f".tno-prepare-{hashlib.sha256(str(archive_path).encode()).hexdigest()[:10]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary preparation directory already exists: {temporary}")

    try:
        with ZipFile(archive_path) as zipped:
            infos = zipped.infolist()
            if len(infos) > 10_000 or sum(item.file_size for item in infos) > 4 * 1024**3:
                raise ValueError("TNO archive exceeds preparation limits")
            by_directory: dict[PurePosixPath, list[str]] = {}
            seen_members = set()
            for info in infos:
                name = info.filename.rstrip("/")
                if info.is_dir():
                    continue
                path = PurePosixPath(name)
                if (stat.S_ISLNK(info.external_attr >> 16) or path.is_absolute() or "\\" in name
                        or any(part in {"", ".", ".."} for part in path.parts)
                        or name in seen_members):
                    raise ValueError(f"Unsafe or duplicate archive member: {name}")
                seen_members.add(name)
                if path.suffix.lower() in IMAGE_SUFFIXES:
                    by_directory.setdefault(path.parent, []).append(name)

            temporary.mkdir()
            map_path = temporary / "source-map.csv"
            rows = []
            exclusions = []
            counts = {}
            for directory, members in sorted(by_directory.items(), key=lambda item: item[0].as_posix().casefold()):
                if _is_modality_directory(directory):
                    continue
                ir = sorted((Path(member).name for member in members if _classify(member, "ir")),
                            key=lambda name: _score(name, "ir"))
                vis = sorted((Path(member).name for member in members if _classify(member, "vis")),
                             key=lambda name: _score(name, "vis"))
                if not ir and not vis:
                    continue
                system = _system(directory)
                sample_id = _sample_id(directory)
                condition_root = temporary / "test" / system
                ir_dir, vis_dir = condition_root / "inf", condition_root / "vis"
                ir_dir.mkdir(parents=True, exist_ok=True)
                vis_dir.mkdir(parents=True, exist_ok=True)
                if len(ir) != 1 or len(vis) != 1:
                    # Preserve the alternatives and the actual selected member so
                    # a curator can audit modality mapping before publication.
                    selection = (f"selected IR={ir[0] if ir else ''}; "
                                 f"VIS={vis[0] if vis else ''}; "
                                 f"all IR={ir}; all VIS={vis}")
                else:
                    selection = "unique modality pair"
                ir_member = next((name for name in members if Path(name).name == ir[0]), None) if ir else None
                vis_member = next((name for name in members if Path(name).name == vis[0]), None) if vis else None
                ir_size = vis_size = None
                reason = ""
                ir_data = vis_data = None
                if ir_member:
                    ir_data = zipped.read(ir_member)
                    ir_size = _image_size(ir_data, ir_member)
                if vis_member:
                    vis_data = zipped.read(vis_member)
                    vis_size = _image_size(vis_data, vis_member)
                if not ir_member or not vis_member:
                    reason = "TNO v2 same-directory pair is incomplete"
                elif ir_size != vis_size:
                    reason = f"Source image dimensions differ: IR={ir_size}, VIS={vis_size}"
                if ir_data is not None:
                    (ir_dir / f"{sample_id}{Path(ir_member).suffix.lower()}").write_bytes(ir_data)
                if vis_data is not None:
                    (vis_dir / f"{sample_id}{Path(vis_member).suffix.lower()}").write_bytes(vis_data)
                if reason:
                    exclusions.append({"scope": "test", "condition": system,
                                       "sample_id": sample_id, "reason": reason})
                counts[system] = counts.get(system, 0) + 1
                rows.append({
                    "sample_id": sample_id, "condition": system,
                    "source_directory": directory.as_posix(), "infrared_member": ir_member or "",
                    "visible_member": vis_member or "", "infrared_size": str(ir_size or ""),
                    "visible_size": str(vis_size or ""), "exclusion_reason": reason,
                    "selection_note": selection,
                })

        with map_path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]) if rows else ["sample_id"])
            writer.writeheader()
            writer.writerows(rows)
        source_config = {
            "dataset_id": "tno", "name": "TNO Image Fusion Dataset v2 (curated static pairs)",
            "source_dir": output_name, "source_url": SOURCE_URL, "use_terms": USE_TERMS,
            "lineage": ["TNO Image Fusion Dataset, Figshare v2, DOI 10.6084/m9.figshare.1008029.v2",
                        "Curated by prepare_tno_dataset.py from same-directory static image scenes",
                        "Video sequence directories and ambiguous cross-directory pairs are not included"],
            "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                         "classes": [], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": condition,
                        "infrared_dir": f"test/{condition}/inf", "visible_dir": f"test/{condition}/vis",
                        "label_dir": None}
                       for condition in sorted(counts)],
            "exclusions": exclusions,
        }
        (temporary / "dataset-import.json").write_text(
            json.dumps(source_config, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"dataset_id": "tno", "source_archive": archive_path.name,
                  "source_archive_sha256": _sha256_file(archive_path),
                  "source_archive_bytes": archive_path.stat().st_size,
                  "candidate_static_samples": len(rows), "sample_counts_by_system": counts,
                  "explicit_exclusion_count": len(exclusions),
                  "paired_samples_expected": len(rows) - len(exclusions),
                  "limitations": ["This is a curated static-scene subset, not the full multiband/video collection.",
                                  "Same-directory filename modality selection is recorded in source-map.csv.",
                                  "Check source-map.csv before publishing the release."]}
        (temporary / "preparation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        return report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="tno-v2-prepared")
    args = parser.parse_args()
    report = prepare(args.archive, args.staging_root, args.output_name)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
