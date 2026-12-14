import unittest

from evaluation.api import _normalize_fusion_capabilities


class FusionCapabilityNormalizationTests(unittest.TestCase):
    def test_fusion_only_contexts_do_not_restrict_evaluation_dataset(self):
        description = {"contexts": [
            {"id": "m3fd-fusion", "dataset_id": "m3fd",
             "classes": ["People", "Car"], "inputs": ["visible", "infrared"],
             "artifacts": ["fused_image"]},
        ]}

        self.assertEqual(_normalize_fusion_capabilities("fusion", description), {
            "inputs": ["visible", "infrared"], "artifacts": ["fused_image"],
        })

    def test_multitask_contexts_keep_their_dataset_and_class_protocol(self):
        description = {"contexts": [
            {"id": "m3fd-native", "dataset_id": "m3fd",
             "classes": ["People", "Car"], "inputs": ["visible", "infrared"],
             "artifacts": ["fused_image", "detections"]},
        ]}

        self.assertEqual(_normalize_fusion_capabilities("fusion", description), description)

    def test_preprocessor_and_downstream_capabilities_are_not_rewritten(self):
        description = {"contexts": [
            {"id": "m3fd-native", "dataset_id": "m3fd",
             "classes": ["People", "Car"], "inputs": ["visible", "infrared"],
             "artifacts": ["fused_image"]},
        ]}

        self.assertEqual(_normalize_fusion_capabilities("detection", description), description)
        self.assertEqual(_normalize_fusion_capabilities("preprocessor", description), description)


if __name__ == "__main__":
    unittest.main()
