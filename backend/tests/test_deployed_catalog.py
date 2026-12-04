import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation.deployed_catalog import check_submission, deployed_catalog
from evaluation.run_inputs import RunInputError, select_samples


def sample(key, condition=None):
    return dict(sample_key=key, sample_id=key.rsplit("/", 1)[-1], condition=condition,
                paired=True, eligible_metrics=["fusion", "iqa", "detection"], label={"boxes": []})


class DeployedCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.file = Path(temporary.name) / "inventory.json"
        self.manifest = {
            "dataset_id": "llvip", "manifest_sha256": "base", "default_scope": "test",
            "protocol": {"allowed_metrics": ["fusion", "iqa", "detection"]},
            "scopes": {
                "val": {"samples": [sample("v/one"), sample("v/two")]},
                "test": {"samples": [sample("t/one")]},
            },
        }
        env = patch.dict(os.environ, {"IVIF_DEPLOYED_SAMPLES": str(self.file)})
        env.start()
        self.addCleanup(env.stop)

    def inventory(self, *keys, digest="base"):
        self.file.write_text(json.dumps({"llvip": {"manifest_sha256": digest, "sample_keys": list(keys)}}))

    def test_counts_scope_and_protocol_follow_deployed_samples(self):
        self.inventory("v/one")
        view = deployed_catalog(self.manifest)
        self.assertEqual(view["manifest_sha256"], "base")
        self.assertEqual(view["default_scope"], "val")
        self.assertEqual(list(view["scopes"]), ["val"])
        self.assertEqual(view["scopes"]["val"]["planned_count"], 1)
        self.assertEqual(view["scopes"]["val"]["deployed_count"], 1)
        self.assertFalse(view["scopes"]["val"]["deployment_complete"])
        self.assertEqual(view["protocol"]["allowed_metrics"], ["fusion", "iqa"])
        self.assertEqual(self.manifest["protocol"]["allowed_metrics"][-1], "detection")
        with self.assertRaises(RunInputError):
            select_samples(view, "val", None, ["two"])

    def test_llvip_policy_applies_without_a_deployment_inventory(self):
        with patch.dict(os.environ, {"IVIF_DEPLOYED_SAMPLES": ""}):
            view = deployed_catalog(self.manifest)
        self.assertEqual(view["protocol"]["allowed_metrics"], ["fusion", "iqa"])
        self.assertTrue(all("detection" not in item["eligible_metrics"]
                            for scope in view["scopes"].values() for item in scope["samples"]))

    def test_complete_range_metadata_is_bound_to_the_exact_sample_keys(self):
        self.inventory("v/one")
        record = {
            "manifest_sha256": "base", "sample_keys": ["v/one"],
            "scopes": {"val": {
                "sample_keys": ["v/one"], "expected_count": 2,
                "deployed_count": 1, "complete": True,
            }},
        }
        self.file.write_text(json.dumps({"llvip": record}))
        with self.assertRaisesRegex(RunInputError, "scope count"):
            deployed_catalog(self.manifest)

    def test_submission_rechecks_removed_keys(self):
        self.inventory("v/one")
        check_submission(self.manifest, {"scope": "val", "samples": [sample("v/one")]})
        with self.assertRaisesRegex(RunInputError, "no longer deployed"):
            check_submission(self.manifest, {"scope": "val", "samples": [sample("v/two")]})

    def test_inventory_must_bind_to_the_original_manifest(self):
        self.inventory("v/one", digest="other")
        with self.assertRaisesRegex(RunInputError, "matches the dataset manifest"):
            deployed_catalog(self.manifest)
        self.inventory("t/unknown")
        with self.assertRaisesRegex(RunInputError, "keys do not match"):
            deployed_catalog(self.manifest)

    def test_condition_counts_come_from_scope_samples_not_metric_summaries(self):
        samples = [
            sample("test/llsn/one", "llsn"), sample("test/llsn/two", "llsn"),
            sample("test/rhrn/one", "rhrn"),
        ]
        manifest = {
            "dataset_id": "ddl-12", "manifest_sha256": "ddl", "default_scope": "test",
            "protocol": {"allowed_metrics": ["iqa"]},
            "scopes": {"test": {
                "samples": samples,
                "conditions": {"llsn": {"planned_count": 2}, "rhrn": {"planned_count": 1}},
            }},
        }
        keys = [item["sample_key"] for item in samples]
        self.file.write_text(json.dumps({"ddl-12": {
            "manifest_sha256": "ddl", "sample_keys": keys,
            "scopes": {"test": {
                "sample_keys": keys, "expected_count": 3, "deployed_count": 3, "complete": True,
                "conditions": {
                    "llsn": {"sample_keys": keys[:2], "expected_count": 2,
                              "deployed_count": 2, "complete": True},
                    "rhrn": {"sample_keys": keys[2:], "expected_count": 1,
                              "deployed_count": 1, "complete": True},
                },
            }},
        }}))

        view = deployed_catalog(manifest)

        self.assertEqual(view["scopes"]["test"]["conditions"]["llsn"]["deployed_count"], 2)
        self.assertEqual(view["scopes"]["test"]["conditions"]["rhrn"]["deployed_count"], 1)
        self.assertTrue(view["scopes"]["test"]["conditions"]["llsn"]["deployment_complete"])
