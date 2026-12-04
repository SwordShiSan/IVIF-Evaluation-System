import csv
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from evaluation.api import create_app
from evaluation.datasets import DatasetSpec, write_catalog
from evaluation.metrics import MetricValue
from evaluation.model_runner import RunnerError
from evaluation.run_inputs import Settings
from evaluation.run_plan import Provider, plan_artifacts
from evaluation.run_store import RunStore, runs
from evaluation.worker import _lease_options, cleanup_stale_attempts, work_once


class PlanningTests(unittest.TestCase):
    def test_native_and_cascade_share_one_fusion_call(self):
        for native_outputs in (
            ("fused_image",), ("fused_image", "detections"),
            ("fused_image", "segmentation_mask"),
            ("fused_image", "detections", "segmentation_mask"),
        ):
            native = Provider("model", native_outputs, ("infrared", "visible"))
            available = (
                native, Provider("detector", ("detections",), ("fused_image",)),
                Provider("segmenter", ("segmentation_mask",), ("fused_image",)),
            )
            for required in (("fused_image", "detections"), ("fused_image", "segmentation_mask"),
                             ("fused_image",)):
                with self.subTest(native=native_outputs, metrics=required):
                    steps = plan_artifacts(required, available)
                    self.assertEqual(steps[0]["provider"], "model")
                    self.assertEqual(steps[0]["artifacts"], [item for item in required if item in native_outputs])
                    self.assertEqual(len(steps), 1 if set(required) <= set(native_outputs) else 2)


