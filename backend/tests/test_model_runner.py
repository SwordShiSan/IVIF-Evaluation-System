from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from evaluation.model_runner import (
    RunnerError, configured_timeout, describe_model, infer_model, sample_seed, validate_description,
)
from evaluation.model_stage_adafusion import DEVICE_AWARE, MODEL_FILES, ORIGINAL, stage


class ModelRunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.package = self.directory / "package"
        self.package.mkdir()
        (self.package / "adapter.py").write_text("# test", encoding="utf-8")
        self.sources = self.directory / "inputs"
        self.sources.mkdir()
        asset = self.sources / "source.png"
        with Image.new("RGB", (3, 2), (0, 128, 255)) as sample:
            sample.save(asset)
        self.asset = {"path": "source.png", "width": 3, "height": 2,
                      "sha256": sha256(asset.read_bytes()).hexdigest()}

    def test_describe_has_strict_supported_capabilities(self):
        self.assertNotEqual(sample_seed(0, "sample"), sample_seed(1, "sample"))
        self.assertEqual(sample_seed(0, "sample"), sample_seed(0, "sample"))

        def container(image, device, arguments, mounts, _timeout):
            self.assertEqual(device, "cpu")
            writable = next(mount for mount in mounts if "target=/ivif/result" in mount)
            destination = self.mount_source(writable)
            response = {"inputs": ["visible"], "artifacts": ["unknown"]}
            (destination / "response.json").write_text(json.dumps(response), encoding="utf-8")

        with patch("evaluation.model_runner._docker_run", side_effect=container):
            with self.assertRaisesRegex(RunnerError, "supported inputs and artifacts"):
                describe_model(self.package, "adapter.py", "runtime")

    def test_timeout_configuration_supports_long_runs_and_rejects_invalid_values(self):
        with patch.dict(os.environ, {"IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS": "21600"}):
            self.assertEqual(configured_timeout("IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS", 1800), 21600)
        with patch.dict(os.environ, {"IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS": "0"}):
            self.assertEqual(configured_timeout("IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS", 1800), 1)
        with patch.dict(os.environ, {"IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS": "forever"}):
            with self.assertRaisesRegex(RuntimeError, "must be an integer"):
                configured_timeout("IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS", 1800)

    def test_inference_accepts_valid_pixels_and_rejects_escaping_output(self):
        request = self.request("one", "two", "missing")

        def container(image, device, arguments, mounts, _timeout):
            writable = [mount for mount in mounts if not mount.endswith("readonly")]
            self.assertEqual(len(writable), 1)
            scratch = self.mount_source(writable[0])
            config = next(mount for mount in mounts if "target=/ivif/request.json" in mount)
            staged = json.loads(self.mount_source(config).read_text(encoding="utf-8"))
            self.assertEqual(staged["samples"][0]["seed"], sample_seed(request["seed"], "one"))
            self.assertEqual(staged["weight_path"], None)
            with Image.new("RGB", (3, 2), (128, 255, 0)) as fused:
                fused.save(scratch / "result.png")
            response = {"samples": [
                {"sample_key": "one", "artifacts": {"fused_image": "result.png"}},
                {"sample_key": "two", "artifacts": {"fused_image": "../result.png"}},
            ]}
            (scratch / "response.json").write_text(json.dumps(response), encoding="utf-8")

        output = self.directory / "output"
        with patch("evaluation.model_runner._docker_run", side_effect=container):
            result = infer_model(self.package, "adapter.py", "runtime", self.sources,
                                 None, output, request)
        good, escape, missing = result["samples"]
        with Image.open(output / good["artifacts"]["fused_image"]) as image:
            self.assertEqual(image.getpixel((0, 0)), (128, 255, 0))
        self.assertIn("relative POSIX", escape["error"])
        self.assertIn("did not return", missing["error"])
        self.assertEqual(list(output.iterdir()), [output / "fused"])

    def test_contexts_support_composable_artifacts_and_require_class_protocols(self):
        for artifacts in (["fused_image"], ["fused_image", "detections"],
                          ["fused_image", "segmentation_mask"],
                          ["fused_image", "detections", "segmentation_mask"]):
            with self.subTest(artifacts=artifacts):
                context = {"id": "native", "dataset_id": "fixture", "classes": ["Car"],
                           "inputs": ["visible", "infrared", "vis_sam"], "artifacts": artifacts}
                validate_description({"contexts": [context]})
                with self.assertRaises(RunnerError):
                    validate_description({"contexts": [context, context]})
                if len(artifacts) > 1:
                    with self.assertRaises(RunnerError):
                        validate_description({"contexts": [{**context, "classes": []}]})

    def test_changed_asset_blocks_before_container_start(self):
        request = self.request("one")
        (self.sources / self.asset["path"]).write_bytes(b"different")
        with patch("evaluation.model_runner._docker_run") as docker_run:
            with self.assertRaisesRegex(RunnerError, "no longer matches its digest"):
                infer_model(self.package, "adapter.py", "runtime", self.sources,
                            None, self.directory / "output", request)
        docker_run.assert_not_called()

    def test_staging_leaves_original_source_and_weights_in_place(self):
        original = self.directory / "original"
        directory = original / "model"
        directory.mkdir(parents=True)
        source = directory / "AdaFusion.py"
        for name in MODEL_FILES:
            (directory / name).write_bytes(b"")
        source.write_bytes(f"        {ORIGINAL}\r\n".encode())
        destination = self.directory / "staged"
        stage(original, destination)
        self.assertEqual(source.read_bytes(), f"        {ORIGINAL}\r\n".encode())
        self.assertEqual((destination / "model" / source.name).read_bytes(),
                         f"        {DEVICE_AWARE}\r\n".encode())
        self.assertTrue((destination / "adapter.py").exists())
        self.assertEqual(set(path.name for path in destination.iterdir()), {"model", "adapter.py"})

    def test_explicit_trusted_local_runner_uses_the_same_adapter_contract(self):
        from evaluation.model_runner import resolve_runtime_image

        (self.package / "adapter.py").write_text(
            "from pathlib import Path\n"
            "from PIL import Image\n"
            "def describe(): return {'inputs':['infrared','visible'],'artifacts':['fused_image']}\n"
            "def infer(request):\n"
            " rows=[]\n"
            " for sample in request['samples']:\n"
            "  image=Image.open(Path(request['data_root'])/sample['visible']['path']).convert('RGB')\n"
            "  image.save(Path(request['output_dir'])/(sample['sample_key']+'.png'))\n"
            "  rows.append({'sample_key':sample['sample_key'],'artifacts':{'fused_image':sample['sample_key']+'.png'}})\n"
            " return {'samples':rows}\n", encoding="utf-8")
        output = self.directory / "direct-output"
        with patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local"}):
            image = resolve_runtime_image("ignored")
            description = describe_model(self.package, "adapter.py", image)
            self.assertEqual(description["artifacts"], ["fused_image"])
            result = infer_model(self.package, "adapter.py", image, self.sources, None, output,
                                 self.request("one"))
        sample, = result["samples"]
        with Image.open(output / sample["artifacts"]["fused_image"]) as fused:
            self.assertEqual(fused.getpixel((0, 0)), (0, 128, 255))

    def request(self, *keys):
        return {"seed": 11, "device": "cpu", "artifacts": ["fused_image"], "samples": [
            {"sample_key": key, "visible": self.asset, "infrared": self.asset} for key in keys
        ]}

    @staticmethod
    def mount_source(mount):
        from csv import reader

        return Path(next(part[7:] for part in next(reader([mount])) if part.startswith("source=")))
