import importlib.util
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from evaluation.metrics import METRICS, iqa_resource_paths, metric_device, prepare_metric, probe_metrics


class RegistryTests(unittest.TestCase):
    def test_metrics_declare_their_inputs_and_devices(self):
        self.assertEqual(sum(spec.family == "fusion" for spec in METRICS.values()), 12)
        self.assertEqual(sum(spec.family == "iqa" for spec in METRICS.values()), 6)
        self.assertEqual(METRICS["en"].inputs, ("fused_image",))
        self.assertEqual(METRICS["mse"].inputs, ("fused_image", "infrared", "visible"))
        self.assertEqual(metric_device("en", "cuda:0"), "cpu")
        self.assertEqual(metric_device("niqe", "cuda:0"), "cuda:0")
        self.assertFalse(METRICS["niqe"].higher_better)
        self.assertTrue(METRICS["tres"].higher_better)

    def test_offline_preflight_reports_missing_checkpoint_without_loading_model(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            with (patch("evaluation.metrics._dependency_error", return_value=None),
                  patch("evaluation.metrics._check_iqa_runtime")):
                problems = probe_metrics(("niqe", "piqe", "en"), "cpu", cache_dir=cache)
                self.assertEqual(set(problems), {"niqe"})
                path, = iqa_resource_paths("niqe", cache)
                self.assertIn(path.name, problems["niqe"])
                path.parent.mkdir(parents=True)
                path.write_bytes(b"fixture")
                self.assertEqual(probe_metrics(("niqe",), "cpu", cache_dir=cache), {})

    def test_cache_uses_configured_torch_home(self):
        with patch.dict(os.environ, {"TORCH_HOME": "iqa-cache"}):
            self.assertEqual(iqa_resource_paths("piqe"), ())
            self.assertEqual(iqa_resource_paths("brisque"), (
                Path("iqa-cache", "hub", "pyiqa", "brisque_svm_weights.pth"),
            ))


@unittest.skipUnless(
    all(importlib.util.find_spec(package) for package in ("numpy", "cv2", "scipy", "skimage")),
    "Fusion metric packages are required",
)
class FusionMetricTests(unittest.TestCase):
    def setUp(self):
        import numpy as np

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.fused = self.directory / "融合.png"
        self.ir = self.directory / "红外.png"
        self.vis = self.directory / "可见光.png"
        self.paths = {"fused_image": self.fused, "infrared": self.ir, "visible": self.vis}
        self.constant = np.full((64, 64), 100, dtype=np.uint8)
        self.binary = np.tile(np.array([0, 200], dtype=np.uint8), (64, 32))

    def save(self, fused, infrared=None, visible=None):
        Image.fromarray(fused).save(self.fused)
        if infrared is not None:
            Image.fromarray(infrared).save(self.ir)
        if visible is not None:
            Image.fromarray(visible).save(self.vis)

    def score(self, metric):
        return prepare_metric(metric, "cpu")(self.paths)

    def test_entropy_of_constant_and_equal_probability_binary_image(self):
        self.save(self.constant)
        self.assertEqual(self.score("en").value, 0.0)
        self.save(self.binary)
        self.assertEqual(self.score("en").value, 1.0)
        self.assertEqual(self.score("sd").value, 100.0)

    def test_dual_source_formulas(self):
        self.save(self.binary, self.binary, self.binary)
        self.assertAlmostEqual(self.score("mi").value, 2 * math.log(2))
        self.assertEqual(self.score("mse").value, 0.0)
        self.assertAlmostEqual(self.score("cc").value, 1.0)
        self.assertAlmostEqual(self.score("ssim").value, 2.0)
        self.assertEqual(self.score("psnr").status, "positive_infinity")
        self.assertEqual(self.score("scd").status, "undefined")

    def test_infinite_or_invalid_values_keep_failure_reasons(self):
        self.save(self.constant, self.constant, self.constant[:40])
        result = self.score("psnr")
        self.assertEqual(result.status, "failed")
        self.assertIn("same image dimensions", result.reason)
        self.save(self.constant, self.constant, self.constant)
        result = self.score("cc")
        self.assertEqual(result.status, "undefined")
        self.assertIsNone(result.value)

    def test_all_fusion_metrics_return_scores_for_textured_aligned_images(self):
        import numpy as np

        rng = np.random.default_rng(42)
        infrared, visible = rng.integers(0, 256, (2, 64, 64), dtype=np.uint8)
        fused = ((infrared.astype(np.uint16) + visible) // 2).astype(np.uint8)
        self.save(fused, infrared, visible)
        for metric in (key for key, spec in METRICS.items() if spec.family == "fusion"):
            with self.subTest(metric=metric):
                result = self.score(metric)
                self.assertEqual(result.status, "ok", result.reason)
                self.assertTrue(math.isfinite(result.value))
