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
        result = self.settings.state_root / "runs" / run_id / "task-results.json"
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
