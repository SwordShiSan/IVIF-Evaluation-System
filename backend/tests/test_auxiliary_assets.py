from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from PIL import Image

from evaluation.auxiliary_assets import (
    attach_auxiliary_inputs, build_auxiliary_manifest, build_directory_auxiliary_manifest,
    load_auxiliary_manifest, stage_auxiliary_input,
)
from evaluation.run_inputs import RunInputError


def _png(mode, size, value):
    buffer = BytesIO()
    Image.new(mode, size, value).save(buffer, format="PNG")
    return buffer.getvalue()


def _asset(path, data):
    return {"path": path, "sha256": sha256(data).hexdigest(), "width": 4, "height": 3}


class AuxiliaryAssetsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archive = self.root / "M3FD_test.zip"
        self.output = self.root / "output"
        self.visible = _png("RGB", (4, 3), (1, 2, 3))
        self.infrared = _png("L", (4, 3), 4)
        self.mask = _png("L", (4, 3), 25)
        self.sample = {
            "sample_key": "m3fd/version/val/00048", "sample_id": "00048",
            "visible": _asset("vis/00048.png", self.visible),
            "infrared": _asset("inf/00048.png", self.infrared),
        }
        self.test_sample = {
            **self.sample, "sample_key": "m3fd/version/test/00048",
            "visible": _asset("test/vis/00048.png", self.visible),
            "infrared": _asset("test/inf/00048.png", self.infrared),
        }
        self.manifest = {
            "dataset_id": "m3fd", "manifest_sha256": "dataset-digest",
            "relative_root": "M3FD_test/M3FD",
            "scopes": {
                "val": {"samples": [self.sample]},
                "test": {"samples": [self.test_sample]},
            },
        }

    def write_archive(self, vis_mask, inf_mask, visible=None):
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("M3FD/val.txt", "00736.png\n00048.png\n")
            archive.writestr("M3FD/vis/00048.png", self.visible if visible is None else visible)
            archive.writestr("M3FD/inf/00048.png", self.infrared)
            if vis_mask is not None:
                archive.writestr("M3FD/vis_sam/00048.png", vis_mask)
            if inf_mask is not None:
                archive.writestr("M3FD/inf_sam/00048.png", inf_mask)

    def test_reuse_asset_for_byte_identical_test_layout(self):
        self.write_archive(self.mask, self.mask)
        first = build_auxiliary_manifest(self.archive, self.manifest, self.output)
        document_bytes = (self.output / "m3fd.json").read_bytes()
        second = build_auxiliary_manifest(self.archive, self.manifest, self.output)
        self.assertEqual(first, second)
        self.assertEqual((self.output / "m3fd.json").read_bytes(), document_bytes)
        loaded = load_auxiliary_manifest(self.output, self.manifest)
        self.assertEqual(loaded, first)
        val = attach_auxiliary_inputs(loaded, self.sample, ("vis_sam", "inf_sam"))
        test = attach_auxiliary_inputs(loaded, self.test_sample, ("vis_sam", "inf_sam"))
        self.assertEqual(val, test)
        self.assertEqual(loaded["samples"][self.sample["sample_key"]]["reference_order"], 1)
        asset = val["vis_sam"]
        self.assertEqual(asset["member"], "M3FD/vis_sam/00048.png")
        staging = self.root / "staged"
        stage_auxiliary_input(self.output, "vis_sam", asset, staging)
        self.assertEqual((staging / asset["path"]).read_bytes(), self.mask)

    def test_missing_and_wrong_shape_are_reported_by_modality(self):
        self.write_archive(None, _png("L", (2, 2), 1))
        document = build_auxiliary_manifest(self.archive, self.manifest, self.output)
        with self.assertRaisesRegex(RunInputError, "Missing vis_sam.*Missing ZIP member"):
            attach_auxiliary_inputs(document, self.sample, ("vis_sam",))
        with self.assertRaisesRegex(RunInputError, "Missing inf_sam.*size differs"):
            attach_auxiliary_inputs(document, self.sample, ("inf_sam",))

    def test_changed_mask_and_unrelated_dataset_manifest_rejected(self):
        self.write_archive(self.mask, self.mask)
        document = build_auxiliary_manifest(self.archive, self.manifest, self.output)
        asset = attach_auxiliary_inputs(document, self.sample, ("vis_sam",))["vis_sam"]
        (self.output / asset["path"]).write_bytes(_png("L", (4, 3), 99))
        with self.assertRaisesRegex(RunInputError, "Auxiliary vis_sam digest changed"):
            stage_auxiliary_input(self.output, "vis_sam", asset)
        with self.assertRaisesRegex(RunInputError, "dataset binding changed"):
            load_auxiliary_manifest(self.output, {**self.manifest, "manifest_sha256": "changed"})

    def test_unaligned_source_and_rgb_mask_rejected(self):
        self.write_archive(self.mask, _png("RGB", (4, 3), (1, 2, 3)), self.infrared)
        document = build_auxiliary_manifest(self.archive, self.manifest, self.output)
        with self.assertRaisesRegex(RunInputError, "ZIP source bytes differ"):
            attach_auxiliary_inputs(document, self.sample, ("vis_sam",))
        with self.assertRaisesRegex(RunInputError, "single-channel 8-bit PNG"):
            attach_auxiliary_inputs(document, self.sample, ("inf_sam",))

    def write_dataset(self):
        data_root = self.root / "data"
        dataset = data_root / self.manifest["relative_root"]
        for relative, data in {
            "val.txt": b"00736.png\n00048.png\n",
            "vis/00048.png": self.visible,
            "inf/00048.png": self.infrared,
            "test/vis/00048.png": self.visible,
            "test/inf/00048.png": self.infrared,
            "vis_sam/00048.png": self.mask,
            "inf_sam/00048.png": self.mask,
        }.items():
            path = dataset / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return data_root, dataset

    def test_directory_prefers_scoped_map_and_checks_fallback_source(self):
        data_root, dataset = self.write_dataset()
        scoped = dataset / "test/vis_sam/00048.png"
        scoped.parent.mkdir()
        test_mask = _png("L", (4, 3), 87)
        scoped.write_bytes(test_mask)
        document = build_directory_auxiliary_manifest(data_root, self.manifest, self.output)
        self.assertEqual(load_auxiliary_manifest(self.output, self.manifest), document)
        self.assertEqual(document["source_kind"], "directory")
        self.assertEqual(document["reference_index"], "M3FD_test/M3FD/val.txt")
        val = attach_auxiliary_inputs(document, self.sample, ("vis_sam", "inf_sam"))
        test = attach_auxiliary_inputs(document, self.test_sample, ("vis_sam", "inf_sam"))
        self.assertEqual(test["vis_sam"]["source_path"], "M3FD_test/M3FD/test/vis_sam/00048.png")
        self.assertEqual((self.output / test["vis_sam"]["path"]).read_bytes(), test_mask)
        self.assertEqual(test["inf_sam"], val["inf_sam"])
        self.assertEqual(document["samples"][self.sample["sample_key"]]["reference_order"], 1)

    def test_directory_rejects_changed_sources_and_cross_scope_mask_mismatch(self):
        data_root, dataset = self.write_dataset()
        changed = _png("RGB", (4, 3), (99, 20, 10))
        (dataset / "test/vis/00048.png").write_bytes(changed)
        document = build_directory_auxiliary_manifest(data_root, self.manifest, self.output)
        with self.assertRaisesRegex(RunInputError, "Directory source bytes differ"):
            attach_auxiliary_inputs(document, self.test_sample, ("vis_sam",))
        self.test_sample["visible"] = _asset("test/vis/00048.png", changed)
        document = build_directory_auxiliary_manifest(data_root, self.manifest, self.output)
        with self.assertRaisesRegex(RunInputError, "different test source bytes"):
            attach_auxiliary_inputs(document, self.test_sample, ("vis_sam",))

    def test_directory_keeps_previous_frozen_map_when_new_map_is_registered(self):
        data_root, dataset = self.write_dataset()
        first = build_directory_auxiliary_manifest(data_root, self.manifest, self.output)
        earlier = attach_auxiliary_inputs(first, self.sample, ("vis_sam",))["vis_sam"]
        (dataset / "vis_sam/00048.png").write_bytes(_png("L", (4, 3), 93))
        second = build_directory_auxiliary_manifest(data_root, self.manifest, self.output)
        current = attach_auxiliary_inputs(second, self.sample, ("vis_sam",))["vis_sam"]
        self.assertNotEqual(first["manifest_sha256"], second["manifest_sha256"])
        self.assertNotEqual(earlier["path"], current["path"])
        self.assertEqual((self.output / earlier["path"]).read_bytes(), self.mask)
        stage_auxiliary_input(self.output, "vis_sam", earlier)
        stage_auxiliary_input(self.output, "vis_sam", current)


if __name__ == "__main__":
    unittest.main()
