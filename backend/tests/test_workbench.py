import csv
from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from PIL import Image

from evaluation.api import create_app
from evaluation.comparison import compare
from evaluation.run_inputs import Settings, file_digest
from evaluation.run_store import RunStore, runs


KEY = "fmb/version/val/00043"
RUN_A, RUN_B = "a" * 32, "b" * 32


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = Settings(*(root / name for name in ("data", "catalog", "models", "state", "cache")))
        self.archive = root / "archive"
        self.archive_database = self.archive / "runs.sqlite3"
        settings_file = root / "history.json"
        settings_file.write_text(json.dumps({"previous": "archive"}), encoding="utf-8")
        self.settings = replace(self.settings, history_sources=settings_file)
        self.settings.data_root.mkdir()
        image = self.settings.data_root / "source.png"
        Image.new("RGB", (8, 6), (123, 75, 17)).save(image)
        asset = {"path": "source.png", "sha256": file_digest(image), "width": 8, "height": 6}
        self.snapshot = {
            "model_id": "one-model", "model": {"name": "<evaluation>", "weight_sha256": None},
            "dataset_id": "fmb", "dataset_version": "version", "manifest_sha256": "manifest",
            "scope": "val", "condition": None, "protocol_version": 1, "device": "cpu", "seed": 0,
            "samples": [{"sample_key": KEY, "sample_id": "00043", "condition": None,
                         "infrared": asset, "visible": asset}],
            "metrics": [{"id": "en", "family": "fusion", "higher_better": True}],
            "metric_runtime": {"numpy": "2.2.6", "Pillow": "11.3.0"},
        }
        self.publish(self.settings.state_root, RUN_A, self.snapshot, 1.25)
        self.publish(self.archive, RUN_B, self.snapshot, 2.5)
        self.client = create_app(self.settings).test_client()

    def publish(self, root, identifier, snapshot, score, *, sample_status="ok"):
        store = RunStore(root / "runs.sqlite3")
        store.put(runs, identifier, status="SUCCEEDED", snapshot=snapshot, request_key=identifier,
                  preview_id=identifier, created_at="2026-12-02T12:00:00+00:00",
                  updated_at="2026-12-02T12:01:00+00:00", result={"csv": ["samples.csv", "summary.csv"]})
        path = root / "runs" / identifier
        path.mkdir(parents=True)
        image = path / "image.png"
        Image.new("RGB", (8, 6), (200, 10, 190)).save(image)
        key = snapshot["samples"][0]["sample_key"]
        (path / "config.json").write_text(json.dumps(snapshot), encoding="utf-8")
        (path / "artifacts.json").write_text(json.dumps({
            key: {"artifacts": {"fused_image": {"path": image.name, "sha256": file_digest(image)}}},
        }), encoding="utf-8")
        self.write(path / "summary.csv", {
            "metric": "en", "condition": "", "scope": "val", "family": "fusion", "device": "cpu",
            "mean": score, "planned_count": 1, "success_count": 1, "failed_count": 0,
            "undefined_count": 0, "infinite_count": int(sample_status == "positive_infinity"),
            "finite_count": int(sample_status == "ok"),
        })
        self.write(path / "samples.csv", {
            "metric": "en", "scope": "val", "family": "fusion", "sample_key": key, "sample_id": "00043",
            "status": sample_status, "condition": "", "score": score, "reason": "", "device": "cpu",
        })
        return path

    @staticmethod
    def write(path, row):
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=row)
            writer.writeheader()
            writer.writerow(row)

    def compare(self, ids):
        return self.client.post("/api/run-comparisons", json={
            "metric": "en", "runs": [{"source": source, "id": identifier} for source, identifier in ids],
        })

    def test_list_status_summary_and_downloads_from_read_only_history(self):
        before = file_digest(self.archive_database)
        rows = self.client.get("/api/runs?dataset_id=fmb&limit=1").json
        self.assertEqual(rows["sources"], ["main", "previous"])
        self.assertTrue(rows["has_more"])
        self.assertEqual(rows["runs"][0]["id"], RUN_B)
        self.assertEqual(self.client.get(f"/api/runs/{RUN_B}").status_code, 404)
        base = f"/api/runs/{RUN_B}"
        self.assertEqual(self.client.get(base + "?source=previous").json["model_name"], "<evaluation>")
        summary = self.client.get(base + "/summary?source=previous").json
        self.assertEqual(summary["rows"][0]["mean"], 2.5)
        samples = self.client.get(base + "/samples?source=previous&metric=en&status=ok").json
        self.assertEqual(samples["samples"][0]["sample_key"], KEY)
        for endpoint in ("csv/summary", "snapshot"):
            with self.client.get(f"{base}/{endpoint}?source=previous") as download:
                self.assertEqual(download.status_code, 200)
                self.assertIn("attachment", download.headers["Content-Disposition"])
        self.assertEqual(file_digest(self.archive_database), before)

    def test_comparison_groups_only_equal_samples_and_finite_scores(self):
        result = self.compare([("main", RUN_A), ("previous", RUN_B)]).json
        self.assertEqual([row["rank"] for row in result["runs"]], [2, 1])
        different = json.loads(json.dumps(self.snapshot))
        different["samples"][0]["sample_key"] = "another"
        new_id = "c" * 32
        self.publish(self.settings.state_root, new_id, different, 6)
        result = self.compare([("main", RUN_A), ("main", new_id)]).json
        self.assertIsNone(result["runs"][1]["rank"])
        self.assertIn("样本", result["runs"][1]["comparisons"][0]["reason"])
        infinite_id = "d" * 32
        self.publish(self.settings.state_root, infinite_id, self.snapshot, "inf", sample_status="positive_infinity")
        result = self.compare([("main", RUN_A), ("main", infinite_id)]).json
        self.assertIsNone(result["runs"][1]["row"]["mean"])
        self.assertIn("非有限", result["runs"][1]["reason"])

    def test_asset_allowlist_and_digest_and_original_score_preservation(self):
        base = f"/api/runs/{RUN_B}"
        query = {"source": "previous", "sample_key": KEY}
        with self.client.get(base + "/assets/fused_image", query_string=query) as response:
            self.assertEqual(response.mimetype, "image/png")
            self.assertEqual(Image.open(BytesIO(response.data)).size, (8, 6))
        self.assertEqual(self.client.get(base + "/assets/config.json", query_string=query).status_code, 404)
        self.assertEqual(self.client.get(base + "/assets/fused_image",
                                        query_string=query | {"sample_key": "../image.png"}).status_code, 404)
        source = self.settings.data_root / "source.png"
        source.write_bytes(b"changed image")
        changed = self.client.get(base + "/assets/visible", query_string=query)
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json["code"], "asset_changed")
        detail = self.client.get(base + "/evidence", query_string=query).json
        self.assertEqual(detail["assets"]["visible"]["status"], "asset_changed")
        self.assertEqual(detail["scores"][0]["score"], 2.5)
        self.assertEqual(self.client.get(base + "/summary?source=previous").status_code, 200)

    def test_offline_html_keeps_values_and_only_requested_images(self):
        with self.client.post(f"/api/runs/{RUN_B}/report?source=previous", json={"sample_keys": [KEY]}) as response:
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
        self.assertEqual(html.count("src=\"data:image/png;base64,"), 3)
        self.assertIn("<td>2.5</td>", html)
        self.assertIn("&lt;evaluation&gt;", html)
        self.assertNotIn("src=\"/api", html)
        self.assertEqual(self.client.post(f"/api/runs/{RUN_B}/report?source=previous",
                                          json={"sample_keys": [KEY] * 7}).status_code, 422)

    def test_published_asset_cannot_point_outside_run(self):
        path = self.archive / "runs" / RUN_B / "artifacts.json"
        path.write_text(json.dumps({KEY: {"artifacts": {
            "fused_image": {"path": "../outside.png", "sha256": hashlib.sha256(b"anything").hexdigest()},
        }}}), encoding="utf-8")
        response = self.client.get(f"/api/runs/{RUN_B}/assets/fused_image",
                                   query_string={"source": "previous", "sample_key": KEY})
        self.assertEqual(response.status_code, 404)

    def test_task_protocol_weight_device_and_coverage_are_significant(self):
        base_protocol = {"source": "cascade", "classes": ["Car"], "ignore_ids": [], "exclude_from_mean": [],
                         "weight_sha256": "weight", "config_sha256": "config", "image": "image", "device": "cpu"}
        row = {"metric": "map50", "condition": "", "mean": 0.9, "device": "cpu", "planned_count": 1,
               "finite_count": 1, "success_count": 1, "evaluated_count": 1, "target_count": 2}

        def record(identifier, protocol, metric_row):
            return SimpleNamespace(info={
                "id": identifier, "source": "main", "status": "SUCCEEDED", "model_name": identifier,
                "dataset_id": "m3fd", "task_protocol": protocol,
            }, snapshot=self.snapshot | {"dataset_id": "m3fd", "task_protocol": protocol,
                                         "context": {"id": "m3fd-detection"}}, summary=lambda: {
                "rows": [metric_row], "tasks": {"detection": {}},
            })

        reference = record("baseline", base_protocol, row)
        candidates = [
            record("user", base_protocol | {"weight_source": "user"}, row),
            record("different_weight", base_protocol | {"weight_sha256": "another"}, row),
            record("native", base_protocol | {"source": "native"}, row),
            record("partial", base_protocol, row | {"success_count": 0, "failed_count": 1}),
        ]
        result = compare([reference, *candidates], "map50", "")["runs"]
        self.assertEqual([item["rank"] for item in result], [1, 1, None, None, None])
        self.assertTrue(any(item["reason"] == "级联权重不同" for item in result[2]["comparisons"]))
        self.assertTrue(any("原生与级联" in item["reason"] for item in result[3]["comparisons"]))
        self.assertIn("覆盖不完整", result[4]["reason"])