class WorkerTimeoutTests(unittest.TestCase):
    def test_run_timeout_retains_default_and_accepts_full_dataset_override(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(_lease_options()[2], 7200)
        with patch.dict(os.environ, {"IVIF_WORKER_RUN_TIMEOUT_SECONDS": "28800"}, clear=True):
            self.assertEqual(_lease_options()[2], 28800)


class RunTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.settings = Settings(*(root / part for part in ("data", "catalog", "models", "state", "cache")))
        model = self.settings.model_root / "fixture"
        model.mkdir(parents=True)
        (model / "entry.py").write_text("# Test fixture", encoding="utf-8")
        data = self.settings.data_root / "FMB"
        for modality in ("inf", "vis"):
            path = data / "test" / modality
            path.mkdir(parents=True)
            Image.new("RGB", (12, 12), (100, 75, 200)).save(path / "001.png")
        write_catalog(self.settings.data_root, self.settings.catalog_root, (DatasetSpec("fmb", "FMB", ("test",)),))
        self.client = create_app(self.settings).test_client()
        self.store = RunStore(self.settings.state_root / "runs.sqlite3")
        for target, value in [
            ("resolve_runtime_image", "sha256:testing"),
            ("describe_model", {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}),
            ("probe_metrics", {}), ("probe_device", None),
        ]:
            mock = patch(f"evaluation.api.{target}", return_value=value)
            setattr(self, target, mock.start())
            self.addCleanup(mock.stop)
        response = self.client.post("/api/model-packages", json={
            "name": "fixture", "package": "fixture", "entry": "entry.py",
        })
        self.assertEqual(response.status_code, 201, response.json)
        self.model_id = response.json["model_id"]

    def preview(self, **fields):
        return self.client.post("/api/runs/preview", json={
            "model_id": self.model_id, "dataset_id": "fmb", "metrics": ["en"], **fields,
        })

    def submit(self, preview, key="fixture-run"):
        return self.client.post("/api/runs", json={"preview_id": preview},
                                headers={"Idempotency-Key": key})

    def queue(self):
        preview = self.preview()
        self.assertEqual(preview.status_code, 200, preview.json)
        response = self.submit(preview.json["preview_id"])
        self.assertEqual(response.status_code, 202, response.json)
        return response.json["run_id"]

    def test_explicit_all_and_selected_modes_freeze_the_requested_sample_keys(self):
        for modality in ("inf", "vis"):
            Image.new("RGB", (12, 12), (30, 40, 50)).save(
                self.settings.data_root / "FMB" / "test" / modality / "002.png"
            )
        write_catalog(self.settings.data_root, self.settings.catalog_root,
                      (DatasetSpec("fmb", "FMB", ("test",)),))
        samples = self.client.get("/api/datasets/fmb/samples?scope=test").json["samples"]
        keys = [sample["sample_key"] for sample in samples]
        self.assertEqual(len(keys), 2)

        selected = self.preview(selection_mode="selected", sample_keys=[keys[1]])
        self.assertEqual(selected.status_code, 200, selected.json)
        self.assertEqual(selected.json["planned_count"], 1)

        full = self.preview(selection_mode="all", sample_keys=[keys[1]])
        self.assertEqual(full.status_code, 200, full.json)
        self.assertEqual(full.json["planned_count"], 2)
        self.assertEqual(self.preview(selection_mode="selected", sample_keys=[]).status_code, 422)
        self.assertEqual(self.preview(selection_mode="selected", sample_keys=["unknown"]).status_code, 422)
        self.assertEqual(self.preview(selection_mode="invalid").status_code, 422)
        self.assertEqual(self.preview(sample_ids=["001"]).json["planned_count"], 1)

    def test_source_preview_resolves_sample_keys_and_verifies_asset_digest(self):
        sample = self.client.get("/api/datasets/fmb/samples?scope=test").json["samples"][0]
        url = f"/api/datasets/fmb/samples/{sample['sample_key']}/preview"
        response = self.client.get(url, query_string={"scope": "test", "modality": "visible"})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.mimetype, "image/jpeg")
        self.assertEqual(self.client.get(url, query_string={"scope": "test", "modality": "labels"}).status_code, 422)
        self.assertEqual(self.client.get("/api/datasets/fmb/samples/unknown/preview",
                                         query_string={"scope": "test"}).status_code, 404)

        image = self.settings.data_root / "FMB" / "test" / "vis" / "001.png"
        image.write_bytes(b"changed input")
        changed = self.client.get(url, query_string={"scope": "test", "modality": "visible"})
        self.assertEqual(changed.status_code, 409)

    def test_preview_submission_and_csv(self):
        self.assertEqual(self.client.get("/api/health/live").json, {"status": "live"})
        ready = self.client.get("/api/health/ready")
        self.assertEqual(ready.status_code, 200, ready.json)
        self.assertEqual(ready.json["status"], "ready")
        preview_id = self.preview().json["preview_id"]
        run_id = self.submit(preview_id).json["run_id"]
        self.assertEqual(self.submit(preview_id).json["run_id"], run_id)
        self.assertEqual(self.submit(self.preview(seed=3).json["preview_id"]).status_code, 409)

        def infer(_, __, image, inputs, weight, output, configuration):
            sample = configuration["samples"][0]
            self.assertEqual(image, "sha256:testing")
            self.assertTrue((inputs / sample["visible"]["path"]).exists())
            self.assertIsNone(weight)
            Image.new("RGB", (12, 12)).save(output / "fixture.png")
            return {"samples": [{"sample_key": sample["sample_key"],
                                 "artifacts": {"fused_image": "fixture.png"}}]}

        with (patch("evaluation.worker.infer_model", side_effect=infer) as model,
              patch("evaluation.worker.prepare_metric", return_value=lambda _: MetricValue(0.0, "ok"))):
            self.assertTrue(work_once(self.settings, self.store))
            model.assert_called_once()
        status = self.client.get(f"/api/runs/{run_id}")
        self.assertEqual(status.json["status"], "SUCCEEDED", status.json)
        response = self.client.get(f"/api/runs/{run_id}/csv/samples")
        with response:
            rows = list(csv.DictReader(response.get_data(as_text=True).splitlines()))
        self.assertEqual((rows[0]["metric"], rows[0]["score"], rows[0]["device"]), ("en", "0.0", "cpu"))
        self.assertEqual(status.json["attempt_count"], 1)
        self.assertTrue(status.json["result"]["output_directory"].endswith(".attempt-1"))
        config = self.settings.state_root / status.json["result"]["output_directory"] / "config.json"
        self.assertIsInstance(json.loads(config.read_text(encoding="utf-8"))["samples"][0]["seed"], int)

    def test_missing_fusion_remains_in_denominator(self):
        run_id = self.queue()
        with patch("evaluation.worker.infer_model", return_value={"samples": []}):
            self.assertTrue(work_once(self.settings, self.store))
        status = self.client.get(f"/api/runs/{run_id}").json
        self.assertEqual(status["status"], "FAILED")
        self.assertEqual(status["result"]["metric_status_counts"], {"failed": 1})

    def test_changed_source_is_not_sent_to_runner(self):
        run_id = self.queue()
        path = self.settings.data_root / "FMB" / "test" / "vis" / "001.png"
        path.write_bytes(b"changed")
        with patch("evaluation.worker.infer_model") as model:
            self.assertTrue(work_once(self.settings, self.store))
            model.assert_not_called()
        response = self.client.get(f"/api/runs/{run_id}/csv/samples")
        with response:
            self.assertIn("Input digest changed", response.get_data(as_text=True))

    def test_preview_reports_resource_and_device_failures(self):
        self.probe_metrics.return_value = {"niqe": "cache missing"}
        unavailable = self.preview(metrics=["niqe"], device="cpu")
        self.assertEqual(unavailable.status_code, 422)
        self.assertEqual(unavailable.json["unavailable"], {"niqe": "cache missing"})
        self.probe_metrics.return_value = {}
        self.probe_device.side_effect = RunnerError("CUDA device cuda:2 is unavailable")
        unavailable = self.preview(device="cuda:2")
        self.assertIn("CUDA device cuda:2 is unavailable", unavailable.json["error"])

    def test_workers_claim_one_run_once(self):
        run_id = self.queue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: self.store.claim(), range(2)))
        self.assertEqual([item["id"] for item in claims if item], [run_id])

    def expire(self, run_id):
        with self.store.engine.begin() as connection:
            connection.execute(runs.update().where(runs.c.id == run_id)
                               .values(lease_expires_at="2000-01-01T00:00:00+00:00"))

    def test_expired_lease_is_reclaimed_and_stale_owner_is_fenced(self):
        run_id = self.queue()
        first = self.store.claim("first", lease_seconds=30, max_attempts=2)
        self.assertEqual(first["attempt_count"], 1)
        self.expire(run_id)
        second = self.store.claim("second", lease_seconds=30, max_attempts=2)
        self.assertEqual(second["attempt_count"], 2)
        self.assertNotEqual(first["lease_token"], second["lease_token"])
        self.assertFalse(self.store.finish(run_id, first["lease_token"], "SUCCEEDED", {}))
        self.assertTrue(self.store.finish(run_id, second["lease_token"], "SUCCEEDED", {"ok": True}))

    def test_expired_run_becomes_failed_after_attempt_limit(self):
        run_id = self.queue()
        self.assertEqual(self.store.claim("first", lease_seconds=30, max_attempts=2)["attempt_count"], 1)
        self.expire(run_id)
        self.assertEqual(self.store.claim("second", lease_seconds=30, max_attempts=2)["attempt_count"], 2)
        self.expire(run_id)
        self.assertIsNone(self.store.claim("third", lease_seconds=30, max_attempts=2))
        record = self.store.get(runs, run_id)
        self.assertEqual(record["status"], "FAILED")
        self.assertEqual(record["attempt_count"], 2)
        self.assertIn("retry limit", record["last_error"])

    def test_cleanup_removes_only_scratch_without_a_live_lease(self):
        run_id = self.queue()
        run_root = self.settings.state_root / "runs"
        run_root.mkdir(parents=True)
        stale = run_root / f".{'b' * 32}-old"
        active = self.store.claim("active", lease_seconds=30, max_attempts=2)
        stale.mkdir()
        live = run_root / f".{run_id}-active"
        live.mkdir()
        removed = cleanup_stale_attempts(self.settings, self.store)
        self.assertIn(stale.name, removed)
        self.assertFalse(stale.exists())
        self.assertTrue(live.is_dir())
        self.assertEqual(active["lease_token"], self.store.get(runs, run_id)["lease_token"])
