import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "examples" / "model_packages"


def load_adapter(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / name / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FoundationAdapterContractTests(unittest.TestCase):
    def test_dfpir_declares_both_modalities_and_explicit_prompt_approximations(self):
        adapter = load_adapter("dfpir")
        contexts = adapter.describe()["contexts"]
        self.assertEqual([c["inputs"] for c in contexts], [["visible"], ["infrared"]])
        self.assertEqual([c["artifacts"] for c in contexts], [["enhanced_visible"], ["enhanced_infrared"]])
        self.assertEqual(adapter._prompt("llsn"), "Lowlight degradation")
        self.assertEqual(adapter._prompt("VI_Noise"),
                         "Gaussian noise with a standard deviation of 25")
        self.assertIn("Gaussian noise", adapter._prompt("IR_Noise"))
        with self.assertRaisesRegex(ValueError, "does not support"):
            adapter._prompt("unknown")

    def test_controlfusion_declares_generic_fusion_and_routes_only_named_joint_conditions(self):
        adapter = load_adapter("controlfusion")
        self.assertEqual(adapter.describe(), {
            "inputs": ["infrared", "visible"], "artifacts": ["fused_image"],
        })
        self.assertEqual(adapter._mode("VI_Haze_Low"), "both")
        self.assertEqual(adapter._mode("llsn"), "both")
        self.assertEqual(adapter._mode("M3FD"), "one")
        self.assertEqual(adapter._mode(None), "one")
        self.assertEqual(adapter._mode("VI_Blur"), "one")

    def test_text_if_is_a_generic_source_pair_model(self):
        adapter = load_adapter("text_if")
        self.assertEqual(adapter.describe(), {
            "inputs": ["infrared", "visible"], "artifacts": ["fused_image"],
        })
        self.assertEqual(adapter._prompt("FMB"),
                         "This is the infrared and visible light image fusion task.")
        self.assertIn("low contrast", adapter._prompt("oelc"))

    def test_ship_declares_generic_fusion_and_selects_requested_cuda_device(self):
        adapter = load_adapter("ship")
        self.assertEqual(adapter.describe(), {
            "inputs": ["visible", "infrared"], "artifacts": ["fused_image"],
        })

        class FakeCuda:
            selected = None

            @classmethod
            def set_device(cls, device):
                cls.selected = device

        class FakeTorch:
            cuda = FakeCuda

        adapter._set_current_device(FakeTorch, type("Device", (), {"type": "cuda"})())
        self.assertEqual(FakeCuda.selected.type, "cuda")


if __name__ == "__main__":
    unittest.main()
