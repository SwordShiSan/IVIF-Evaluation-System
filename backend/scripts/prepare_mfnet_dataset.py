"""Select and normalize only the official MFNet test split from author-hosted Drive files.

The source stores images and masks as individual files. This importer reads the
author's ``test.txt`` and folder metadata, then requests only those test images
and labels. It never downloads train/validation image bytes.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from PIL import Image, UnidentifiedImageError


SOURCE_URL = "https://www.mi.t.u-tokyo.ac.jp/projects/mil_multispectral/index.html"
TEST_INDEX = ("0B7Loi-7ye3pPSlp1TzFkaS0zVkE", "0-tFT210fW8OEJfPey6Yx8IQ")
BLACKLIST_INDEX = ("0B7Loi-7ye3pPYTQ4ZThoc3c5Mnc", "0-JZYbVwAndcTBafzy9RnX8Q")
IMAGES_FOLDER = "1QE3xytmOJ-zNGUobJyFP_J0JatxszjR3"
LABELS_FOLDER = "1pdUFrIgpuVOkE2yOW6Xpo641Q9ES5W-y"
CLASSES = ["unlabeled", "car", "person", "bike", "curve", "car_stop",
           "guardrail", "color_cone", "bump"]
USER_AGENT = "IVIF-Evaluation-System/1.0 (test-split-only intake)"
MAX_FILE_BYTES = 32 * 1024 * 1024


class DriveFolderParser(HTMLParser):
    """Read file IDs, resource keys, and names from Drive's public folder view."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.current = None
        self.depth = 0
        self.reading_title = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "div" and self.current is None and "flip-entry" in classes:
            entry_id = attrs.get("id", "")
            if entry_id.startswith("entry-"):
                self.current = {"entry_id": entry_id[6:], "href": "", "name": ""}
                self.depth = 1
            return
        if self.current is None:
            return
        if tag == "div":
            self.depth += 1
            if "flip-entry-title" in classes:
                self.reading_title = True
        elif tag == "a" and not self.current["href"]:
            self.current["href"] = attrs.get("href", "")

    def handle_endtag(self, tag):
        if self.current is None or tag != "div":
            return
        if self.reading_title:
            self.reading_title = False
        self.depth -= 1
        if self.depth == 0:
            parsed = urlparse(self.current["href"])
            query = parse_qs(parsed.query)
            file_id = self.current["entry_id"]
            resource_key = (query.get("resourcekey") or [""])[0]
            name = self.current["name"].strip()
            if name:
                self.rows.append({"name": name, "file_id": file_id,
                                  "resource_key": resource_key})
            self.current = None

    def handle_data(self, data):
        if self.current is not None and self.reading_title:
            self.current["name"] += data


def _request(url: str, *, max_bytes: int | None = None) -> bytes:
    last_error = None
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=45) as response:
                data = response.read((max_bytes or MAX_FILE_BYTES) + 1)
            if max_bytes is not None and len(data) > max_bytes:
                raise ValueError(f"Response exceeds the {max_bytes} byte limit")
            if not data:
                raise ValueError("Empty response")
            return data
        except Exception as error:  # retry only bounded network/read failures
            last_error = error
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to read author-hosted file after 3 attempts: {last_error}")


def _drive_file_url(file_id: str, resource_key: str = "") -> str:
    query = f"export=download&id={quote(file_id)}"
    if resource_key:
        query += f"&resourcekey={quote(resource_key)}"
    return f"https://drive.google.com/uc?{query}"


def _read_text_asset(asset: tuple[str, str]) -> str:
    return _request(_drive_file_url(*asset), max_bytes=2 * 1024 * 1024).decode("utf-8-sig")


def _test_ids() -> list[str]:
    ids = [line.strip() for line in _read_text_asset(TEST_INDEX).splitlines() if line.strip()]
    if len(ids) != 393 or len(set(ids)) != 393:
        raise ValueError(f"Official MFNet test.txt expected 393 unique IDs; found {len(ids)}")
    blacklisted = {line.strip() for line in _read_text_asset(BLACKLIST_INDEX).splitlines()
                   if line.strip()}
    overlap = sorted(set(ids) & blacklisted)
    if overlap:
        raise ValueError("Official test split includes samples listed in black_list.txt: "
                         + ", ".join(overlap[:20]))
    return ids


