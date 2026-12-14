import json
import subprocess
import unittest
from unittest.mock import patch

from evaluation.gpu_inventory import cuda_device_inventory


class GpuInventoryTests(unittest.TestCase):
    def test_cuda_inventory_keeps_per_device_uuid_and_failure_details(self):
        inventory = {
            "healthy": [
            {"device": "cuda:0", "name": "A", "gpu_uuid": "GPU-00000000-0000-0000-0000-000000000000"},
            ],
            "failed": [{"device": "cuda:1", "name": "B", "gpu_uuid": None, "error": "driver reset"}],
        }
        command_result = subprocess.CompletedProcess(["python"], 0, json.dumps(inventory), "")
        with patch("evaluation.gpu_inventory.subprocess.run", return_value=command_result) as mocked:
            actual = cuda_device_inventory(timeout=0.25)
        self.assertEqual(actual, inventory)
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(mocked.call_args.kwargs["timeout"], 0.25)

    def test_missing_uuid_is_reported_without_cuda_allocation(self):
        result = {"healthy": [], "failed": [
            {"device": "cuda:0", "name": "unknown", "gpu_uuid": None, "error": "stable GPU UUID"},
        ]}
        with patch("evaluation.gpu_inventory.subprocess.run", return_value=subprocess.CompletedProcess(
                ["python"], 0, json.dumps(result), "")) as mocked:
            inventory = cuda_device_inventory(timeout=0.25)
        self.assertEqual(inventory, result)
        self.assertEqual(mocked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
