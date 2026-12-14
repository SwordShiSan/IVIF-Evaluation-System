import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from scripts.prepare_flc_rural_dataset import prepare


class PrepareFlcRuralDatasetTests(unittest.TestCase):
    def _png_bytes(self, pixels):
        buffer = io.BytesIO()
        Image.fromarray(pixels).save(buffer, format="PNG")
        return buffer.getvalue()

    def _make_source(self, root: Path, mismatch=False):
        metadata = root / "FLC-Rural"
        (metadata / "metadata").mkdir(parents=True)
        (metadata / "labels" / "test").mkdir(parents=True)
        (metadata / "metadata" / "split_test.txt").write_text(
            "s15_000001\ns16_000002\n", encoding="utf-8")
        with (metadata / "metadata" / "scenario_manifest.csv").open(
                "w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=[
                "image_stem", "split", "scenario_id", "scenario_name", "place_id",
                "conditions", "legacy_scenario_name",
            ])
            writer.writeheader()
            for sample_id, site in (("s15_000001", "15"), ("s16_000002", "16")):
                writer.writerow({"image_stem": sample_id, "split": "test", "scenario_id": site,
                                 "scenario_name": f"scene_{site}", "place_id": site,
                                 "conditions": "night", "legacy_scenario_name": "legacy"})
        with (metadata / "metadata" / "alignment_quality.csv").open(
                "w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=[
                "image_stem", "split", "scenario_id", "residual_px", "dx_px", "dy_px",
                "ecc_cc", "reliable", "quality_flag",
            ])
            writer.writeheader()
            writer.writerows([
                {"image_stem": "s15_000001", "split": "test", "scenario_id": "15",
                 "residual_px": "2.5", "dx_px": "1.2", "dy_px": "-1.0",
                 "ecc_cc": "0.8", "reliable": "1", "quality_flag": "0"},
                {"image_stem": "s16_000002", "split": "test", "scenario_id": "16",
                 "residual_px": "", "dx_px": "5.0", "dy_px": "4.0",
                 "ecc_cc": "0.3", "reliable": "1", "quality_flag": "1"},
            ])
        (metadata / "labels" / "test" / "s15_000001.txt").write_text(
            "0 0.5 0.5 0.25 0.25\n1 0.2 0.3 0.1 0.2\n", encoding="utf-8")
        (metadata / "labels" / "test" / "s16_000002.txt").write_text("", encoding="utf-8")

        rgb_archive = root / "test_rgb.zip"
        thermal_archive = root / "test_ir.zip"
        rgb_pixels = np.zeros((480, 680, 3), dtype=np.uint8)
        thermal_pixels = np.zeros((480, 680), dtype=np.uint16)
        thermal_pixels[0, 0] = 65535
        thermal_pixels[0, 1] = 32768
        with zipfile.ZipFile(rgb_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for sample_id in ("s15_000001", "s16_000002"):
                archive.writestr(f"FLC-Rural/images/test/rgb/{sample_id}.png",
                                 self._png_bytes(rgb_pixels))
        with zipfile.ZipFile(thermal_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            names = ["s15_000001", "s16_000002"]
            if mismatch:
                names[1] = "s16_extra"
            for sample_id in names:
                archive.writestr(f"FLC-Rural/images/test/ir/{sample_id}.png",
                                 self._png_bytes(thermal_pixels))
        checksums = root / "SHA256SUMS.txt"
        checksum_rows = [
            f"{hashlib.sha256(rgb_archive.read_bytes()).hexdigest()}  {rgb_archive.name}",
            f"{hashlib.sha256(thermal_archive.read_bytes()).hexdigest()}  {thermal_archive.name}",
        ]
        checksums.write_text("\n".join(checksum_rows) + "\n", encoding="utf-8")
        staging = root / "staging"
        staging.mkdir()
        return rgb_archive, thermal_archive, metadata, checksums, staging

    def test_prepares_official_test_pairs_and_normalizes_16bit_thermal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self._make_source(root)
            report = prepare(*args, output_name="prepared")

            output = args[-1] / "prepared"
            self.assertEqual(report["prepared_pairs"], 2)
            self.assertEqual(report["pairs_with_boxes"], 1)
            self.assertEqual(report["box_count"], 2)
            self.assertEqual(report["class_box_counts"], {"animal": 1, "human": 1})
            self.assertEqual(report["thermal_16bit_to_8bit_count"], 2)
            self.assertEqual(report["alignment_quality_flagged_count"], 1)
            self.assertEqual(report["alignment_residual_measurement_count"], 1)
            self.assertEqual(report["alignment_residual_missing_count"], 1)
            self.assertEqual(report["mean_alignment_residual_px"], 2.5)
            thermal = np.asarray(Image.open(output / "test" / "flc-rural" / "inf" / "s15_000001.png"))
            self.assertEqual(thermal[0, 0], 255)
            self.assertEqual(thermal[0, 1], 128)
            config = json.loads((output / "dataset-import.json").read_text(encoding="utf-8"))
            self.assertEqual(config["protocol"]["label_format"], "yolo")
            self.assertEqual(config["protocol"]["classes"], ["human", "animal"])
            self.assertEqual(config["protocol"]["allowed_metrics"], ["fusion", "iqa"])
            self.assertNotIn("detection", config["protocol"]["allowed_metrics"])
            with (output / "source-map.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows[0]["alignment_residual_px"], "2.5")
            self.assertIn("uint16 linear scale", rows[0]["thermal_transform"])
            self.assertTrue((output / "test" / "flc-rural" / "labels" / "s16_000002.txt").is_file())

    def test_rejects_archive_sample_keys_that_do_not_match_official_test_split(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self._make_source(root, mismatch=True)
            with self.assertRaisesRegex(ValueError, "Archive sample IDs do not match"):
                prepare(*args, output_name="prepared")
            self.assertFalse((args[-1] / "prepared").exists())


if __name__ == "__main__":
    unittest.main()
