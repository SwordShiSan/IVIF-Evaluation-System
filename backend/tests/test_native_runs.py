import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from evaluation.api import create_app
from evaluation.auxiliary_assets import build_auxiliary_manifest
from evaluation.datasets import DatasetSpec, write_catalog
from evaluation.metrics import MetricValue
from evaluation.run_inputs import Settings, load_manifest
from evaluation.model_runner import RunnerError
from evaluation.run_store import RunStore
from evaluation.worker import work_once


class NativeRunTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.settings = Settings(
            *(root / name for name in ("data", "catalog", "models", "state", "cache")),
            auxiliary_root=root / "sam",
        )
        dataset = self.settings.data_root / "M3FD"
        for modality in ("inf", "vis"):
            (dataset / modality).mkdir(parents=True)
            Image.new("L", (8, 8), 17).save(dataset / modality / "001.png")
        (dataset / "labels").mkdir()
        self.label = dataset / "labels/001.txt"
        self.label.write_text("0 0.5 0.5 0.5 0.5\n", encoding="ascii")
        (dataset / "val.txt").write_text("001.png\n", encoding="ascii")
        image = (dataset / "vis/001.png").read_bytes()
        archive = root / "m3fd.zip"
        with ZipFile(archive, "w") as zip_file:
            zip_file.writestr("M3FD/val.txt", "001.png\n")
            for modality in ("inf", "vis", "inf_sam", "vis_sam"):
                zip_file.writestr(f"M3FD/{modality}/001.png", image)
        write_catalog(self.settings.data_root, self.settings.catalog_root, (
            DatasetSpec("m3fd", "M3FD", ("val",), ("Car", "Bus"), "yolo"),
        ))
        build_auxiliary_manifest(archive, load_manifest(self.settings, "m3fd"),
                                 self.settings.auxiliary_root)
        self.sam = self.settings.auxiliary_root / "auxiliary/m3fd/vis_sam/001.png"
        model = self.settings.model_root / "native"
        model.mkdir(parents=True)
        (model / "entry.py").write_text("# fixture", encoding="utf-8")
        self.context = {
            "id": "native-detection", "dataset_id": "m3fd", "classes": ["Car", "Bus"],
            "inputs": ["infrared", "visible", "inf_sam", "vis_sam"],
            "artifacts": ["fused_image", "detections"],
        }
        self.client = create_app(self.settings).test_client()
        self.store = RunStore(self.settings.state_root / "runs.sqlite3")
        for target, result in (
            ("resolve_runtime_image", "sha256:fixture"), ("probe_device", None), ("probe_metrics", {}),
            ("describe_model", {"contexts": [self.context]}),
        ):
            mock = patch(f"evaluation.api.{target}", return_value=result)
            setattr(self, target, mock.start())
            self.addCleanup(mock.stop)
        self.model_id = self.register()

    def register(self):
        response = self.client.post("/api/model-packages", json={
            "name": "fixture", "package": "native", "entry": "entry.py",
        })
        self.assertEqual(response.status_code, 201, response.json)
        return response.json["model_id"]

    def preview(self, **fields):
        return self.client.post("/api/runs/preview", json={
            "model_id": self.model_id, "dataset_id": "m3fd", "metrics": ["en", "map50"], **fields,
        })

    def queue(self):
        preview = self.preview()
        self.assertEqual(preview.status_code, 200, preview.json)
        self.assertEqual(preview.json["context"], self.context)
        self.assertEqual(len(preview.json["plan"]), 1)
        response = self.client.post("/api/runs", json={"preview_id": preview.json["preview_id"]},
                                    headers={"Idempotency-Key": "fixture"})
        self.assertEqual(response.status_code, 202, response.json)
        return response.json["run_id"]

    def execute(self, run_id, *, include_detections=True):
        def infer(_, __, ___, inputs, weight, output, config):
            sample, = config["samples"]
            self.assertNotIn("label", sample)
            self.assertFalse(any(inputs.rglob("*.txt")))
            self.assertTrue((inputs / sample["vis_sam"]["path"]).is_file())
            self.assertIsNone(weight)
            self.assertEqual(config["context"], self.context)
            self.assertEqual(config["artifacts"], ["fused_image", "detections"])
            Image.new("RGB", (8, 8)).save(output / "fixture.png")
            artifacts = {"fused_image": "fixture.png"}
            if include_detections:
                (output / "detections.json").write_text("[]", encoding="utf-8")
                artifacts["detections"] = "detections.json"
            return {"samples": [{"sample_key": sample["sample_key"], "artifacts": artifacts}]}

        with (patch("evaluation.worker.infer_model", side_effect=infer) as model,
              patch("evaluation.worker.prepare_metric", return_value=lambda _: MetricValue(0.0, "ok"))):
            self.assertTrue(work_once(self.settings, self.store))
        return model.call_count, self.client.get(f"/api/runs/{run_id}").json

    def test_empty_detections_produce_a_miss_and_zero_ap(self):
        run_id = self.queue()
        calls, status = self.execute(run_id)
        self.assertEqual(calls, 1)
        self.assertEqual(status["status"], "SUCCEEDED")
        self.assertEqual(status["result"]["task_summary"]["detection"]["map50"], 0)
        with self.client.get(f"/api/runs/{run_id}/csv/detection-matches") as response:
            rows = list(csv.DictReader(response.get_data(as_text=True).splitlines()))
        self.assertEqual([(row["status"], row["target_index"]) for row in rows], [("fn", "0")])

    def test_missing_prediction_preserves_fusion_but_suppresses_ap(self):
        run_id = self.queue()
        calls, status = self.execute(run_id, include_detections=False)
        self.assertEqual(calls, 1)
        self.assertEqual(status["status"], "PARTIAL")
        self.assertEqual(status["result"]["metric_status_counts"], {"ok": 1, "failed": 1})
        self.assertIsNone(status["result"]["task_summary"]["detection"]["map50"])

    def test_missing_sam_only_blocks_native_model(self):
        self.sam.unlink()
        response = self.preview()
        self.assertEqual(response.status_code, 422)
        self.assertIn("vis_sam", response.json["error"])
        self.describe_model.return_value = {
            "inputs": ["visible", "infrared"], "artifacts": ["fused_image"],
        }
        with patch("evaluation.api.iqa_resource_paths", return_value=()):
            legacy = self.preview(model_id=self.register(), metrics=None)
        self.assertEqual(legacy.status_code, 200, legacy.json)
        self.assertEqual(len(legacy.json["metrics"]), 18)

    def test_changed_sam_does_not_reach_inference(self):
        run_id = self.queue()
        self.sam.write_bytes(b"changed")
        calls, status = self.execute(run_id)
        self.assertEqual(calls, 0)
        self.assertEqual(status["status"], "FAILED")
        with self.client.get(f"/api/runs/{run_id}/csv/samples") as response:
            self.assertIn("Auxiliary vis_sam digest changed", response.get_data(as_text=True))

    def test_changed_ground_truth_only_blocks_the_task_score(self):
        run_id = self.queue()
        self.label.write_text("", encoding="ascii")
        calls, status = self.execute(run_id)
        self.assertEqual(calls, 1)
        self.assertEqual(status["status"], "PARTIAL")
        self.assertEqual(status["result"]["task_summary"]["detection"]["evaluated_count"], 0)
        result = self.settings.state_root / status["result"]["output_directory"] / "task-results.json"
        task = json.loads(result.read_bytes())["detection"]
        sample, = task["samples"].values()
        self.assertIn("Input digest changed", sample["reason"])

    def test_wrong_class_order_and_counting_are_rejected(self):
        self.describe_model.return_value = {
            "contexts": [{**self.context, "classes": ["Bus", "Car"]}],
        }
        incompatible = self.preview(model_id=self.register())
        self.assertEqual(incompatible.status_code, 422)
        self.assertIn("ordered classes", incompatible.json["error"])
        counting = self.preview(metrics=["counting"])
        self.assertEqual(counting.status_code, 422)
        self.assertIn("Crowd counting", counting.json["error"])

    def downstream(self, classes=("Car", "Bus"), *, default=True):
        model_root = self.settings.model_root
        package = model_root / ("detector-" + "-".join(classes))
        package.mkdir()
        (package / "entry.py").write_text("# detector fixture", encoding="utf-8")
        (package / "checkpoint.pt").write_bytes(b"detector checkpoint")
        payload = {"name": "detector", "kind": "detection", "package": package.name,
                   "entry": "entry.py", "weight": f"{package.name}/checkpoint.pt"}
        self.describe_model.return_value = {"contexts": [{
            "id": "fixture-detection", "dataset_id": "m3fd", "classes": list(classes),
            "inputs": ["fused_image"], "artifacts": ["detections"],
        }]}
        response = self.client.post("/api/model-packages", json=payload)
        self.assertEqual(response.status_code, 201, response.json)
        model_id = response.json["model_id"]
        if default:
            (self.settings.state_root / "downstream-defaults.json").write_text(
                json.dumps({"m3fd": {"detection": model_id}}), encoding="utf-8")
        return model_id

    def test_native_priority_and_explicit_user_cascade(self):
        detector = self.downstream()
        with (patch("evaluation.downstream.resolve_runtime_image", return_value="sha256:fixture"),
              patch("evaluation.downstream.probe_device")):
            native = self.preview()
            self.assertEqual(native.status_code, 200, native.json)
            self.assertEqual(native.json["task_protocol"]["source"], "native")
            for override in ({}, {"downstream_model_id": detector}):
                preview = self.preview(task_mode="cascade", **override)
                self.assertEqual(preview.status_code, 200, preview.json)
                self.assertEqual([step["artifacts"] for step in preview.json["plan"]],
                                 [["fused_image"], ["detections"]])
                self.assertEqual(preview.json["task_protocol"]["weight_source"],
                                 "user" if override else "default")
            self.describe_model.return_value = {"inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}
            automatic = self.preview(model_id=self.register())
            self.assertEqual(automatic.status_code, 200, automatic.json)
            self.assertEqual(automatic.json["task_protocol"]["model_id"], detector)

    def test_downstream_inputs_are_only_fusion_and_failures_preserve_fusion(self):
        self.downstream()
        with (patch("evaluation.downstream.resolve_runtime_image", return_value="sha256:fixture"),
              patch("evaluation.downstream.probe_device")):
            preview = self.preview(task_mode="cascade")
        self.assertEqual(preview.status_code, 200, preview.json)
        response = self.client.post("/api/runs", json={"preview_id": preview.json["preview_id"]},
                                    headers={"Idempotency-Key": "cascade"})
        calls = []

        def infer(_, entry, image, inputs, weight, output, request):
            calls.append(request["artifacts"])
            sample, = request["samples"]
            if request["artifacts"] == ["fused_image"]:
                Image.new("RGB", (8, 8)).save(output / "fused.png")
                return {"samples": [{"sample_key": sample["sample_key"],
                                     "artifacts": {"fused_image": "fused.png"}}]}
            self.assertEqual(request["inputs"], ["fused_image"])
            self.assertEqual(list(path.name for path in inputs.iterdir()), ["fused.png"])
            self.assertNotIn("label", sample)
            self.assertNotIn("vis_sam", sample)
            raise RunnerError("Downstream prediction missing")

        with (patch("evaluation.worker.infer_model", side_effect=infer),
              patch("evaluation.worker.prepare_metric", return_value=lambda _: MetricValue(0.0, "ok"))):
            self.assertTrue(work_once(self.settings, self.store))
        self.assertEqual(calls, [["fused_image"], ["detections"]])
        status = self.client.get(f"/api/runs/{response.json['run_id']}").json
        self.assertEqual(status["status"], "PARTIAL", status)
        self.assertEqual(status["result"]["metric_status_counts"], {"ok": 1, "failed": 1})

    def test_missing_default_and_incompatible_user_weights(self):
        wrong = self.downstream(("Bus", "Car"), default=False)
        explicit = self.preview(task_mode="cascade", downstream_model_id=wrong)
        self.assertEqual(explicit.status_code, 422)
        self.assertIn("ordered classes", explicit.json["error"])
        missing = self.preview(task_mode="cascade")
        self.assertEqual(missing.status_code, 422)
        self.assertIn("No default detection weight", missing.json["unavailable"]["map50"])
        self.assertIn("en", missing.json["available_metrics"])

    def test_llvip_fusion_can_run_without_a_default_detector(self):
        root = self.settings.data_root / "LLVIP"
        for folder in ("inf", "vis", "labels"):
            (root / folder).mkdir(parents=True, exist_ok=True)
        for folder in ("inf", "vis"):
            Image.new("L", (8, 8), 17).save(root / folder / "190001.jpg")
        (root / "labels/190001.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="ascii")
        (root / "val.txt").write_text("190001.jpg\n", encoding="ascii")
        write_catalog(self.settings.data_root, self.settings.catalog_root, (
            DatasetSpec("llvip", "LLVIP", ("val",), ("Person",), "yolo"),
        ))
        self.describe_model.return_value = {"inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}
        model = self.register()
        with patch("evaluation.api.iqa_resource_paths", return_value=()):
            preview = self.preview(dataset_id="llvip", model_id=model, metrics=None)
        self.assertEqual(preview.status_code, 200, preview.json)
        self.assertEqual(len(preview.json["metrics"]), 18)
        self.assertEqual(preview.json["skipped_metrics"], {})
        self.assertNotIn("map50", [metric["id"] for metric in preview.json["metrics"]])
        detection = self.preview(dataset_id="llvip", model_id=model, metrics=["map50"])
        self.assertEqual(detection.status_code, 422)
        self.assertIn("unavailable for this dataset", detection.json["error"])
