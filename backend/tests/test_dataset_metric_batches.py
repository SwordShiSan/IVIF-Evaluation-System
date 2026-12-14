import unittest

from scripts.run_dataset_metric_batches import (
    aggregate_summary, batch_ranges, validate_metric_coverage,
)


class DatasetMetricBatchTests(unittest.TestCase):
    def test_batch_ranges_include_remainder(self):
        self.assertEqual(batch_ranges(23, 10), [(0, 10), (10, 10), (20, 3)])

    def test_batch_ranges_reject_invalid_inputs(self):
        for total, size in ((0, 10), (2, 0), (True, 1), (4, True)):
            with self.subTest(total=total, size=size), self.assertRaises(ValueError):
                batch_ranges(total, size)

    def test_summary_is_weighted_by_finite_samples(self):
        rows = [
            {"condition": "night", "scope": "test", "metric": "en", "family": "fusion",
             "device": "cpu", "planned_count": "2", "success_count": "2", "failed_count": "0",
             "undefined_count": "0", "infinite_count": "0", "finite_count": "2", "mean": "4.0"},
            {"condition": "night", "scope": "test", "metric": "en", "family": "fusion",
             "device": "cpu", "planned_count": "3", "success_count": "2", "failed_count": "0",
             "undefined_count": "0", "infinite_count": "1", "finite_count": "2", "mean": "7.0"},
        ]
        [summary] = aggregate_summary(rows)
        self.assertEqual(summary["planned_count"], 5)
        self.assertEqual(summary["success_count"], 4)
        self.assertEqual(summary["infinite_count"], 1)
        self.assertAlmostEqual(summary["mean"], 5.5)

    def test_metric_coverage_matches_sample_metric_pairs_and_statuses(self):
        rows = [
            {"sample_id": "a", "metric": "en", "status": "ok"},
            {"sample_id": "a", "metric": "niqe", "status": "ok"},
            {"sample_id": "b", "metric": "en", "status": "positive_infinity"},
            {"sample_id": "b", "metric": "niqe", "status": "ok"},
        ]
        validate_metric_coverage(
            rows, sample_ids=["a", "b"], metrics=["en", "niqe"],
            status_counts={"ok": 3, "positive_infinity": 1},
        )

    def test_metric_coverage_rejects_missing_or_duplicate_pairs(self):
        rows = [
            {"sample_id": "a", "metric": "en", "status": "ok"},
            {"sample_id": "a", "metric": "en", "status": "ok"},
        ]
        with self.assertRaisesRegex(RuntimeError, "coverage mismatch"):
            validate_metric_coverage(
                rows, sample_ids=["a"], metrics=["en", "niqe"],
                status_counts={"ok": 2},
            )

    def test_metric_coverage_rejects_report_status_disagreement(self):
        rows = [{"sample_id": "a", "metric": "en", "status": "ok"}]
        with self.assertRaisesRegex(RuntimeError, "status counts differ"):
            validate_metric_coverage(
                rows, sample_ids=["a"], metrics=["en"],
                status_counts={"positive_infinity": 1},
            )


if __name__ == "__main__":
    unittest.main()
