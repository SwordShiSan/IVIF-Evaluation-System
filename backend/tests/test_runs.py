import csv
import json
import os
import subprocess
import sys
import textwrap
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from evaluation.api import _nvidia_telemetry, create_app
from evaluation.datasets import DatasetSpec, write_catalog
from evaluation.metrics import MetricValue
from evaluation.model_runner import RunnerError
from evaluation.run_inputs import Settings
from evaluation.run_plan import Provider, plan_artifacts
from evaluation.run_store import RunStore, runs
from evaluation.worker import _lease_options, cleanup_stale_attempts, supervised_work_once, work_once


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
        ddl_root = self.settings.data_root / "DDL-12" / "llsn" / "test"
        (ddl_root / "Infrared").mkdir(parents=True)
        (ddl_root / "Visible").mkdir(parents=True)
        Image.new("L", (12, 12), 80).save(ddl_root / "Infrared" / "001.png")
        Image.new("RGB", (12, 12), (120, 110, 100)).save(ddl_root / "Visible" / "001.png")
        write_catalog(self.settings.data_root, self.settings.catalog_root, (
            DatasetSpec("fmb", "FMB", ("test",)), DatasetSpec("ddl-12", "DDL-12", ("conditions",)),
        ))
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
        self.assertEqual(status.json["progress"]["stage"], "publishing")
        self.assertEqual(status.json["progress"]["phase_index"], status.json["progress"]["phase_count"])
        response = self.client.get(f"/api/runs/{run_id}/csv/samples")
        with response:
            rows = list(csv.DictReader(response.get_data(as_text=True).splitlines()))
        self.assertEqual((rows[0]["metric"], rows[0]["score"], rows[0]["device"]), ("en", "0.0", "cpu"))
        self.assertEqual(status.json["attempt_count"], 1)
        self.assertTrue(status.json["result"]["output_directory"].endswith(".attempt-1"))
        config = self.settings.state_root / status.json["result"]["output_directory"] / "config.json"
        self.assertIsInstance(json.loads(config.read_text(encoding="utf-8"))["samples"][0]["seed"], int)

    def test_preprocessor_registration_and_preview_are_bound_to_supported_degradation_conditions(self):
        package = self.settings.model_root / "dfpir"
        package.mkdir()
        (package / "entry.py").write_text("# preprocessor fixture", encoding="utf-8")
        weights = package / "dfpir.pth"
        weights.write_bytes(b"fixture checkpoint")
        self.describe_model.return_value = {"inputs": ["visible"], "artifacts": ["enhanced_visible"]}
        registered = self.client.post("/api/model-packages", json={
            "name": "DFPIR fixture", "package": "dfpir", "entry": "entry.py",
            "weight": "dfpir/dfpir.pth", "kind": "preprocessor",
            "preprocessor_dataset_id": "ddl-12", "supported_conditions": ["llsn"],
        })
        self.assertEqual(registered.status_code, 201, registered.json)

        common = {"model_id": self.model_id, "dataset_id": "ddl-12", "scope": "test",
                  "condition": "llsn", "metrics": ["piqe"], "device": "cpu"}
        with patch("evaluation.api.probe_metrics", return_value={}):
            supported = self.client.post("/api/runs/preview", json=common | {
                "preprocessor_model_id": registered.json["model_id"],
            })
            unsupported = self.client.post("/api/runs/preview", json=common | {
                "condition": "IR_Noise", "preprocessor_model_id": registered.json["model_id"],
            })
        self.assertEqual(supported.status_code, 200, supported.json)
        self.assertEqual(supported.json["preprocessor"], {
            "model_id": registered.json["model_id"], "condition": "llsn",
        })
        self.assertEqual(unsupported.status_code, 422)
        self.assertIn("supported degradation condition", unsupported.json["error"])

    def test_multimodal_preprocessor_freezes_automatic_and_manual_input(self):
        package = self.settings.model_root / "dual"
        package.mkdir()
        (package / "entry.py").write_text("# fixture", encoding="utf-8")
        (package / "weight.pth").write_bytes(b"weight")
        self.describe_model.return_value = {"contexts": [
            {"id": modality, "dataset_id": "ddl-12", "classes": [], "inputs": [modality],
             "artifacts": [f"enhanced_{modality}"]} for modality in ("visible", "infrared")
        ]}
        registered = self.client.post("/api/model-packages", json={
            "name": "dual", "package": "dual", "entry": "entry.py", "weight": "dual/weight.pth",
            "kind": "preprocessor", "preprocessor_dataset_id": "ddl-12", "supported_conditions": ["llsn", "IR_Noise"],
            "condition_inputs": {"llsn": "visible", "IR_Noise": "infrared"},
        })
        self.assertEqual(registered.status_code, 201, registered.json)
        common = {"model_id": self.model_id, "dataset_id": "ddl-12", "scope": "test", "metrics": ["piqe"],
                  "device": "cpu", "preprocessor_model_id": registered.json["model_id"]}
        for choice, expected in (("auto", "visible"), ("infrared", "infrared")):
            response = self.client.post("/api/runs/preview", json=common | {"preprocessor_input": choice})
            self.assertEqual(response.status_code, 200, response.json)
            self.assertEqual(response.json["preprocessor"]["input_by_condition"], {"llsn": expected})
        response = self.client.post("/api/runs/preview", json=common | {"preprocessor_input": "other"})
        self.assertEqual(response.status_code, 422)

    def test_node_qualified_run_url_serves_workbench_entry(self):
        response = self.client.get("/runs/10358/main/" + "a" * 32)
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.content_type)
        self.assertIn(b"IVIF", response.data)
        response.close()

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
        with patch("evaluation.api.gpu_uuid", return_value="GPU-22222222-2222-2222-2222-222222222222"):
            unavailable = self.preview(device="cuda:2")
        self.assertIn("CUDA device cuda:2 is unavailable", unavailable.json["error"])

    def test_workers_claim_one_run_once(self):
        run_id = self.queue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: self.store.claim(), range(2)))
        self.assertEqual([item["id"] for item in claims if item], [run_id])

    def test_idle_gpu_worker_does_not_probe_or_initialize_cuda(self):
        with (patch("evaluation.worker.cleanup_stale_attempts"),
              patch("evaluation.fleet.gpu_has_memory") as gpu_probe):
            self.assertFalse(supervised_work_once(self.settings, self.store, device="cuda:0"))
        gpu_probe.assert_not_called()

    def test_gpu_worker_checks_memory_only_after_a_run_is_queued(self):
        with patch("evaluation.api.gpu_uuid", return_value="GPU-00000000-0000-0000-0000-000000000000"):
            preview = self.preview(device="cuda:0")
        self.assertEqual(preview.status_code, 200, preview.json)
        run_id = self.submit(preview.json["preview_id"], key="gpu-worker-run").json["run_id"]
        with (patch("evaluation.worker.cleanup_stale_attempts"),
              patch("evaluation.fleet.gpu_has_memory", return_value=False) as gpu_probe):
            self.assertFalse(supervised_work_once(self.settings, self.store, device="cuda:0"))
        gpu_probe.assert_called_once_with("cuda:0")
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json["status"], "QUEUED")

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

    def test_progress_is_fenced_by_the_current_lease(self):
        run_id = self.queue()
        first = self.store.claim("first", lease_seconds=30, max_attempts=2)
        old_progress = {"stage": "model_inference", "label": "融合模型推理", "phase_index": 2, "phase_count": 5}
        self.assertTrue(self.store.set_progress(run_id, first["lease_token"], old_progress))
        self.expire(run_id)
        second = self.store.claim("second", lease_seconds=30, max_attempts=2)
        new_progress = {"stage": "metric", "label": "计算 EN 指标", "phase_index": 3, "phase_count": 5}
        self.assertFalse(self.store.set_progress(run_id, first["lease_token"], old_progress))
        self.assertTrue(self.store.set_progress(run_id, second["lease_token"], new_progress))
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json["progress"], new_progress)

    def test_worker_process_exit_reclaims_run_and_publishes_only_retry_output(self):
        run_id = self.queue()
        state = str(self.settings.state_root)
        child_cwd = Path(__file__).resolve().parents[1]
        interrupted_script = textwrap.dedent("""
            import sys
            from pathlib import Path
            from evaluation.run_store import RunStore
            state = Path(sys.argv[1])
            store = RunStore(state / \"runs.sqlite3\")
            run = store.claim(\"interrupted-worker\", lease_seconds=30, max_attempts=2)
            assert run is not None
            store.set_progress(run[\"id\"], run[\"lease_token\"], {
                \"stage\": \"model_inference\", \"label\": \"融合模型推理\", \"phase_index\": 2,
                \"phase_count\": 5, \"updated_at\": \"2026-12-06T00:00:00+00:00\",
            })
            scratch = state / \"runs\" / (\".\" + run[\"id\"] + \"-interrupted\")
            scratch.mkdir(parents=True)
            (scratch / \"partial.tmp\").write_text(\"incomplete\", encoding=\"utf-8\")
            print(run[\"lease_token\"])
        """)
        crashed = subprocess.run([sys.executable, "-c", interrupted_script, state], cwd=child_cwd,
                                 capture_output=True, text=True, check=True)
        stale_token = crashed.stdout.strip()
        self.assertTrue(stale_token)
        self.expire(run_id)
        retry_script = textwrap.dedent("""
            import json, sys, os, time
            from pathlib import Path
            from evaluation.run_inputs import Settings
            from evaluation.run_store import RunStore
            from evaluation.worker import cleanup_stale_attempts
            state = Path(sys.argv[1])
            settings = Settings(state.parent / \"data\", state.parent / \"catalog\",
                                state.parent / \"models\", state, state.parent / \"cache\")
            store = RunStore(state / \"runs.sqlite3\")
            scratch = state / \"runs\" / (\".\" + sys.argv[3] + \"-interrupted\")
            os.utime(scratch, (time.time() - 90000, time.time() - 90000))
            assert not cleanup_stale_attempts(settings, store)  # Expired RUNNING is still protected.
            run = store.claim(\"restarted-worker\", lease_seconds=30, max_attempts=2)
            assert run is not None and run[\"attempt_count\"] == 2
            output = state / \"runs\" / (run[\"id\"] + \".attempt-2\")
            output.mkdir(parents=True)
            (output / \"samples.csv\").write_text(\"metric,score\\\\nen,1\\\\n\", encoding=\"utf-8\")
            progress = {\"stage\": \"publishing\", \"label\": \"校验并发布结果\", \"phase_index\": 5,
                        \"phase_count\": 5, \"updated_at\": \"2026-12-06T00:01:00+00:00\"}
            assert not store.set_progress(run[\"id\"], sys.argv[2], progress)
            assert store.set_progress(run[\"id\"], run[\"lease_token\"], progress)
            result = {\"output_directory\": \"runs/\" + output.name, \"csv\": [\"samples.csv\"]}
            assert store.finish(run[\"id\"], run[\"lease_token\"], \"SUCCEEDED\", result)
            removed = cleanup_stale_attempts(settings, store)
            print(json.dumps({\"removed\": removed, \"output\": result[\"output_directory\"]}))
        """)
        retried = subprocess.run([sys.executable, "-c", retry_script, state, stale_token, run_id], cwd=child_cwd,
                                 capture_output=True, text=True, check=True)
        response = json.loads(retried.stdout.strip())
        self.assertIn(f".{run_id}-interrupted", response["removed"])
        self.assertEqual(response["output"], f"runs/{run_id}.attempt-2")
        record = self.store.get(runs, run_id)
        self.assertEqual(record["status"], "SUCCEEDED")
        self.assertEqual(record["attempt_count"], 2)
        self.assertFalse((self.settings.state_root / "runs" / f".{run_id}-interrupted").exists())
        self.assertTrue((self.settings.state_root / record["result"]["output_directory"] / "samples.csv").is_file())

    def test_run_purpose_is_frozen_and_filterable(self):
        acceptance = self.preview(purpose="acceptance")
        self.assertEqual(acceptance.status_code, 200, acceptance.json)
        run_id = self.submit(acceptance.json["preview_id"], key="acceptance-run").json["run_id"]
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json["purpose"], "acceptance")
        records = self.client.get("/api/runs?purpose=acceptance").json["runs"]
        self.assertEqual([row["id"] for row in records], [run_id])
        self.assertEqual(self.preview(purpose=[]).status_code, 422)

    def test_device_endpoint_reports_timestamped_shared_gpu_telemetry(self):
        uuid = "GPU-22222222-2222-2222-2222-222222222222"
        with (patch("evaluation.api._cuda_inventory", return_value={
                  "healthy": [{"device": "cuda:2", "name": "RTX Test", "gpu_uuid": uuid}], "failed": [],
              }),
              patch("evaluation.api._nvidia_telemetry", return_value=([{
                  "physical_index": 4, "gpu_uuid": uuid,
                  "name": "RTX Test", "memory_used_mb": 1536, "memory_total_mb": 24576,
                  "memory_free_mb": 23040, "utilization_percent": 42, "telemetry_issue": None,
              }], None))):
            response = self.client.get("/api/devices")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["gpu_telemetry"]["scope"], "local")
        row = response.json["gpu_telemetry"]["devices"][0]
        self.assertEqual((row["device"], row["gpu_uuid"], row["memory_used_mb"],
                          row["memory_free_mb"], row["utilization_percent"], row["status"],
                          row["physical_index"]),
                         ("cuda:2", uuid, 1536, 23040, 42, "available", 4))
        self.assertTrue(row["cuda_healthy"])
        self.assertTrue(row["recommendable"])
        self.assertTrue(response.json["gpu_telemetry"]["captured_at"])

    def test_device_telemetry_keeps_unsupported_values_without_failing(self):
        uuid = "GPU-33333333-3333-3333-3333-333333333333"
        with (patch("evaluation.api._cuda_inventory", return_value={
                  "healthy": [{"device": "cuda:2", "name": "RTX Test", "gpu_uuid": uuid}], "failed": [],
              }),
              patch("evaluation.api._nvidia_telemetry", return_value=([{
                  "physical_index": 4, "gpu_uuid": uuid,
                  "name": "RTX Test", "memory_used_mb": None, "memory_total_mb": None,
                  "memory_free_mb": None, "utilization_percent": None, "telemetry_issue": None,
              }], None))):
            response = self.client.get("/api/devices")
        self.assertEqual(response.status_code, 200)
        row = response.json["gpu_telemetry"]["devices"][0]
        self.assertEqual(row["memory_used_mb"], None)
        self.assertEqual(row["utilization_percent"], None)
        self.assertEqual(row["status"], "unknown")

    def test_device_telemetry_maps_logical_indices_to_physical_gpu_by_uuid(self):
        physical8 = "GPU-88888888-8888-8888-8888-888888888888"
        physical9 = "GPU-99999999-9999-9999-9999-999999999999"
        with (patch("evaluation.api._cuda_inventory", return_value={
                  "healthy": [
                      {"device": "cuda:7", "name": "RTX 3090", "gpu_uuid": physical8},
                      {"device": "cuda:8", "name": "RTX 3090", "gpu_uuid": physical9},
                  ], "failed": [],
              }),
              patch("evaluation.api._nvidia_telemetry", return_value=([{
                  "physical_index": 8, "gpu_uuid": physical8, "name": "RTX 3090",
                  "memory_used_mb": 100, "memory_total_mb": 24576, "memory_free_mb": 24476,
                  "utilization_percent": 0, "telemetry_issue": None,
              }, {
                  "physical_index": 9, "gpu_uuid": physical9, "name": "RTX 3090",
                  "memory_used_mb": 200, "memory_total_mb": 24576, "memory_free_mb": 24376,
                  "utilization_percent": 2, "telemetry_issue": None,
              }, {
                  "physical_index": 7, "gpu_uuid": None, "name": "",
                  "memory_used_mb": None, "memory_total_mb": None, "memory_free_mb": None,
                  "utilization_percent": None, "telemetry_issue": "Unknown device handle",
              }], "nvidia-smi reported an inaccessible physical GPU"))):
            response = self.client.get("/api/devices")
        self.assertEqual(response.status_code, 200)
        rows = {row["device"]: row for row in response.json["gpu_telemetry"]["devices"]}
        self.assertEqual((rows["cuda:7"]["physical_index"], rows["cuda:7"]["gpu_uuid"]), (8, physical8))
        self.assertEqual((rows["cuda:8"]["physical_index"], rows["cuda:8"]["gpu_uuid"]), (9, physical9))
        self.assertEqual(rows["physical:7"]["status"], "unavailable")
        self.assertFalse(rows["physical:7"]["cuda_healthy"])

    def test_nvidia_telemetry_fallback_isolates_failed_gpu_and_keeps_its_uuid(self):
        healthy_uuid = "GPU-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        failed_uuid = "GPU-bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        queried = []

        def run(command, **_kwargs):
            if len(command) > 1 and command[1].startswith("--query-gpu="):
                return subprocess.CompletedProcess(command, 1, "", "one GPU is unreachable")
            if len(command) > 1 and command[1] == "-L":
                return subprocess.CompletedProcess(command, 0,
                    f"GPU 0: RTX A (UUID: {healthy_uuid})\nGPU 1: RTX B (UUID: {failed_uuid})\n", "")
            if len(command) > 1 and command[1] == "-i":
                index = int(command[2])
                queried.append(index)
                if index == 0:
                    return subprocess.CompletedProcess(command, 0,
                        f"0, {healthy_uuid}, RTX A, 10, 24576, 24566, 4\n", "")
                return subprocess.CompletedProcess(command, 1, "", "Unknown GPU handle")
            raise AssertionError(f"unexpected nvidia-smi command: {command}")

        with patch("evaluation.api.subprocess.run", side_effect=run):
            rows, issue = _nvidia_telemetry()
        self.assertIn("one GPU is unreachable", issue)
        self.assertEqual(set(queried), {0, 1})
        by_uuid = {row["gpu_uuid"]: row for row in rows}
        self.assertEqual(by_uuid[healthy_uuid]["memory_free_mb"], 24566)
        self.assertEqual(by_uuid[failed_uuid]["physical_index"], 1)
        self.assertEqual(by_uuid[failed_uuid]["telemetry_issue"], "Unknown GPU handle")

    def test_queued_run_can_be_cancelled_and_is_not_claimed(self):
        run_id = self.queue()
        response = self.client.post(f"/api/runs/{run_id}/cancel", json={})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json["status"], "CANCELLED")
        self.assertFalse(work_once(self.settings, self.store))
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json["status"], "CANCELLED")

    def test_running_run_rejects_queued_only_cancellation(self):
        run_id = self.queue()
        self.assertEqual(self.store.claim("cpu-worker", device="cpu")["id"], run_id)
        response = self.client.post(f"/api/runs/{run_id}/cancel", json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json["status"], "RUNNING")

    def test_excluded_gpu_is_rejected_before_slow_preview_probe(self):
        uuid = "GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125"
        with (patch.dict(os.environ, {"IVIF_GPU_EXCLUDED_UUIDS": uuid}),
              patch("evaluation.api.gpu_uuid", return_value=uuid),
              patch("evaluation.api.preview_run") as preview_run):
            response = self.preview(device="cuda:8")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["device"], "cuda:8")
        self.assertEqual(response.json["gpu_uuid"], uuid)
        preview_run.assert_not_called()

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
        import os, time
        os.utime(stale, (time.time() - 90000, time.time() - 90000))
        live = run_root / f".{run_id}-active"
        live.mkdir()
        removed = cleanup_stale_attempts(self.settings, self.store)
        self.assertIn(stale.name, removed)
        self.assertFalse(stale.exists())
        self.assertTrue(live.is_dir())
        self.assertEqual(active["lease_token"], self.store.get(runs, run_id)["lease_token"])
