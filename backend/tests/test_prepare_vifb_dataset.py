import csv
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.prepare_vifb_dataset import prepare


class VifbPreparationTests(unittest.TestCase):
    def test_prepares_21_exact_pairs_with_reproducible_mapping(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            staging = root / "staging"
            (source / "input" / "IR").mkdir(parents=True)
            (source / "input" / "VI").mkdir(parents=True)
            staging.mkdir()
            for index in range(21):
                name = f"scene-{index:02d}.jpg"
                Image.new("L", (8, 6), index).save(source / "input" / "IR" / name)
                Image.new("RGB", (8, 6), (index, index, index)).save(source / "input" / "VI" / name)

            report = prepare(source, staging, "vifb")
            self.assertEqual(report["paired_test_samples"], 21)
            config = (staging / "vifb" / "dataset-import.json").read_text(encoding="utf-8")
            self.assertIn('"dataset_id": "vifb"', config)
            self.assertEqual(len(list((staging / "vifb" / "test" / "vifb" / "inf").iterdir())), 21)
            with (staging / "vifb" / "source-map.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 21)

    def test_rejects_pairing_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            staging = root / "staging"
            (source / "input" / "IR").mkdir(parents=True)
            (source / "input" / "VI").mkdir(parents=True)
            staging.mkdir()
            Image.new("L", (8, 6)).save(source / "input" / "IR" / "only-ir.jpg")
            with self.assertRaisesRegex(ValueError, "pairing mismatch"):
                prepare(source, staging, "vifb")
            self.assertFalse((staging / "vifb").exists())


if __name__ == "__main__":
    unittest.main()
