import json
import tempfile
import unittest
import warnings
from pathlib import Path

import numpy as np
from PIL import Image

from evaluation.task_metrics import (
    detection_matches, detection_summary, read_reference_yolo_targets,
    segmentation_confusion, segmentation_summary,
)


def target(box, class_id=0):
    return {"class_id": class_id, "xyxy": box}


def prediction(box, score, class_id=0):
    return {**target(box, class_id), "score": score}


class DetectionTests(unittest.TestCase):
    def test_reference_yolo_conversion_preserves_float32_boundary_roundoff(self):
        with tempfile.TemporaryDirectory() as directory:
            label = Path(directory) / "label.txt"
            label.write_text("1 0.1999999 0.5 0.4 0.25\n", encoding="utf-8")
            targets = read_reference_yolo_targets(label, (1024, 768))
        expected_left = (np.float32(0.1999999) - np.float32(0.2)) * np.float32(1024)
        self.assertEqual(targets[0]["class_id"], 1)
        self.assertEqual(targets[0]["xyxy"][0], expected_left)
        self.assertLess(targets[0]["xyxy"][0], 0)
        self.assertEqual(targets[0]["xyxy"][1::2], [288.0, 480.0])
        matched = detection_matches([], targets, class_count=2, image_size=(1024, 768))
        self.assertEqual(matched.details["fn"], 1)
        invalid = {**targets[0], "score": 0.5}
        with self.assertRaisesRegex(ValueError, "coordinates"):
            detection_matches([invalid], targets, class_count=2, image_size=(1024, 768))

    def test_reference_yolo_blank_file_has_no_targets_or_warnings(self):
        with tempfile.TemporaryDirectory() as directory, warnings.catch_warnings():
            warnings.simplefilter("error")
            label = Path(directory) / "label.txt"
            label.write_text("\t\n", encoding="utf-8-sig")
            self.assertEqual(read_reference_yolo_targets(label, (1024, 768)), [])

    def test_reference_matching_resolves_prediction_and_target_duplicates(self):
        expected = target([0, 0, 10, 10])
        matches = detection_matches(
            [prediction([0, 0, 7, 10], 0.9), prediction([0, 0, 10, 10], 0.5),
             prediction([0, 0, 10, 10], 0.8, class_id=1)],
            [expected], class_count=2,
        )
        # With one target, the uniqueness passes keep the first prediction when
        # both predictions qualify and the second at thresholds above 0.70.
        self.assertEqual(matches.correct[0].tolist(), [True] * 5 + [False] * 5)
        self.assertEqual(matches.correct[1].tolist(), [False] * 5 + [True] * 5)
        self.assertEqual(matches.details["matches"][0]["prediction_index"], 0)
        self.assertEqual(matches.details["unmatched_prediction_indices"], [1, 2])
        self.assertEqual(matches.details["unmatched_target_indices"], [])
        summary = detection_summary([matches], ["Car", "Bus"])
        self.assertAlmostEqual(summary["map50"], 0.995)
        self.assertAlmostEqual(summary["map50_95"], 0.74625)
        self.assertIsNone(summary["class_rows"][1]["ap50"])
        self.assertEqual(summary["class_rows"][1]["fp"], 1)
        curve = [row for row in summary["pr_curves"] if row["class_id"] == 0 and row["iou_threshold"] == 0.5]
        self.assertEqual([row["rank"] for row in curve], [1, 2])
        self.assertEqual([row["recall"] for row in curve], [1.0, 1.0])
        self.assertEqual([row["precision"] for row in curve], [1.0, 0.5])
        self.assertAlmostEqual(curve[0]["score"], 0.9)

    def test_aggregate_ap_ranks_predictions_across_images(self):
        box = [0, 0, 10, 10]
        good = detection_matches([prediction(box, 0.8)], [target(box)], class_count=2)
        false_alarm = detection_matches([prediction(box, 0.9)], [], class_count=2)
        self.assertAlmostEqual(detection_summary([good], ["Car", "Bus"])["map50"], 0.995)
        combined = detection_summary([good, false_alarm], ["Car", "Bus"])
        self.assertAlmostEqual(combined["map50"], 0.4975)
        self.assertEqual(combined["class_rows"][0]["fp"], 1)
        json.dumps(combined, allow_nan=False)

    def test_empty_prediction_is_a_miss_and_no_ground_truth_is_undefined(self):
        missing = detection_matches([], [target([1, 1, 4, 4])], class_count=1)
        self.assertEqual(missing.details["unmatched_target_indices"], [0])
        summary = detection_summary([missing], ["Car"])
        self.assertEqual(summary["map50"], 0.0)
        self.assertEqual(summary["class_rows"][0]["fn"], 1)
        empty = detection_matches([], [], class_count=1)
        self.assertIsNone(detection_summary([empty], ["Car"])["map50"])
        self.assertIsNone(detection_summary([], ["Car"])["map50"])
        with self.assertRaisesRegex(ValueError, "array"):
            detection_matches(None, [], class_count=1)

    def test_rejects_invalid_detection_records(self):
        for candidate in (
            prediction([0, 0, 1, 1], float("nan")),
            prediction([0, 0, 1, 1], 0.5, class_id=2),
            prediction([5, 0, 1, 1], 0.5),
        ):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                detection_matches([candidate], [], class_count=2)
        with self.assertRaisesRegex(ValueError, "outside"):
            detection_matches([prediction([0, 0, 20, 10], 0.5)], [], class_count=2, image_size=(10, 10))

    def test_clipped_zero_area_prediction_is_a_false_positive(self):
        matched = detection_matches(
            [prediction([10, 0, 10, 1], 0.5)], [target([9, 0, 10, 1])], class_count=1,
            image_size=(10, 10),
        )
        self.assertEqual(matched.details["fp"], 1)
        self.assertEqual(matched.details["fn"], 1)


class SegmentationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.prediction = Path(directory.name, "prediction.png")
        self.label = Path(directory.name, "label.png")

    def save_masks(self, prediction_ids, label_ids, *, palette=False):
        for ids, path in ((prediction_ids, self.prediction), (label_ids, self.label)):
            image = Image.fromarray(np.array(ids, dtype=np.uint8))
            if palette:
                image.putpalette([entry for i in range(256) for entry in (255 - i, 0, 0)])
            image.save(path)

    def test_masks_keep_palette_indices_ignore_pixels_and_exclude_bicycle_only_from_mean(self):
        self.save_masks([[0, 1, 13, 13]], [[0, 1, 1, 255]], palette=True)
        matrix = segmentation_confusion(self.prediction, self.label, class_count=15)
        self.assertEqual(matrix.shape, (15, 15))
        self.assertEqual(matrix[1, 13], 1)
        self.assertEqual(matrix[:, 13].sum(), 1)
        classes = [str(class_id) for class_id in range(15)]
        summary = segmentation_summary([matrix], classes, exclude_from_mean=(13,))
        self.assertEqual(summary["valid_pixels"], 3)
        self.assertEqual(summary["correct_pixels"], 2)
        self.assertEqual(summary["miou"], 0.75)
        self.assertEqual(summary["scored_class_count"], 2)
        self.assertEqual(summary["class_rows"][13]["iou"], 0.0)
        self.assertFalse(summary["class_rows"][13]["in_mean"])
        self.assertIsNone(summary["class_rows"][14]["iou"])
        json.dumps(summary, allow_nan=False)

    def test_bicycle_unpredicted_already_has_no_mean_weight(self):
        self.save_masks([[0, 1, 0]], [[0, 1, 1]])
        matrix = segmentation_confusion(self.prediction, self.label, class_count=15)
        classes = [str(class_id) for class_id in range(15)]
        raw = segmentation_summary([matrix], classes)
        corrected = segmentation_summary([matrix], classes, exclude_from_mean=(13,))
        self.assertEqual(raw["scored_class_count"], corrected["scored_class_count"])
        self.assertEqual(raw["miou"], corrected["miou"])
        self.assertIsNone(corrected["class_rows"][13]["iou"])

    def test_aggregate_counts_before_division_and_handle_empty_union(self):
        good = np.array([[1, 0], [0, 0]])
        wrong = np.array([[0, 3], [0, 0]])
        summary = segmentation_summary([good, wrong], ["Background", "Person"])
        self.assertEqual(summary["miou"], 0.125)
        empty = segmentation_summary([np.zeros((2, 2), dtype=np.int64)], ["Background", "Person"])
        self.assertIsNone(empty["miou"])
        self.assertEqual(empty["valid_pixels"], 0)

    def test_rejects_wrong_dimensions_and_unknown_class_ids(self):
        self.save_masks([[0]], [[0, 1]])
        with self.assertRaisesRegex(ValueError, "dimensions"):
            segmentation_confusion(self.prediction, self.label, class_count=2)
        self.save_masks([[5]], [[0]])
        with self.assertRaisesRegex(ValueError, "class ID"):
            segmentation_confusion(self.prediction, self.label, class_count=2)
        self.save_masks([[0]], [[5]])
        with self.assertRaisesRegex(ValueError, "class ID"):
            segmentation_confusion(self.prediction, self.label, class_count=2)
