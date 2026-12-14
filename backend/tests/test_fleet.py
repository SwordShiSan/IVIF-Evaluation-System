import os
import base64
import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sqlalchemy.dialects.sqlite import insert

from evaluation.fleet import (
    _cuda_uuid_map, _sync_catalog_snapshot, catalog_snapshot, gpu_has_memory, gpu_uuid, issue_node_token,
    verify_node_token,
)
from evaluation.campus_service import create_service
from evaluation.run_store import RunStore, algorithm_catalog, dataset_catalog, models, previews


class FleetTokenTests(unittest.TestCase):
    def test_node_token_is_limited_by_origin_node_and_expiry(self):
        secret = b"f" * 48
        token = issue_node_token("10343", "http://127.0.0.1:18080", secret=secret, now_seconds=100)
        self.assertTrue(verify_node_token(token, "10343", "http://127.0.0.1:18080", secret=secret,
                                          now_seconds=101))
        self.assertFalse(verify_node_token(token, "10358", "http://127.0.0.1:18080", secret=secret,
                                           now_seconds=101))
        self.assertFalse(verify_node_token(token, "10343", "http://localhost:18080", secret=secret,
                                           now_seconds=101))
        self.assertFalse(verify_node_token(token, "10343", "http://127.0.0.1:18080", secret=secret,
                                           now_seconds=700))
        payload, signature = token.split(".")
        tampered = payload[:-1] + ("A" if payload[-1] != "A" else "B") + "." + signature
        self.assertFalse(verify_node_token(tampered, "10343", "http://127.0.0.1:18080", secret=secret,
                                           now_seconds=101))
        self.assertFalse(verify_node_token(token, "10343", None, secret=secret, now_seconds=101))

    def test_gpu_memory_probe_is_explicit_and_fails_closed(self):
        good = type("Result", (), {"stdout": "12000\n"})()
        with (patch.dict(os.environ, {"IVIF_GPU_MIN_FREE_MB": "8192"}),
              patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:0": "GPU-11111111-1111-1111-1111-111111111111"}),
              patch("evaluation.fleet.subprocess.run", return_value=good) as run):
            self.assertTrue(gpu_has_memory("cuda:0"))
            self.assertIn("GPU-11111111-1111-1111-1111-111111111111", run.call_args.args[0])
        low = type("Result", (), {"stdout": "2000\n"})()
        with (patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:0": "GPU-11111111-1111-1111-1111-111111111111"}),
              patch("evaluation.fleet.subprocess.run", return_value=low) as run):
            self.assertFalse(gpu_has_memory("cuda:0"))
            self.assertIn("GPU-11111111-1111-1111-1111-111111111111", run.call_args.args[0])
        with (patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:1": "GPU-22222222-2222-2222-2222-222222222222"}),
              patch("evaluation.fleet.subprocess.run", side_effect=OSError("nvidia-smi missing"))):
            self.assertFalse(gpu_has_memory("cuda:1"))
        self.assertTrue(gpu_has_memory("cpu"))

    def test_gpu_memory_probe_falls_back_to_torch_when_nvidia_smi_fails(self):
        torch_result = subprocess.CompletedProcess([], 0, "12288\n", "")
        with (patch.dict(os.environ, {"IVIF_GPU_MIN_FREE_MB": "8192",
                                      "IVIF_GPU_MEMORY_PROBE_TIMEOUT_SECONDS": "31"}),
              patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:8": "GPU-88888888-8888-8888-8888-888888888888"}),
              patch("evaluation.fleet.subprocess.run", side_effect=[OSError("NVML unavailable"), torch_result]) as run):
            self.assertTrue(gpu_has_memory("cuda:8"))
            self.assertEqual(run.call_count, 2)
            fallback_command = run.call_args_list[1].args[0]
            self.assertIn("mem_get_info", fallback_command[3])
            self.assertEqual(fallback_command[-1], "8")
            self.assertEqual(run.call_args_list[1].kwargs["timeout"], 31)

    def test_gpu_memory_torch_fallback_times_out_and_fails_closed(self):
        timeout = subprocess.TimeoutExpired(["python"], timeout=45)
        with (patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:8": "GPU-88888888-8888-8888-8888-888888888888"}),
              patch("evaluation.fleet.subprocess.run", side_effect=[OSError("NVML unavailable"), timeout])):
            self.assertFalse(gpu_has_memory("cuda:8"))

    def test_gpu_memory_fallback_timeout_is_bounded(self):
        torch_result = subprocess.CompletedProcess([], 0, "12288\n", "")
        with (patch.dict(os.environ, {"IVIF_GPU_MEMORY_PROBE_TIMEOUT_SECONDS": "999"}),
              patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:8": "GPU-88888888-8888-8888-8888-888888888888"}),
              patch("evaluation.fleet.subprocess.run", side_effect=[OSError("NVML unavailable"), torch_result]) as run):
            self.assertTrue(gpu_has_memory("cuda:8"))
            self.assertEqual(run.call_args_list[1].kwargs["timeout"], 120)

    def test_cuda_uuid_uses_torch_logical_index_mapping(self):
        expected = "GPU-88888888-8888-8888-8888-888888888888"
        with patch("evaluation.fleet._cuda_uuid_map", return_value={"cuda:7": expected}):
            self.assertEqual(gpu_uuid("cuda:7"), expected)
            self.assertIsNone(gpu_uuid("physical:7"))

    def test_cuda_uuid_reads_startup_uuid_map_when_torch_has_no_uuid_property(self):
        expected = "GPU-4f7210e2-0fb2-ae2c-d7b4-d0d4db1502a9"
        _cuda_uuid_map.cache_clear()
        try:
            with patch.dict(os.environ, {"IVIF_GPU_UUID_MAP": f"0=GPU-11111111-1111-1111-1111-111111111111;7={expected}"}):
                self.assertEqual(gpu_uuid("cuda:7"), expected)
        finally:
            _cuda_uuid_map.cache_clear()

    def test_campus_api_accepts_basic_login_and_origin_limited_node_token(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("data", "catalog", "models", "state", "cache"):
                (root / name).mkdir()
            auth_file = root / "auth.sha256"
            auth_file.write_text("demo:" + hashlib.sha256(b"secret").hexdigest(), encoding="ascii")
            auth_file.chmod(0o600)
            token_file = root / "fleet-token.key"
            token_file.write_bytes(b"x" * 48)
            token_file.chmod(0o600)
            environment = {
                "IVIF_DATA_ROOT": str(root / "data"), "IVIF_CATALOG_ROOT": str(root / "catalog"),
                "IVIF_MODEL_ROOT": str(root / "models"), "IVIF_STATE_ROOT": str(root / "state"),
                "IVIF_IQA_CACHE": str(root / "cache"), "IVIF_AUTH_HASH_FILE": str(auth_file),
                "IVIF_FLEET_TOKEN_SECRET_FILE": str(token_file),
                "IVIF_FLEET_ALLOWED_ORIGINS": "http://127.0.0.1:18080",
            }
            with patch.dict(os.environ, environment):
                client = create_service().test_client()
                unauthorized = client.get("/api/metrics", headers={"Origin": "http://127.0.0.1:18080"})
                self.assertEqual(unauthorized.status_code, 401)
                self.assertNotIn("WWW-Authenticate", unauthorized.headers)
                self.assertEqual(unauthorized.headers["Access-Control-Allow-Origin"], "http://127.0.0.1:18080")
                page_unauthorized = client.get("/new")
                self.assertEqual(page_unauthorized.status_code, 401)
                self.assertIn("WWW-Authenticate", page_unauthorized.headers)
                basic = "Basic " + base64.b64encode(b"demo:secret").decode("ascii")
                preflight = client.options("/api/devices", headers={
                    "Origin": "http://127.0.0.1:18080", "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "authorization",
                })
                self.assertEqual(preflight.status_code, 204)
                self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], "http://127.0.0.1:18080")
                config = client.get("/api/fleet/config", headers={
                    "Authorization": basic, "Origin": "http://127.0.0.1:18080",
                })
                self.assertEqual(config.status_code, 200, config.get_data(as_text=True))
                node_id = config.json["node_id"]
                token = next(node["token"] for node in config.json["nodes"] if node["id"] == node_id)
                bearer = {"Authorization": "Bearer " + token, "Origin": "http://127.0.0.1:18080"}
                self.assertEqual(client.get("/api/metrics", headers=bearer).status_code, 200)
                same_origin_config = client.get("/api/fleet/config", base_url="http://127.0.0.1:18080",
                                                headers={"Authorization": basic})
                self.assertEqual(same_origin_config.status_code, 200)
                same_origin_token = next(node["token"] for node in same_origin_config.json["nodes"]
                                         if node["id"] == same_origin_config.json["node_id"])
                same_origin_response = client.get("/api/metrics", base_url="http://127.0.0.1:18080",
                                                  headers={"Authorization": "Bearer " + same_origin_token})
                self.assertEqual(same_origin_response.status_code, 200,
                                 same_origin_response.get_data(as_text=True))
                invalid_bearer = client.get("/api/metrics", headers={
                    "Authorization": "Bearer expired.invalid", "Origin": "http://127.0.0.1:18080",
                })
                self.assertEqual(invalid_bearer.status_code, 403)
                self.assertEqual(invalid_bearer.json["code"], "node_token_invalid")
                self.assertNotIn("WWW-Authenticate", invalid_bearer.headers)
                blocked = client.get("/api/metrics", headers={
                    "Authorization": "Bearer " + token, "Origin": "http://evil.example",
                })
                self.assertEqual(blocked.status_code, 403)


class FleetStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.store = RunStore(root / "state" / "runs.sqlite3")
        self.addCleanup(self.store.engine.dispose)

    def enqueue(self, run_id, device):
        preview = {"id": "preview-" + run_id, "snapshot": {
            "device": device, "dataset_id": "fmb", "samples": [],
        }}
        self.store.put(previews, preview["id"], snapshot=preview["snapshot"])
        self.store.submit(run_id, "request-" + run_id, preview)

    def test_workers_claim_independent_gpu_queues_but_not_same_gpu_twice(self):
        first, second, third = "a" * 32, "b" * 32, "c" * 32
        self.enqueue(first, "cuda:0")
        self.enqueue(second, "cuda:1")
        self.enqueue(third, "cuda:0")
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda request: self.store.claim(request[0], device=request[1]),
                                   (("cuda-0-worker", "cuda:0"), ("cuda-1-worker", "cuda:1"))))
        self.assertEqual({item["id"] for item in claims if item}, {first, second})
        self.assertIsNone(self.store.claim("second-cuda-0-worker", device="cuda:0"))
        counts = self.store.device_queue_counts()
        self.assertEqual(counts["cuda:0"], {"queued_runs": 1, "running_runs": 1})
        self.assertEqual(counts["cuda:1"], {"queued_runs": 0, "running_runs": 1})

    def test_catalog_snapshot_sync_replaces_only_catalog_metadata_and_checks_digest(self):
        self.store.put(models, "model-1", package={"name": "Pixel average", "package": "pixel_average"})
        with self.store.engine.begin() as connection:
            connection.execute(insert(algorithm_catalog).values(
                model_id="model-1", algorithm_id="pixel-average", version="v1", status="published",
                metadata={"family": "fusion"}, created_at="2026-12-13T00:00:00+00:00",
                updated_at="2026-12-13T00:00:00+00:00",
            ))
            connection.execute(insert(dataset_catalog).values(
                release_id="release-1", dataset_id="fmb", version="v1", status="published",
                manifest_sha256="a" * 64, manifest_path="catalog/fmb.json", source={"source": "fixture"},
                cleaning_report={"items": 1}, created_at="2026-12-13T00:00:00+00:00",
                published_at="2026-12-13T00:00:00+00:00", updated_at="2026-12-13T00:00:00+00:00",
            ))
        snapshot = catalog_snapshot(self.store)
        replica = RunStore(Path(self.temporary.name) / "replica" / "runs.sqlite3")
        self.addCleanup(replica.engine.dispose)
        digest = _sync_catalog_snapshot(replica, snapshot)
        self.assertEqual(digest, catalog_snapshot(replica)["digest"])
        corrupt = dict(snapshot)
        corrupt["digest"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "摘要校验"):
            _sync_catalog_snapshot(replica, corrupt)


if __name__ == "__main__":
    unittest.main()
