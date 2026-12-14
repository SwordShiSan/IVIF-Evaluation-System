import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from scripts.accept_nii_cu_mapd import _stage_iqa_cache, accept
from scripts.run_nii_cu_mapd_batches import aggregate_summary, batch_ranges


class NiiCuAcceptanceTests(unittest.TestCase):
    def test_sample_ranges_cover_scope_without_overlap(self):
        self.assertEqual(batch_ranges(23, 10), [(0, 10), (10, 10), (20, 3)])
        self.assertEqual(batch_ranges(23, 10, start_index=11), [(11, 10), (21, 2)])
        with self.assertRaises(ValueError):
            batch_ranges(0, 10)
        with self.assertRaises(ValueError):
            batch_ranges(23, 10, start_index=23)

    def test_batch_summary_uses_finite_count_weighting(self):
        def row(count, mean):
            return {"condition": "", "scope": "val", "metric": "en", "family": "fusion",
                    "device": "cpu", "planned_count": str(count), "success_count": str(count),
                    "failed_count": "0", "undefined_count": "0", "infinite_count": "0",
                    "finite_count": str(count), "mean": str(mean)}

        summary = aggregate_summary([row(2, 4), row(3, 8)])
        self.assertEqual(summary[0]["planned_count"], 5)
        self.assertEqual(summary[0]["finite_count"], 5)
        self.assertEqual(summary[0]["mean"], 6.4)

    def test_stages_only_required_iqa_resources_into_isolated_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            target = root / "target"
            checkpoint = source / "hub" / "pyiqa" / "niqe_modelparameters.mat"
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b"test-weights")

            staged = _stage_iqa_cache(source, target, ["niqe"])

            self.assertEqual(staged, [{"metric": "niqe", "path": "pyiqa/niqe_modelparameters.mat",
                                       "bytes": len(b"test-weights")}])
            self.assertEqual((target / "hub" / "pyiqa" / "niqe_modelparameters.mat").read_bytes(),
                             b"test-weights")

    def test_isolated_release_registration_preview_and_worker_run(self):
        with tempfile.TemporaryDirectory(prefix="v", dir=Path(__file__).parents[1]) as temporary:
            root = Path(temporary)
            prepared = root / "prepared"
            infrared = prepared / "val" / "nii-cu-mapd" / "inf"
            visible = prepared / "val" / "nii-cu-mapd" / "vis"
            infrared.mkdir(parents=True)
            visible.mkdir(parents=True)
            for index, sample_id in enumerate(("frame-001", "frame-002")):
                pixels = np.arange(4096, dtype=np.uint8).reshape(64, 64)
                Image.fromarray((pixels + index).astype(np.uint8)).save(infrared / f"{sample_id}.png")
                rgb = np.stack((pixels, np.flipud(pixels), np.fliplr(pixels)), axis=-1)
                Image.fromarray(rgb.astype(np.uint8)).save(visible / f"{sample_id}.png")
            config = {
                "dataset_id": "nii-cu-mapd", "name": "NII-CU MAPD isolated acceptance fixture",
                "source_dir": "nii-cu-mapd-prepared", "source_url": "https://www.nii-cu-multispectral.org/",
                "use_terms": "CC BY-NC-SA 3.0",
                "lineage": ["Synthetic acceptance fixture; no source dataset files included."],
                "protocol": {"allowed_metrics": ["fusion", "iqa"], "label_format": None,
                             "classes": [], "ignore_ids": []},
                "default_scope": "val",
                "scopes": [{"scope": "val", "condition": None,
                            "infrared_dir": "val/nii-cu-mapd/inf", "visible_dir": "val/nii-cu-mapd/vis",
                            "label_dir": None}],
            }
            (prepared / "dataset-import.json").write_text(json.dumps(config), encoding="utf-8")
            package = root / "pixel-average"
            package.mkdir()
            adapter = Path(__file__).parents[1] / "examples" / "model_packages" / "pixel_average" / "adapter.py"
            (package / "adapter.py").write_bytes(adapter.read_bytes())

            with patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local"}):
                report = accept(prepared, root / "isolated", package, sample_count=1)
                with patch("scripts.accept_nii_cu_mapd.validate_dataset_import",
                           side_effect=AssertionError("reuse must not revalidate the full dataset")):
                    full_report = accept(prepared, root / "isolated", package, sample_count=None,
                                         reuse_existing=True)
                    offset_report = accept(prepared, root / "isolated", package, sample_count=1,
                                           reuse_existing=True, sample_offset=1)

            self.assertEqual(report["status"], "SUCCEEDED")
            self.assertEqual(report["expected_metric_rows"], 12)
            self.assertEqual(sum(report["metric_status_counts"].values()), 12)
            self.assertEqual(len(report["fused_images"]), 1)
            self.assertEqual(report["sample_count"], 1)
            self.assertFalse(report["full_scope"])
            self.assertEqual(full_report["expected_metric_rows"], 24)
            self.assertEqual(sum(full_report["metric_status_counts"].values()), 24)
            self.assertEqual(len(full_report["fused_images"]), 2)
            self.assertEqual(full_report["sample_count"], 2)
            self.assertTrue(full_report["full_scope"])
            self.assertEqual(offset_report["sample_ids"], ["frame-002"])
            self.assertEqual(offset_report["sample_start_index"], 1)
            self.assertFalse(offset_report["full_scope"])
            report_file = root / "isolated" / "assets" / report["dataset_release"]["cleaning_report"]
            self.assertTrue(report_file.is_file())
            self.assertTrue((root / "isolated" / "acceptance-report.json").is_file())
            self.assertTrue((root / "isolated" / "smoke-acceptance-report.json").is_file())


if __name__ == "__main__":
    unittest.main()
