from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from evaluation.auxiliary_assets import attach_auxiliary_inputs, load_input_auxiliary_manifest, stage_auxiliary_input
from evaluation.run_inputs import RunInputError
from evaluation.training import with_configured_training
from scripts.build_segmif_auxiliary import build


class SegMiFAuxiliaryTests(unittest.TestCase):
    def test_only_cataloged_masks_are_copied_and_both_modes_are_verified(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / "masks", root / "aux"
            source.mkdir()
            Image.new("L", (4, 3), 30).save(source / "001.png")
            Image.new("RGB", (4, 3), (10, 20, 30)).save(source / "002.png")
            Image.new("L", (4, 3), 90).save(source / "training.png")
            samples = [{"sample_key": f"fmb/v/test/{i:03}", "sample_id": f"{i:03}",
                        "visible": {"path": f"test/vis/{i:03}.png", "sha256": str(i) * 64,
                                    "width": 4, "height": 3}} for i in (1, 2)]
            manifest = {"dataset_id": "fmb", "manifest_sha256": "catalog", "scopes": {"test": {"samples": samples}}}
            document = build(manifest, source, output)
            self.assertEqual(len(document["samples"]), 2)
            self.assertEqual(len(list((output / "auxiliary/fmb/segmif_mask").glob("*.png"))), 2)
            loaded = load_input_auxiliary_manifest(None, manifest, ["segmif_mask"], output)
            for sample in samples:
                asset = attach_auxiliary_inputs(loaded, sample, ["segmif_mask"])["segmif_mask"]
                stage_auxiliary_input(output, "segmif_mask", asset)
            asset = loaded["samples"][samples[0]["sample_key"]]["assets"]["segmif_mask"]
            (output / asset["path"]).write_bytes(b"changed")
            with self.assertRaisesRegex(RunInputError, "digest changed"):
                stage_auxiliary_input(output, "segmif_mask", asset)
            with self.assertRaisesRegex(RunInputError, "alignment changed"):
                attach_auxiliary_inputs(loaded, samples[0] | {"visible": samples[0]["visible"] | {"sha256": "changed"}}, ["segmif_mask"])

    def test_operator_training_declaration_upgrades_unknown_by_checkpoint(self):
        digest = "aff26f1924251614cd889e9f3546e27e1f65bcd56a5ad6b482f98e4f182693c1"
        package = {"weight_sha256": digest, "training": {"status": "unknown", "source": "user", "datasets": []}}
        result = with_configured_training(package)["training"]
        self.assertEqual(result["datasets"][0]["dataset_id"], "ddl-12")
        self.assertEqual(result["role"], "fusion")


if __name__ == "__main__":
    unittest.main()
