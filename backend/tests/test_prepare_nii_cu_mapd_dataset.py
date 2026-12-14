import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from io import BytesIO

from PIL import Image

from scripts.prepare_nii_cu_mapd_dataset import prepare


def png_bytes(mode, size, color):
    stream = BytesIO()
    Image.new(mode, size, color).save(stream, format="PNG")
    return stream.getvalue()


class NiiCuMapdPreparationTests(unittest.TestCase):
    def make_archive(self, path, mismatch=False, resize=False):
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for sample_id in ("frame-001", "frame-002"):
                visible_size = (18, 14) if resize and sample_id == "frame-001" else (9, 7)
                size = (9, 7) if resize and sample_id == "frame-001" else visible_size
                if mismatch and sample_id == "frame-002":
                    size = (8, 7)
                archive.writestr(f"release/rgb-t/images/rgb/val/{sample_id}.png",
                                 png_bytes("RGB", visible_size, (25, 40, 55)))
                archive.writestr(f"release/rgb-t/images/thermal/val/{sample_id}.png",
                                 png_bytes("L", size, 90))
                archive.writestr(f"release/rgb-t/labels/val/{sample_id}.csv",
                                 "4.0\t2.0\t7.0\t6.0\t0\t1\t0\n")
            # The overlapping 4-channel data must not be included in the prepared release.
            archive.writestr("release/4-channel/images/rgb/val/frame-001.png",
                             png_bytes("RGB", (9, 7), (1, 2, 3)))
            archive.writestr("release/rgb-t/images/rgb/train/train-only.png",
                             png_bytes("RGB", (9, 7), (1, 2, 3)))

    def test_prepares_only_official_rgb_t_val_and_preserves_annotation_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "mapd.zip"
            staging = root / "staging"
            staging.mkdir()
            self.make_archive(archive)

            report = prepare(archive, staging, "mapd")

            self.assertEqual(report["prepared_pairs"], 2)
            self.assertEqual(report["pairs_with_boxes"], 2)
            self.assertEqual(report["annotation_rows"], 2)
            output = staging / "mapd"
            self.assertEqual(len(list((output / "val" / "nii-cu-mapd" / "inf").iterdir())), 2)
            self.assertFalse((output / "val" / "nii-cu-mapd" / "inf" / "train-only.png").exists())
            config = json.loads((output / "dataset-import.json").read_text(encoding="utf-8"))
            self.assertEqual(config["protocol"]["allowed_metrics"], ["fusion", "iqa"])
            self.assertIsNone(config["protocol"]["label_format"])
            self.assertEqual(config["scopes"][0]["scope"], "val")
            self.assertTrue(all(isinstance(item, str) and len(item) <= 200 for item in config["lineage"]))
            with (output / "source-map.csv").open(encoding="utf-8-sig") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["annotation_rows"], "1")
            self.assertEqual(len(rows[0]["annotation_sha256"]), 64)
            self.assertTrue((output / rows[0]["annotation_prepared"]).is_file())

    def test_rejects_unaligned_pair_and_cleans_temporary_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "mapd.zip"
            staging = root / "staging"
            staging.mkdir()
            self.make_archive(archive, mismatch=True)

            with self.assertRaisesRegex(ValueError, "aspect mismatch"):
                prepare(archive, staging, "mapd")

            self.assertFalse((staging / "mapd").exists())
            self.assertEqual(list(staging.iterdir()), [])

    def test_resamples_author_aligned_different_resolution_to_visible_grid(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "mapd.zip"
            staging = root / "staging"
            staging.mkdir()
            self.make_archive(archive, resize=True)

            report = prepare(archive, staging, "mapd")

            output = staging / "mapd"
            self.assertEqual(report["thermal_resampled_pairs"], 1)
            with Image.open(output / "val" / "nii-cu-mapd" / "inf" / "frame-001.png") as image:
                self.assertEqual(image.size, (18, 14))
            with (output / "source-map.csv").open(encoding="utf-8-sig") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["thermal_original_size"], "9x7")
            self.assertEqual(row["thermal_prepared_size"], "18x14")
            self.assertIn("BICUBIC", row["thermal_preparation"])


if __name__ == "__main__":
    unittest.main()
