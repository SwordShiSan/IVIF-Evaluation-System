import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from evaluation.api import create_app
from evaluation.asset_catalog import dataset_is_published, published_dataset_ids
from evaluation.asset_catalog import run_catalog_job
from evaluation.datasets import DatasetSpec, write_catalog
from evaluation.dataset_import import (_canonical_asset_path, publish_dataset_release,
                                       validate_dataset_import)
from evaluation.run_inputs import RunInputError, Settings, load_manifest
from evaluation.run_store import RunStore


class AssetCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.settings = Settings(
            data_root=root / "data", catalog_root=root / "catalog", model_root=root / "models",
            state_root=root / "state", iqa_cache=root / "cache", asset_root=root / "assets",
            asset_staging_root=root / "assets" / "staging",
        )
        for path in (self.settings.data_root, self.settings.catalog_root, self.settings.model_root,
                     self.settings.state_root, self.settings.iqa_cache, self.settings.asset_staging_root):
            path.mkdir(parents=True, exist_ok=True)
        for modality in ("inf", "vis"):
            path = self.settings.data_root / "FMB" / "test" / modality
            path.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (12, 12), (70, 80, 90)).save(path / "old.png")
        write_catalog(self.settings.data_root, self.settings.catalog_root,
                      (DatasetSpec("fmb", "FMB", ("test",)),))
        self.store = RunStore(self.settings.state_root / "runs.sqlite3")
        self.model_dir = self.settings.model_root / "fixture"
        self.model_dir.mkdir()
        (self.model_dir / "entry.py").write_text("# fixture", encoding="utf-8")
        self.client = create_app(self.settings).test_client()
        patches = [
            patch("evaluation.api.resolve_runtime_image", return_value="sha256:testing"),
            patch("evaluation.api.describe_model", return_value={"inputs": ["infrared", "visible"],
                                                                    "artifacts": ["fused_image"]}),
            patch("evaluation.api.probe_metrics", return_value={}),
            patch("evaluation.api.probe_device", return_value=None),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        response = self.client.post("/api/model-packages", json={
            "name": "fixture", "package": "fixture", "entry": "entry.py",
        })
        self.assertEqual(response.status_code, 201, response.json)
        self.model_id = response.json["model_id"]

    def dataset_config(self, *, detection=False, labels=None, exclusions=None):
        has_labels = detection if labels is None else labels
        source = self.settings.asset_staging_root / "roadscene-source"
        for modality in ("test/inf", "test/vis"):
            path = source / modality
            path.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (16, 12), (30, 40, 50)).save(path / "0001.png")
            if modality.endswith("vis"):
                Image.new("RGB", (16, 12), (20, 30, 40)).save(path / "0002.png")
            if modality.endswith("inf"):
                Image.new("RGB", (16, 12), (10, 20, 30)).save(path / "0002.png")
        if has_labels:
            labels = source / "test/labels"
            labels.mkdir(parents=True)
            (labels / "0001.txt").write_text("0 0.5 0.5 0.25 0.5\n", encoding="utf-8")
            (labels / "0002.txt").write_text("0 0.5 0.5 0.25 0.5\n", encoding="utf-8")
        return {
            "dataset_id": "roadscene", "name": "RoadScene", "source_dir": "roadscene-source",
            "source_url": "https://example.test/roadscene", "use_terms": "Research evaluation per publisher page",
            "lineage": [],
            "protocol": {"allowed_metrics": ["fusion", "iqa", *( ["detection"] if detection else [])],
                         "label_format": "yolo" if has_labels else None,
                         "classes": ["person"] if has_labels else [], "ignore_ids": []},
            "default_scope": "test",
            "scopes": [{"scope": "test", "condition": None, "infrared_dir": "test/inf",
                        "visible_dir": "test/vis", "label_dir": "test/labels" if has_labels else None}],
            "exclusions": exclusions or [],
        }

    def test_new_dataset_is_hidden_until_validated_and_published(self):
        source = self.settings.asset_staging_root / "roadscene-source"
        for modality in ("inf", "vis"):
            train_path = source / "train" / modality
            train_path.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (16, 12), (1, 2, 3)).save(train_path / "training-only.png")
        with patch.dict(os.environ, {"IVIF_DEPLOYED_SAMPLES": ""}):
            response = self.client.post("/api/admin/dataset-imports", json=self.dataset_config())
            self.assertEqual(response.status_code, 202, response.json)
            identifier = response.json["id"]
            self.assertTrue(run_catalog_job(self.settings, self.store))
            validated = self.client.get(f"/api/admin/dataset-imports/{identifier}").json
            self.assertEqual(validated["status"], "SUCCEEDED")
            self.assertTrue(validated["result"]["publishable"])
            self.assertFalse(dataset_is_published(self.settings, self.store, "roadscene"))
            self.assertNotIn("roadscene", {row["dataset_id"] for row in
                                            self.client.get("/api/datasets").json["datasets"]})

            queued = self.client.post(f"/api/admin/dataset-imports/{identifier}/publish", json={})
            self.assertEqual(queued.status_code, 202, queued.json)
            self.assertTrue(run_catalog_job(self.settings, self.store))
            published = self.client.get(f"/api/admin/dataset-imports/{queued.json['id']}").json
            self.assertEqual(published["status"], "SUCCEEDED", published)
            self.assertTrue(dataset_is_published(self.settings, self.store, "roadscene"))
            self.assertIn("roadscene", published_dataset_ids(self.settings, self.store))
            detail = self.client.get("/api/admin/datasets/roadscene")
            self.assertEqual(detail.status_code, 200, detail.json)
            self.assertEqual(detail.json["releases"][0]["release_id"], "roadscene:" +
                             detail.json["releases"][0]["version"])
            manifest = load_manifest(self.settings, "roadscene")
            self.assertEqual(len(manifest["scopes"]["test"]["samples"]), 2)
            self.assertEqual(manifest["storage_layout"], "paired-modalities-v1")
            published_root = self.settings.data_root / manifest["relative_root"]
            sample = manifest["scopes"]["test"]["samples"][0]
            self.assertEqual(sample["infrared"]["path"], "test/infrared/0001.png")
            self.assertEqual(sample["visible"]["path"], "test/visible/0001.png")
            self.assertTrue((published_root / sample["infrared"]["path"]).is_file())
            self.assertTrue((published_root / sample["visible"]["path"]).is_file())
            self.assertFalse((published_root / "test/inf").exists())
            self.assertFalse((published_root / "train").exists())

    def test_published_dataset_uses_same_layout_for_detection_labels(self):
        config = self.dataset_config(labels=True)
        with patch.dict(os.environ, {"IVIF_DEPLOYED_SAMPLES": ""}):
            validated = self.client.post("/api/admin/dataset-imports", json=config)
            self.assertEqual(validated.status_code, 202, validated.json)
            self.assertTrue(run_catalog_job(self.settings, self.store))
            publish = self.client.post(
                f"/api/admin/dataset-imports/{validated.json['id']}/publish", json={},
            )
            self.assertEqual(publish.status_code, 202, publish.json)
            self.assertTrue(run_catalog_job(self.settings, self.store))
            result = self.client.get(f"/api/admin/dataset-imports/{publish.json['id']}").json
            self.assertEqual(result["status"], "SUCCEEDED", result)
            manifest = load_manifest(self.settings, "roadscene")
            root = self.settings.data_root / manifest["relative_root"]
            for sample in manifest["scopes"]["test"]["samples"]:
                self.assertEqual(sample["label"]["path"], f"test/labels/{sample['sample_id']}.txt")
                self.assertTrue((root / sample["label"]["path"]).is_file())
            self.assertTrue((root / "test/labels/0001.txt").is_file())

    def test_cleaning_report_uses_short_path_and_reads_legacy_report_path(self):
        config = self.dataset_config()
        with patch.dict(os.environ, {"IVIF_DEPLOYED_SAMPLES": ""}):
            validation = self.client.post("/api/admin/dataset-imports", json=config)
            self.assertEqual(validation.status_code, 202)
            self.assertTrue(run_catalog_job(self.settings, self.store))
            publish = self.client.post(f"/api/admin/dataset-imports/{validation.json['id']}/publish", json={})
            self.assertEqual(publish.status_code, 202)
            self.assertTrue(run_catalog_job(self.settings, self.store))
            status = self.client.get(f"/api/admin/dataset-imports/{publish.json['id']}").json
            self.assertEqual(status["status"], "SUCCEEDED", status)
            version = status["result"]["version"]

            flat = self.settings.asset_root / "reports" / f"{version}-cleaning.json"
            self.assertTrue(flat.is_file())
            response = self.client.get(f"/api/admin/datasets/roadscene/versions/{version}/report")
            self.assertEqual(response.status_code, 200)
            response.close()

            legacy = (self.settings.asset_root / "reports" / "datasets" / "roadscene" / version /
                      "cleaning-report.json")
            legacy.parent.mkdir(parents=True)
            shutil.copyfile(flat, legacy)
            flat.unlink()
            response = self.client.get(f"/api/admin/datasets/roadscene/versions/{version}/report")
            self.assertEqual(response.status_code, 200)
            response.close()
            idempotent = publish_dataset_release(self.settings, self.store, config, "retry-job")
            self.assertTrue(idempotent["idempotent"])
            self.assertEqual(idempotent["cleaning_report"],
                             f"reports/datasets/roadscene/{version}/cleaning-report.json")

    def test_detection_label_protocol_and_explicit_exclusion(self):
        config = self.dataset_config(detection=True, exclusions=[
            {"scope": "test", "sample_id": "0002", "reason": "publisher marks this pair invalid"},
        ])
        (self.settings.asset_staging_root / "roadscene-source" / "test" / "vis" / "0002.png").unlink()
        response = self.client.post("/api/admin/dataset-imports", json=config)
        self.assertEqual(response.status_code, 202, response.json)
        self.assertTrue(run_catalog_job(self.settings, self.store))
        result = self.client.get(f"/api/admin/dataset-imports/{response.json['id']}").json["result"]
        self.assertTrue(result["publishable"])
        self.assertEqual(result["excluded_count"], 1)
        data = validate_dataset_import(self.settings, config)
        sample = data["manifest"]["scopes"]["test"]["samples"][0]
        self.assertIn("detection", sample["eligible_metrics"])
        self.assertEqual(sample["label"]["boxes"][0]["class_id"], 0)

    def test_labels_can_be_retained_without_enabling_task_metrics(self):
        data = validate_dataset_import(self.settings, self.dataset_config(labels=True))
        self.assertTrue(data["report"]["publishable"])
        self.assertEqual(data["manifest"]["protocol"]["allowed_metrics"], ["fusion", "iqa"])
        self.assertEqual(data["manifest"]["protocol"]["label_format"], "yolo")
        sample = data["manifest"]["scopes"]["test"]["samples"][0]
        self.assertEqual(sample["eligible_metrics"], ["fusion", "iqa"])
        self.assertEqual(sample["label"]["boxes"][0]["class_id"], 0)

    def test_task_metrics_still_require_the_matching_label_format(self):
        config = self.dataset_config()
        config["protocol"]["allowed_metrics"].append("detection")
        with self.assertRaisesRegex(RunInputError, "detection 指标需要对应的 yolo 标签格式"):
            validate_dataset_import(self.settings, config)

    def test_training_split_cannot_be_registered_as_an_evaluation_scope(self):
        config = self.dataset_config()
        config["default_scope"] = "training"
        config["scopes"][0]["scope"] = "training"
        with self.assertRaisesRegex(RunInputError, "官方评测范围"):
            validate_dataset_import(self.settings, config)

    def test_canonical_paths_encode_long_and_reserved_sample_names(self):
        reserved = _canonical_asset_path("test", None, "infrared", "CON.foo", ".PNG")
        long_name = _canonical_asset_path(
            "test", "clean-room-condition-name-that-is-longer-than-thirty-two-characters",
            "visible", "样本" * 80, ".jpg",
        )
        self.assertNotIn("/CON.foo.PNG", reserved)
        self.assertTrue(reserved.endswith(".png"))
        self.assertTrue(long_name.startswith("test/clean-room-condi-"))
        self.assertTrue(long_name.endswith(".jpg"))
        self.assertLessEqual(len(long_name), 100)
        self.assertFalse(any(part in {".", ".."} for part in long_name.split("/")))

    def test_valid_sample_can_be_explicitly_excluded(self):
        config = self.dataset_config(exclusions=[
            {"scope": "test", "sample_id": "0001", "reason": "publisher-defined protocol"},
        ])
        validated = validate_dataset_import(self.settings, config)
        self.assertTrue(validated["report"]["publishable"])
        self.assertEqual(validated["report"]["excluded_count"], 1)
        self.assertEqual(validated["report"]["sample_counts"]["test"], 1)

    def test_retired_dataset_release_can_be_loaded_by_primary_key(self):
        response = self.client.post("/api/admin/dataset-imports", json=self.dataset_config())
        self.assertEqual(response.status_code, 202, response.json)
        self.assertTrue(run_catalog_job(self.settings, self.store))
        validation_id = response.json["id"]
        publish = self.client.post(f"/api/admin/dataset-imports/{validation_id}/publish", json={})
        self.assertEqual(publish.status_code, 202, publish.json)
        self.assertTrue(run_catalog_job(self.settings, self.store))
        result = self.client.get(f"/api/admin/dataset-imports/{publish.json['id']}").json["result"]
        retired = self.client.post(
            f"/api/admin/datasets/roadscene/versions/{result['dataset_version']}/retire", json={})
        self.assertEqual(retired.status_code, 200, retired.json)
        republished = self.client.post(
            f"/api/admin/datasets/roadscene/versions/{result['dataset_version']}/publish", json={})
        self.assertEqual(republished.status_code, 200, republished.json)
        self.assertTrue(dataset_is_published(self.settings, self.store, "roadscene"))

    def test_retired_algorithm_is_hidden_from_new_selection(self):
        detail = self.client.get(f"/api/admin/algorithms/{self.model_id}")
        self.assertEqual(detail.status_code, 200, detail.json)
        self.assertEqual(detail.json["algorithm"]["model_id"], self.model_id)
        response = self.client.get("/api/model-packages")
        self.assertEqual([row["model_id"] for row in response.json["models"]], [self.model_id])
        retired = self.client.post(f"/api/admin/algorithms/{self.model_id}/retire", json={})
        self.assertEqual(retired.status_code, 200, retired.json)
        self.assertEqual(self.client.get("/api/model-packages").json["models"], [])
        preview = self.client.post("/api/runs/preview", json={
            "model_id": self.model_id, "dataset_id": "fmb", "metrics": ["en"],
        })
        self.assertEqual(preview.status_code, 422)
        self.assertIn("下架", preview.json["error"])
        republished = self.client.post(f"/api/admin/algorithms/{self.model_id}/publish", json={})
        self.assertEqual(republished.status_code, 200, republished.json)
        self.assertEqual(len(self.client.get("/api/model-packages").json["models"]), 1)


if __name__ == "__main__":
    unittest.main()
