import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from evaluation.dataset_assets import (
    AssetError,
    read_detection_label,
    read_image,
    read_segmentation_label,
)
from evaluation.datasets import DatasetSpec, build_manifest


class DatasetTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write_text(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def write_image(self, relative, *, size=(200, 100), mode="L", value=0):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with Image.new(mode, size, color=value) as image:
            if mode == "P":
                image.putpalette([255, 0, 0] * 256)
            image.save(path)
        return path

    def write_pair(self, directory, filename, ir="inf", vis="vis"):
        self.write_image(f"{directory}/{ir}/{filename}")
        self.write_image(f"{directory}/{vis}/{filename}")

    def test_yolo_boxes_use_original_pixel_coordinates(self):
        path = self.write_text("labels/0001.txt", "1 0.5 0.5 0.5 0.4\n")
        label = read_detection_label(
            self.root, "labels/0001.txt", image_size=(200, 100), num_classes=2
        )
        self.assertEqual(label["path"], "labels/0001.txt")
        self.assertEqual(label["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(label["boxes"], [{"class_id": 1, "xyxy": [50, 30, 150, 70]}])

    def test_yolo_empty_missing_and_invalid_are_distinct(self):
        self.write_text("empty.txt", "")
        self.assertEqual(
            read_detection_label(self.root, "empty.txt", image_size=(8, 8), num_classes=1)["boxes"],
            [],
        )
        with self.assertRaises(AssetError) as error:
            read_detection_label(self.root, "missing.txt", image_size=(8, 8), num_classes=1)
        self.assertEqual(error.exception.code, "missing_file")
        for record in ("1 0.5 0.5 1 1", "0 nan 0.5 1 1", "0 0.5 0.5 0 1", "0 1.1 0.5 1 1"):
            with self.subTest(record=record):
                self.write_text("bad.txt", record)
                with self.assertRaises(AssetError) as error:
                    read_detection_label(self.root, "bad.txt", image_size=(8, 8), num_classes=1)
                self.assertEqual(error.exception.code, "invalid_label")

    def test_indexed_png_keeps_class_ids_and_validates_ignore_rule(self):
        relative = "labels/mask.png"
        path = self.write_image(relative, size=(2, 1), mode="P", value=2)
        with Image.open(path) as source:
            source.load()
            source.putpixel((1, 0), 255)
            source.save(path)
        label = read_segmentation_label(
            self.root, relative, image_size=(2, 1), num_classes=3, ignore_ids=(255,)
        )
        self.assertEqual(label["class_ids"], [2, 255])
        with self.assertRaises(AssetError) as error:
            read_segmentation_label(self.root, relative, image_size=(2, 1), num_classes=3)
        self.assertEqual(error.exception.code, "invalid_label")
        with self.assertRaises(AssetError) as error:
            read_segmentation_label(
                self.root, relative, image_size=(2, 2), num_classes=3, ignore_ids=(255,)
            )
        self.assertEqual(error.exception.code, "size_mismatch")

    def test_rgb_mask_and_outside_path_are_rejected(self):
        self.write_image("rgb.png", mode="RGB")
        with self.assertRaises(AssetError) as error:
            read_segmentation_label(
                self.root, "rgb.png", image_size=(200, 100), num_classes=3,
            )
        self.assertEqual(error.exception.code, "invalid_label")
        with self.assertRaises(AssetError) as error:
            read_image(self.root, "../outside.png")
        self.assertEqual(error.exception.code, "unsafe_path")

    def test_manifest_keeps_planned_samples_with_missing_assets(self):
        self.write_text(
            "fixture/val.txt", "0001.png\n0001.png\n0002.png\n0003.png\n0004.png\n",
        )
        self.write_text("fixture/train.txt", "0004.png\n")
        self.write_pair("fixture", "0001.png")
        self.write_image("fixture/vis/0002.png")
        self.write_pair("fixture", "0003.png")
        self.write_pair("fixture", "0004.png")
        self.write_text("fixture/labels/0004.txt", "")
        spec = DatasetSpec(
            "fixture", "fixture", ("val",), classes=("person",), label_format="yolo"
        )
        manifest, report = build_manifest(self.root, spec)
        scope = manifest["scopes"]["val"]
        self.assertEqual(scope["planned_count"], 4)
        by_id = {sample["sample_id"]: sample for sample in scope["samples"]}
        self.assertEqual(set(by_id), {"0001", "0002", "0003", "0004"})
        self.assertEqual(by_id["0001"]["eligible_metrics"], [])
        self.assertEqual(by_id["0002"]["eligible_metrics"], [])
        self.assertEqual(set(by_id["0003"]["eligible_metrics"]), {"fusion", "iqa"})
        self.assertEqual(by_id["0004"]["eligible_metrics"], [])
        issue_keys = {(issue["code"], issue["sample_id"]) for issue in report["issues"]}
        self.assertIn(("duplicate_key", "0001"), issue_keys)
        self.assertIn(("missing_file", "0002"), issue_keys)
        self.assertIn(("missing_file", "0003"), issue_keys)
        self.assertIn(("split_overlap", "0004"), issue_keys)

    def test_conditions_preserve_duplicate_stems_as_separate_samples(self):
        for condition in ("llsn", "rhrn"):
            self.write_pair(f"fixture/{condition}/test", "001.png", ir="Infrared", vis="Visible")
        spec = DatasetSpec("fixture", "fixture", ("conditions",))
        manifest, report = build_manifest(self.root, spec)
        samples = manifest["scopes"]["test"]["samples"]
        self.assertEqual({sample["sample_id"] for sample in samples}, {"001"})
        self.assertEqual({sample["condition"] for sample in samples}, {"llsn", "rhrn"})
        self.assertEqual(len({sample["sample_key"] for sample in samples}), 2)
        self.assertTrue(all(sample["eligible_metrics"] == ["iqa"] for sample in samples))
        self.assertEqual(report["issues"], [])

    def test_cli_writes_five_catalogs_and_is_repeatable(self):
        for dataset in ("M3FD", "LLVIP", "FMB", "MSRS"):
            directory = f"data/{dataset}_test/{dataset}"
            self.write_text(f"{directory}/train.txt", "")
            self.write_text(f"{directory}/val.txt", "01.png\n02.png\n")
            for filename in ("01.png", "02.png"):
                self.write_pair(directory, filename)
                stem = Path(filename).stem
                if dataset in {"M3FD", "LLVIP"}:
                    self.write_text(f"{directory}/labels/{stem}.txt", "")
                else:
                    self.write_image(f"{directory}/labels/{filename}")
            self.write_pair(f"{directory}/test", "01.png")
        self.write_image("data/LLVIP_test/LLVIP/test/vis/01.png", value=1)
        for condition in ("llsn", "rhrn"):
            self.write_pair(
                f"data/DDL-12_test/DDL-12/{condition}/test", "01.png",
                ir="Infrared", vis="Visible",
            )

        backend = Path(__file__).resolve().parents[1]
        outputs = []
        for output_name in ("first", "second"):
            output_dir = self.root / output_name
            result = subprocess.run(
                [
                    sys.executable, "-B", "-m", "evaluation.datasets",
                    "--data-root", str(self.root / "data"), "--output", str(output_dir),
                ],
                cwd=backend, capture_output=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append({path.name: path.read_bytes() for path in output_dir.glob("*.json")})

        expected = {
            "m3fd.json", "llvip.json", "fmb.json", "msrs.json", "ddl-12.json",
            "validation-report.json",
        }
        self.assertEqual(set(outputs[0]), expected)
        self.assertEqual(outputs[0], outputs[1])
        manifest = json.loads(outputs[0]["llvip.json"])
        self.assertEqual(manifest["scopes"]["val"]["planned_count"], 2)
        self.assertEqual(manifest["scopes"]["test"]["planned_count"], 1)
        report = json.loads(outputs[0]["validation-report.json"])
        llvip = report["datasets"]["llvip"]
        self.assertEqual(llvip["manifest_sha256"], manifest["manifest_sha256"])
        self.assertEqual(
            llvip["scope_difference"],
            {
                "common_count": 1,
                "val_only": ["02"],
                "test_only": [],
                "different_image_bytes": {"infrared": [], "visible": ["01"]},
            },
        )


if __name__ == "__main__":
    unittest.main()