def _folder_files(folder_id: str) -> dict[str, dict[str, str]]:
    page_url = f"https://drive.google.com/embeddedfolderview?id={quote(folder_id)}#list"
    data = _request(page_url, max_bytes=32 * 1024 * 1024).decode("utf-8", errors="replace")
    parser = DriveFolderParser()
    parser.feed(data)
    index = {}
    duplicates = set()
    for row in parser.rows:
        stem = Path(row["name"]).stem.casefold()
        if stem in index:
            duplicates.add(stem)
        index[stem] = row
    if duplicates:
        raise ValueError("Duplicate names in author Drive folder: " + ", ".join(sorted(duplicates)[:10]))
    if not index:
        raise ValueError(f"No file entries found in author Drive folder {folder_id}")
    return index


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _download_pair(sample_id: str, image_record: dict, label_record: dict,
                   output: Path) -> dict:
    image_bytes = _request(_drive_file_url(image_record["file_id"], image_record["resource_key"]))
    label_bytes = _request(_drive_file_url(label_record["file_id"], label_record["resource_key"]))
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            if source.mode != "RGBA" or len(source.getbands()) != 4:
                raise ValueError(f"{sample_id}: expected author RGB-T PNG in RGBA mode, found {source.mode}")
            if source.size != (640, 480):
                raise ValueError(f"{sample_id}: expected 640x480 image, found {source.size}")
            red, green, blue, thermal = source.split()
            visible = Image.merge("RGB", (red, green, blue))
            infrared = thermal.copy()
        with Image.open(BytesIO(label_bytes)) as label_source:
            label_source.load()
            if label_source.size != (640, 480) or len(label_source.getbands()) != 1:
                raise ValueError(f"{sample_id}: expected a 640x480 single-channel mask, found "
                                 f"{label_source.mode} {label_source.size}")
            # For palette masks, array pixels are class indices; do not convert via RGB colors.
            raw = label_source.tobytes()
            label = Image.frombytes("L", label_source.size, raw)
            values = set(label.getdata())
            if not values <= set(range(len(CLASSES))):
                raise ValueError(f"{sample_id}: unexpected MFNet mask values {sorted(values - set(range(len(CLASSES))))}")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError(f"{sample_id}: invalid image or label bytes") from error

    for folder, image in (("test/vis", visible), ("test/inf", infrared), ("test/labels", label)):
        target = output / folder / f"{sample_id}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, format="PNG", optimize=False)
    return {"sample_id": sample_id, "width": 640, "height": 480,
            "source_image_sha256": _sha256(image_bytes),
            "source_label_sha256": _sha256(label_bytes),
            "image_file_id": image_record["file_id"],
            "label_file_id": label_record["file_id"],
            "present_label_ids": sorted(values)}


def _build_config(output_name: str) -> dict:
    return {
        "dataset_id": "mfnet",
        "name": "MFNet RGB-T Semantic Segmentation Dataset (official test split)",
        "source_dir": output_name,
        "source_url": SOURCE_URL,
        "use_terms": "The author-hosted dataset page does not state a separate image-data license. "
                     "Keep this copy for the project's internal academic evaluation; do not redistribute it.",
        "lineage": [
            "MFNet: Towards Real-Time Semantic Segmentation for Autonomous Vehicles with Multi-Spectral Scenes (IROS 2017)",
            "Only the 393 IDs declared in the author-hosted test.txt were fetched; train and val image bytes were not requested.",
            "Each author RGBA PNG stores RGB in channels 0-2 and thermal in channel 3; labels preserve source class IDs.",
            "MFNet and MSRS have related source lineage; do not treat this split as an independent acquisition domain without overlap analysis.",
        ],
        "protocol": {"allowed_metrics": ["fusion", "iqa", "segmentation"],
                     "label_format": "mask", "classes": CLASSES, "ignore_ids": [0]},
        "default_scope": "test",
        "scopes": [{"scope": "test", "condition": None,
                    "infrared_dir": "test/inf", "visible_dir": "test/vis",
                    "label_dir": "test/labels"}],
        "exclusions": [],
    }


