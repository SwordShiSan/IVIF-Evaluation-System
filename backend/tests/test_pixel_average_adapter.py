import builtins
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image


ADAPTER = Path(__file__).parents[1] / "examples" / "model_packages" / "pixel_average" / "adapter.py"
SPEC = importlib.util.spec_from_file_location("pixel_average_adapter", ADAPTER)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PixelAverageAdapterTests(unittest.TestCase):
    def test_cpu_fuses_without_importing_torch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "data"
            output = root / "output"
            (data / "inf").mkdir(parents=True)
            (data / "vis").mkdir()
            infrared = np.array([[[0, 1, 2], [3, 4, 5]]], dtype=np.uint8)
            visible = np.array([[[1, 2, 3], [4, 5, 6]]], dtype=np.uint8)
            Image.fromarray(infrared).save(data / "inf" / "a.png")
            Image.fromarray(visible).save(data / "vis" / "a.png")
            request = {
                "data_root": str(data), "output_dir": str(output), "device": "cpu",
                "samples": [{"sample_key": "tno:test:a", "infrared": {"path": "inf/a.png"},
                             "visible": {"path": "vis/a.png"}}],
            }
            original_import = builtins.__import__

            def without_torch(name, *args, **kwargs):
                if name == "torch":
                    raise AssertionError("CPU pixel averaging must not import torch")
                return original_import(name, *args, **kwargs)

            with patch("builtins.__import__", side_effect=without_torch):
                result = MODULE.infer(request)
            self.assertNotIn("error", result["samples"][0])
            relative = result["samples"][0]["artifacts"]["fused_image"]
            with Image.open(output / relative) as image:
                np.testing.assert_array_equal(image, ((infrared.astype(np.uint16) +
                                                       visible.astype(np.uint16)) // 2).astype(np.uint8))


if __name__ == "__main__":
    unittest.main()
