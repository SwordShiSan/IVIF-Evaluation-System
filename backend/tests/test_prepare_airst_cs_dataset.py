import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from scripts.prepare_airst_cs_dataset import build_test_only_archive


class PrepareAirstCsDatasetTests(unittest.TestCase):
    def _image_bytes(self, color):
        import io
        stream = io.BytesIO()
        Image.fromarray(np.full((8, 10, 3), color, dtype=np.uint8)).save(stream, format="PNG")
        return stream.getvalue()

    def _source(self, path, labels_equal=True, class_id=0, include_train=True):
        label = f"{class_id} 0.5 0.5 0.2 0.2\n".encode()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for modality in ("infrared", "visible"):
                archive.writestr(
                    f"AIRST-CS/AIRST-CS/images/{modality}/test/000001.png",
                    self._image_bytes(10 if modality == "infrared" else 20),
                )
                modality_label = label if labels_equal or modality == "infrared" else b""
                archive.writestr(
                    f"AIRST-CS/AIRST-CS/labels/{modality}/test/000001.txt",
                    modality_label,
                )
            if include_train:
                archive.writestr(
                    "AIRST-CS/AIRST-CS/images/infrared/train/SHOULD_NOT_COPY.png",
                    self._image_bytes(1),
                )

    def test_builds_only_test_files_and_preserves_label_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source.zip", root / "test-only.zip"
            self._source(source)
            report = build_test_only_archive(source, output, expected_pairs=1,
                                             expected_size=(10, 8))
            self.assertEqual(report["prepared_pairs"], 1)
            self.assertEqual(report["excluded_samples"], [])
            self.assertEqual(report["source_class_id_box_counts"], {"0": 1, "1": 0})
            with zipfile.ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                names = archive.namelist()
                self.assertFalse(any("/train/" in f"/{name}" or "/val/" in f"/{name}"
                                     for name in names))
                self.assertEqual(sum("/inf/" in name for name in names), 1)
                config = json.loads(archive.read(
                    "airst-cs-prepared/dataset-import.json"))
                self.assertEqual(config["protocol"]["allowed_metrics"], ["fusion", "iqa"])
                self.assertEqual(config["protocol"]["classes"], ["car", "ship"])
                self.assertEqual(config["scopes"][0]["scope"], "test")

    def test_excludes_one_copy_of_exact_duplicate_pairs_with_annotated_reason(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source.zip", root / "test-only.zip"
            first = b"1 0.5 0.5 0.2 0.2\n"
            second = b"1 0.51 0.5 0.2 0.2\n"
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
                for modality in ("infrared", "visible"):
                    payload = self._image_bytes(10 if modality == "infrared" else 20)
                    for sample_id, label in (("000001", first), ("000002", second)):
                        archive.writestr(
                            f"AIRST-CS/AIRST-CS/images/{modality}/test/{sample_id}.png",
                            payload,
                        )
                        archive.writestr(
                            f"AIRST-CS/AIRST-CS/labels/{modality}/test/{sample_id}.txt",
                            label,
                        )
            report = build_test_only_archive(source, output, expected_pairs=2,
                                             expected_size=(10, 8))
            self.assertEqual(report["prepared_pairs"], 2)
            self.assertEqual(report["evaluable_pairs"], 1)
            self.assertEqual(report["excluded_samples"][0]["sample_id"], "000002")
            self.assertIn("different box annotations",
                          report["excluded_samples"][0]["reason"])
            self.assertEqual(report["exact_duplicate_pair_groups"][0]["kept_sample_id"],
                             "000001")
            with zipfile.ZipFile(output) as archive:
                config = json.loads(archive.read(
                    "airst-cs-prepared/dataset-import.json"))
                self.assertEqual(config["exclusions"][0]["sample_id"], "000002")
                self.assertEqual(sum("/inf/" in name for name in archive.namelist()), 2)

    def test_rejects_mismatched_modality_labels(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source.zip", root / "test-only.zip"
            self._source(source, labels_equal=False)
            with self.assertRaisesRegex(ValueError, "labels differ"):
                build_test_only_archive(source, output, expected_pairs=1,
                                        expected_size=(10, 8))
            self.assertFalse(output.exists())

    def test_rejects_malformed_or_out_of_protocol_class_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "source.zip", root / "test-only.zip"
            self._source(source, class_id=2)
            with self.assertRaisesRegex(ValueError, "Unexpected class ID"):
                build_test_only_archive(source, output, expected_pairs=1,
                                        expected_size=(10, 8))
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