def prepare(staging_root: Path, output_name: str, *, workers: int = 6,
            validate_only: bool = False, smoke_only: bool = False) -> dict:
    staging_root = staging_root.resolve(strict=True)
    if not output_name or output_name in {".", ".."} or "/" in output_name or "\\" in output_name:
        raise ValueError("output_name must be one directory name")
    test_ids = _test_ids()
    image_files = _folder_files(IMAGES_FOLDER)
    label_files = _folder_files(LABELS_FOLDER)
    missing = [{"sample_id": sample_id,
                "image_missing": sample_id.casefold() not in image_files,
                "label_missing": sample_id.casefold() not in label_files}
               for sample_id in test_ids
               if sample_id.casefold() not in image_files or sample_id.casefold() not in label_files]
    report = {"dataset_id": "mfnet", "official_scope": "test",
              "test_index_sha256": _sha256("\n".join(test_ids).encode()),
              "test_samples": len(test_ids), "image_file_count_in_author_folder": len(image_files),
              "label_file_count_in_author_folder": len(label_files),
              "blacklist_overlap": 0, "train_validation_image_bytes_requested": 0,
              "missing_test_assets": len(missing), "missing_test_asset_examples": missing[:20],
              "test_id_examples": test_ids[:8],
              "image_name_examples": sorted(image_files)[:8],
              "label_name_examples": sorted(label_files)[:8]}
    if validate_only:
        return report
    if missing:
        raise ValueError(f"Author Drive is missing test files: {missing[:20]}")

    destination = staging_root / output_name
    if destination.exists():
        raise FileExistsError(f"Output directory already exists: {destination}")
    temporary = staging_root / f".mfnet-{hashlib.sha256(output_name.encode()).hexdigest()[:12]}.tmp"
    if temporary.exists():
        raise FileExistsError(f"Temporary directory already exists: {temporary}")
    temporary.mkdir()
    chosen_ids = test_ids[:1] if smoke_only else test_ids
    futures = {}
    rows = []
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 12))) as pool:
            for sample_id in chosen_ids:
                futures[pool.submit(_download_pair, sample_id,
                                    image_files[sample_id.casefold()],
                                    label_files[sample_id.casefold()], temporary)] = sample_id
            for future in as_completed(futures):
                rows.append(future.result())
        rows.sort(key=lambda item: item["sample_id"])
        report.update({"downloaded_test_samples": len(rows),
                       "only_one_test_sample_smoke": bool(smoke_only),
                       "retained_training_images": 0,
                       "source_image_bytes": sum((temporary / f"test/vis/{row['sample_id']}.png").stat().st_size
                                                  + (temporary / f"test/inf/{row['sample_id']}.png").stat().st_size
                                                  for row in rows),
                       "retained_label_bytes": sum((temporary / f"test/labels/{row['sample_id']}.png").stat().st_size
                                                   for row in rows)})
        with (temporary / "source-map.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        if smoke_only:
            report["sample_id"] = rows[0]["sample_id"]
            shutil.rmtree(temporary)
            return report
        (temporary / "dataset-import.json").write_text(
            json.dumps(_build_config(output_name), ensure_ascii=False, indent=2), encoding="utf-8")
        (temporary / "preparation-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(destination)
        report["prepared_dir"] = output_name
        return report
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--output-name", default="mfnet-test-v1")
    parser.add_argument("--workers", type=int, default=6)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--validate-only", action="store_true")
    mode.add_argument("--smoke-only", action="store_true",
                      help="download and validate one official test sample, then delete it")
    args = parser.parse_args()
    print(json.dumps(prepare(args.staging_root, args.output_name, workers=args.workers,
                             validate_only=args.validate_only, smoke_only=args.smoke_only),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
