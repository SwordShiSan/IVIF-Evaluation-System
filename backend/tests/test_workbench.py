import csv
from dataclasses import replace
import hashlib
from io import BytesIO
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
import numpy as np

from evaluation.api import create_app
from evaluation.comparison import compare
from evaluation.run_inputs import Settings, file_digest
from evaluation.run_store import RunStore, runs
from evaluation.review import violin_density
from evaluation.workbench import _render_report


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

    def publish_task(self, family, run_id):
        snapshot = json.loads(json.dumps(self.snapshot))
        sample = snapshot["samples"][0]
        task_root = self.settings.data_root / "task-labels"
        task_root.mkdir(exist_ok=True)
        protocol = {"source": "native", "classes": ["background", "object"] if family == "segmentation" else ["car"],
                    "ignore_ids": [], "exclude_from_mean": [], "weight_sha256": None}
        if family == "detection":
            label = task_root / "boxes.txt"
            label.write_text("0 0.3125 0.4166667 0.375 0.5\n", encoding="utf-8")
            sample["label"] = {"path": "task-labels/boxes.txt", "sha256": file_digest(label),
                               "boxes": [{"class_id": 0, "xyxy": [1, 1, 4, 4]}]}
            snapshot["task_protocol"] = protocol
            snapshot["metrics"] = [{"id": "map50", "family": family, "higher_better": True}]
        else:
            label = task_root / "ground.png"
            Image.fromarray(np.array([[0, 1, 1, 0, 0, 0, 0, 0]] * 6, dtype="uint8")).save(label)
            sample["label"] = {"path": "task-labels/ground.png", "sha256": file_digest(label)}
            snapshot["task_protocol"] = protocol
            snapshot["metrics"] = [{"id": "miou", "family": family, "higher_better": True}]
        sample.setdefault("eligible_metrics", []).append(family)
        path = self.publish(self.settings.state_root, run_id, snapshot, 1.25)
        fused = path / "image.png"
        artifacts = {"fused_image": {"path": fused.name, "sha256": file_digest(fused)}}
        if family == "detection":
            prediction = path / "detections.json"
            prediction.write_text(json.dumps([{"class_id": 0, "xyxy": [1, 1, 4, 4], "score": 0.9}]),
                                  encoding="utf-8")
            artifacts["detections"] = {"path": prediction.name, "sha256": file_digest(prediction)}
            task = {"protocol": protocol, "iou_thresholds": [0.5 + .05 * i for i in range(10)],
                    "samples": {KEY: {"status": "ok", "prediction": prediction.name,
                                      "details": {"iou_threshold": 0.5, "matches": [],
                                                  "unmatched_prediction_indices": [],
                                                  "unmatched_target_indices": []}}}}
            matches_file = path / "detection-matches.csv"
            self.write(matches_file, {"sample_key": KEY, "status": "tp", "target_index": 0,
                                      "prediction_index": 0, "class_id": 0, "iou": 1.0})
            files = ["samples.csv", "summary.csv", "detection-matches.csv"]
            task_results = {"detection": task}
        else:
            prediction = path / "mask.png"
            Image.fromarray(np.array([[0, 1, 1, 0, 0, 0, 0, 0]] * 6, dtype="uint8")).save(prediction)
            artifacts["segmentation_mask"] = {"path": prediction.name, "sha256": file_digest(prediction)}
            task = {"protocol": protocol, "samples": {KEY: {"status": "ok", "prediction": prediction.name,
                                                              "valid_pixels": 48, "correct_pixels": 48,
                                                              "confusion_matrix": [[40, 0], [0, 8]]}}}
            files = ["samples.csv", "summary.csv"]
            task_results = {"segmentation": task}
        (path / "config.json").write_text(json.dumps(snapshot), encoding="utf-8")
        (path / "artifacts.json").write_text(json.dumps({KEY: {"artifacts": artifacts}}), encoding="utf-8")
        (path / "task-results.json").write_text(json.dumps(task_results), encoding="utf-8")
        store = RunStore(self.settings.state_root / "runs.sqlite3")
        with store.engine.begin() as connection:
            connection.execute(runs.update().where(runs.c.id == run_id).values(
                snapshot=snapshot, result={"csv": files},
            ))
        return path

    def test_detection_pr_curve_json_and_original_size_overlay_downloads(self):
        self.publish_task("detection", "c" * 32)
        base = f"/api/runs/{'c' * 32}"
        curve = self.client.get(base + "/pr-curve?class_id=0").json
        self.assertEqual(curve["class_name"], "car")
        self.assertEqual(curve["points"][0]["recall"], 1.0)
        predictions = self.client.get(base + "/assets/detections",
                                      query_string={"sample_key": KEY, "download": "1"})
        self.assertEqual(predictions.status_code, 200)
        self.assertIn("attachment", predictions.headers["Content-Disposition"])
        overlay = self.client.get(base + "/assets/overlay", query_string={"sample_key": KEY})
        self.assertEqual(overlay.status_code, 200, overlay.json)
        self.assertEqual(Image.open(BytesIO(overlay.data)).size, (8, 6))
        self.assertIn("attachment", overlay.headers["Content-Disposition"])

    def test_segmentation_raw_class_id_mask_and_overlay_are_downloadable(self):
        self.publish_task("segmentation", "d" * 32)
        base = f"/api/runs/{'d' * 32}"
        raw = self.client.get(base + "/assets/segmentation_mask", query_string={
            "sample_key": KEY, "format": "id", "download": "1",
        })
        decoded = Image.open(BytesIO(raw.data))
        self.assertEqual(decoded.mode, "L")
        self.assertEqual(decoded.size, (8, 6))
        self.assertEqual(decoded.getpixel((1, 0)), 1)
        self.assertIn("attachment", raw.headers["Content-Disposition"])
        overlay = self.client.get(base + "/assets/overlay", query_string={"sample_key": KEY})
        self.assertEqual(overlay.status_code, 200, overlay.json)
        self.assertEqual(Image.open(BytesIO(overlay.data)).size, (8, 6))

    def test_task_result_package_contains_overlay_and_colorized_segmentation_masks(self):
        detector_id = "f" * 32
        self.publish_task("detection", detector_id)
        detector_package = self.client.post(f"/api/runs/{detector_id}/package", json={"sample_keys": [KEY]})
        self.assertEqual(detector_package.status_code, 200, detector_package.json)
        with ZipFile(BytesIO(detector_package.data)) as archive:
            index = json.loads(archive.read("evidence-index.json"))
            assets = {item["kind"]: item for item in index[0]["assets"]}
            self.assertIn("task-overlay", assets)
            overlay = Image.open(BytesIO(archive.read(assets["task-overlay"]["path"])))
            self.assertEqual(overlay.size, (8, 6))

        segmentation_id = "1" * 32
        self.publish_task("segmentation", segmentation_id)
        segmentation_package = self.client.post(
            f"/api/runs/{segmentation_id}/package", json={"sample_keys": [KEY]},
        )
        self.assertEqual(segmentation_package.status_code, 200, segmentation_package.json)
        with ZipFile(BytesIO(segmentation_package.data)) as archive:
            index = json.loads(archive.read("evidence-index.json"))
            assets = {item["kind"]: item for item in index[0]["assets"]}
            self.assertTrue({"task-overlay", "ground-truth-color", "prediction-color"}.issubset(assets))
            for name in ("task-overlay", "ground-truth-color", "prediction-color"):
                output = Image.open(BytesIO(archive.read(assets[name]["path"])))
                self.assertEqual(output.size, (8, 6))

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

    def test_legacy_read_only_history_without_progress_column_remains_readable(self):
        from contextlib import closing
        with closing(sqlite3.connect(self.archive_database)) as connection:
            with connection:
                columns = [row[1] for row in connection.execute("PRAGMA table_info(runs)")
                           if row[1] != "progress"]
                projection = ", ".join(f'"{name}"' for name in columns)
                connection.execute(f"CREATE TABLE runs_legacy AS SELECT {projection} FROM runs")
                connection.execute("DROP TABLE runs")
                connection.execute("ALTER TABLE runs_legacy RENAME TO runs")
        before = file_digest(self.archive_database)
        result = self.client.get("/api/runs?source=previous&purpose=historical").json
        self.assertEqual([row["id"] for row in result["runs"]], [RUN_B])
        self.assertEqual(result["runs"][0]["purpose"], "historical")
        self.assertIsNone(result["runs"][0]["progress"])
        self.assertEqual(file_digest(self.archive_database), before)

    def test_distribution_endpoint_keeps_statuses_out_of_finite_bins(self):
        result = self.client.get(f"/api/runs/{RUN_A}/distribution?metric=en").json
        self.assertEqual(result["planned_count"], 1)
        self.assertEqual(result["finite_count"], 1)
        self.assertEqual(result["median"], 1.25)
        self.assertEqual(sum(item["count"] for item in result["bins"]), 1)
        self.assertEqual(result["best_samples"][0]["sample_key"], KEY)
        self.assertEqual(result["density"], [])

    def test_violin_density_is_bounded_and_handles_flat_or_single_value_inputs(self):
        density = violin_density([0.0, 0.4, 0.7, 0.8, 1.0])
        self.assertEqual(len(density), 81)
        self.assertEqual(max(item["relative_density"] for item in density), 1.0)
        self.assertTrue(all(0 <= item["relative_density"] <= 1 for item in density))
        self.assertEqual(violin_density([1.0, 1.0, 1.0]), [])
        self.assertEqual(violin_density([1.0]), [])

    def test_task_samples_are_paginated_and_bound_to_the_frozen_task_results(self):
        self.publish_task("detection", "e" * 32)
        base = f"/api/runs/{'e' * 32}/task-samples"
        page = self.client.get(base, query_string={"family": "detection", "limit": 1})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json["family"], "detection")
        self.assertEqual(page.json["total"], 1)
        self.assertEqual(page.json["samples"][0]["sample_key"], KEY)
        invalid = self.client.get(base, query_string={"family": "segmentation"})
        self.assertEqual(invalid.status_code, 404)

    def test_evidence_endpoint_selects_the_requested_family_for_a_multi_output_run(self):
        run_id = "2" * 32
        path = self.publish_task("detection", run_id)
        prediction = path / "segmentation.png"
        Image.fromarray(np.ones((6, 8), dtype="uint8")).save(prediction)
        index_path = path / "artifacts.json"
        index = json.loads(index_path.read_bytes())
        index[KEY]["artifacts"]["segmentation_mask"] = {
            "path": prediction.name, "sha256": file_digest(prediction),
        }
        index_path.write_text(json.dumps(index), encoding="utf-8")
        task_path = path / "task-results.json"
        results = json.loads(task_path.read_bytes())
        results["segmentation"] = {"protocol": {"classes": ["object"]}, "samples": {
            KEY: {"status": "ok", "prediction": prediction.name},
        }}
        task_path.write_text(json.dumps(results), encoding="utf-8")

        base = f"/api/runs/{run_id}/evidence"
        detection = self.client.get(base, query_string={"sample_key": KEY}).json
        segmentation = self.client.get(base, query_string={"sample_key": KEY, "family": "segmentation"}).json
        self.assertEqual(detection["task"], "detection")
        self.assertEqual(segmentation["task"], "segmentation")
        self.assertEqual(segmentation["assets"]["segmentation_mask"]["status"], "ok")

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

    def test_offline_detection_report_renders_string_match_indices(self):
        run = {
            "model_name": "detector", "dataset_id": "m3fd", "source": "main", "id": RUN_A,
            "status": "SUCCEEDED", "scope": "val", "condition": None, "planned_count": 1,
            "device": "cpu", "seed": 12345, "manifest_sha256": "manifest", "model_sha256": "weight",
            "task_protocol": {"source": "native", "weight_source": "native", "weight_sha256": "weight",
                              "ignore_ids": [], "exclude_from_mean": [], "classes": ["Car", "Bus"]},
            "rows": [], "tasks": {"detection": {"class_rows": []}},
        }
        detail = {
            "sample_id": "00048", "condition": None, "task": "detection",
            "targets": [{"class_id": 0}, {"class_id": 0}],
            "predictions": [{"class_id": 0, "score": 0.9}, {"class_id": 1, "score": 0.8}],
            "matches": [
                {"status": "tp", "class_id": "0", "target_index": "0", "prediction_index": "0", "iou": "1"},
                {"status": "fp", "class_id": "1", "target_index": "", "prediction_index": "1", "iou": ""},
                {"status": "fn", "class_id": "0", "target_index": "1", "prediction_index": "", "iou": ""},
                {"status": "fp", "class_id": "99", "target_index": "-1", "prediction_index": "99", "iou": ""},
            ],
            "task_metrics": {"iou_threshold": 0.5}, "scores": [],
        }
        active = SimpleNamespace(summary=lambda: run)
        with self.client.application.app_context(), patch("evaluation.workbench._report_figures", return_value=[(detail, [])]):
            html = _render_report(active, [KEY]).decode("utf-8")
        self.assertIn("检测匹配明细", html)
        self.assertIn("TP", html)
        self.assertIn("FP", html)
        self.assertIn("FN", html)
        self.assertIn("Car", html)
        self.assertIn("Bus", html)
        self.assertIn("0.9", html)
        self.assertIn("IoU ≥ 0.5", html)

    def test_offline_report_includes_training_relation_and_fused_image_baseline_domain(self):
        run = {
            "model_name": "AdaFusion", "dataset_id": "m3fd", "source": "main", "id": RUN_A,
            "status": "SUCCEEDED", "scope": "val", "condition": None, "planned_count": 1,
            "device": "cpu", "seed": 12345, "manifest_sha256": "manifest", "model_sha256": "weight",
            "task_protocol": None, "rows": [], "tasks": {},
            "training": {"fusion": {"status": "declared", "category": "different_dataset_generalization",
                "category_label": "跨数据集泛化评测", "role": "fusion", "input_domain": "source_pair",
                "datasets": [{"dataset_id": "ddl-12", "task": "image_fusion"}]},
                "downstream": {"status": "declared", "category": "same_dataset_split_unknown",
                "category_label": "同一数据集，划分待确认", "role": "downstream_baseline",
                "input_domain": "fused_image", "datasets": [{"dataset_id": "m3fd",
                "task": "object_detection_on_fused_images"}]}},
        }
        active = SimpleNamespace(summary=lambda: run)
        with self.client.application.app_context(), patch("evaluation.workbench._report_figures", return_value=[]):
            html = _render_report(active, []).decode("utf-8")
        self.assertIn("跨数据集泛化评测", html)
        self.assertIn("下游基准权重，融合图像输入", html)
        self.assertIn("融合图像目标检测", html)

    def test_result_package_contains_full_tables_verified_evidence_and_offline_report(self):
        response = self.client.post(f"/api/runs/{RUN_B}/package?source=previous", json={"sample_keys": [KEY]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/zip")
        with ZipFile(BytesIO(response.data)) as archive:
            names = set(archive.namelist())
            self.assertTrue({"README.md", "run.json", "config.json", "artifacts.json", "report.html",
                             "csv/samples.csv", "csv/summary.csv", "evidence-index.json", "manifest.json"}.issubset(names))
            index = json.loads(archive.read("evidence-index.json"))
            self.assertEqual(index[0]["sample_key"], KEY)
            self.assertEqual({item["kind"] for item in index[0]["assets"]},
                             {"infrared", "visible", "fused_image"})
            report = archive.read("report.html").decode("utf-8")
            self.assertIn("本样本融合与质量指标", report)
            self.assertIn("2.5", report)
            manifest = json.loads(archive.read("manifest.json"))
            for entry in manifest["files"]:
                data = archive.read(entry["path"])
                self.assertEqual(entry["bytes"], len(data))
                self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())

    def test_result_package_allows_no_images_and_rejects_invalid_or_oversized_requests(self):
        response = self.client.post(f"/api/runs/{RUN_B}/package?source=previous", json={})
        self.assertEqual(response.status_code, 200)
        with ZipFile(BytesIO(response.data)) as archive:
            self.assertEqual(json.loads(archive.read("evidence-index.json")), [])
            self.assertIn("csv/samples.csv", archive.namelist())
        duplicate = self.client.post(f"/api/runs/{RUN_B}/package?source=previous", json={"sample_keys": [KEY, KEY]})
        self.assertEqual(duplicate.status_code, 422)
        too_many = self.client.post(f"/api/runs/{RUN_B}/package?source=previous", json={"sample_keys": ["a"] * 7})
        self.assertEqual(too_many.status_code, 422)
        with patch("evaluation.workbench.MAX_RESULT_PACKAGE_BYTES", 1):
            oversized = self.client.post(f"/api/runs/{RUN_B}/package?source=previous", json={})
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(oversized.json["code"], "package_large")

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
