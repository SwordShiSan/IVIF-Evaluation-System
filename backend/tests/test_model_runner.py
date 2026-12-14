from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from evaluation.model_runner import (
    RunnerError, configured_timeout, cuda_device_inventory, describe_model, infer_model, probe_device, sample_seed,
    validate_description,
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

    def test_invalid_description_reports_a_bounded_schema_summary(self):
        with self.assertRaisesRegex(RunnerError, '"contexts"') as raised:
            validate_description({"contexts": [{"id": "native", "inputs": ["thermal"],
                                                 "artifacts": ["fusion"]}]})
        self.assertIn('"id": "native"', str(raised.exception))
        self.assertIn('"inputs": ["thermal"]', str(raised.exception))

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

    def test_preprocessor_description_requires_matching_source_and_enhanced_artifact(self):
        validate_description({"inputs": ["visible"], "artifacts": ["enhanced_visible"]})
        validate_description({"inputs": ["infrared"], "artifacts": ["enhanced_infrared"]})
        for description in (
            {"inputs": ["visible"], "artifacts": ["enhanced_infrared"]},
            {"inputs": ["visible", "infrared"], "artifacts": ["enhanced_visible"]},
            {"inputs": ["visible"], "artifacts": ["fused_image"]},
        ):
            with self.subTest(description=description), self.assertRaises(RunnerError):
                validate_description(description)

    def test_invalid_context_explains_noncanonical_dataset_id(self):
        context = {"id": "m3fd-detection", "dataset_id": "m3fd-detection/m3fd",
                   "classes": ["People"], "inputs": ["infrared", "visible"],
                   "artifacts": ["fused_image", "detections"]}
        with self.assertRaisesRegex(RunnerError, "canonical lowercase ID") as raised:
            validate_description({"contexts": [context]})
        self.assertIn("no path separators", str(raised.exception))
        self.assertIn("m3fd-detection/m3fd", str(raised.exception))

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

    def test_trusted_local_cuda_probe_allocates_on_the_requested_device(self):
        completed = subprocess.CompletedProcess([], 0, "", "")
        with (patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local"}),
              patch("evaluation.model_runner.resolve_runtime_image", return_value="sha256:test"),
              patch("evaluation.model_runner.subprocess.run", return_value=completed) as run):
            probe_device("ignored", "cuda:2")
        command = run.call_args.args[0]
        self.assertEqual(command[:2], [sys.executable, "-B"])
        self.assertIn("torch.empty(1, device=device).cpu()", command[3])
        self.assertEqual(command[-1], "cuda:2")
        self.assertEqual(run.call_args.kwargs["timeout"], 45)

    def test_trusted_local_cuda_probe_reports_an_unavailable_runtime(self):
        completed = subprocess.CompletedProcess([], 1, "", "CUDA is unavailable")
        with (patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local"}),
              patch("evaluation.model_runner.resolve_runtime_image", return_value="sha256:test"),
              patch("evaluation.model_runner.subprocess.run", return_value=completed),
              self.assertRaisesRegex(RunnerError, "CUDA device cuda:0 is unavailable: CUDA is unavailable")):
            probe_device("ignored", "cuda:0")

    def test_trusted_local_cuda_probe_has_a_hard_timeout(self):
        error = subprocess.TimeoutExpired([sys.executable], timeout=2)
        with (patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local",
                                      "IVIF_CUDA_PROBE_TIMEOUT_SECONDS": "2"}),
              patch("evaluation.model_runner.resolve_runtime_image", return_value="sha256:test"),
              patch("evaluation.model_runner.subprocess.run", side_effect=error),
              self.assertRaisesRegex(RunnerError, "cuda:8 probe timed out after 2 seconds")):
            probe_device("ignored", "cuda:8")

    def test_trusted_local_gpu_inventory_uses_startup_uuid_map(self):
        configured = "7=GPU-4f7210e2-0fb2-ae2c-d7b4-d0d4db1502a9;8=GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125"
        with (patch.dict(os.environ, {"IVIF_RUNNER_MODE": "trusted-local",
                                      "IVIF_GPU_UUID_MAP": configured}),
              patch("evaluation.model_runner._probe_cuda_devices") as probe):
            inventory = cuda_device_inventory("ignored")
        self.assertEqual([item["device"] for item in inventory["healthy"]], ["cuda:7", "cuda:8"])
        self.assertEqual(inventory["healthy"][1]["gpu_uuid"], "GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125")
        probe.assert_not_called()

    def request(self, *keys):
        return {"seed": 11, "device": "cpu", "artifacts": ["fused_image"], "samples": [
            {"sample_key": key, "visible": self.asset, "infrared": self.asset} for key in keys
        ]}

    @staticmethod
    def mount_source(mount):
        from csv import reader

        return Path(next(part[7:] for part in next(reader([mount])) if part.startswith("source=")))
