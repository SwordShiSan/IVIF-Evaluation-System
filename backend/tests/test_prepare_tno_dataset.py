import unittest
from pathlib import PurePosixPath

from scripts.prepare_tno_dataset import _classify, _sample_id, _score


class TnoModalityMappingTests(unittest.TestCase):
    def test_ir_scene_name_containing_vis_is_not_visible_candidate(self):
        self.assertTrue(_classify("IR_hei_vis_g.bmp", "ir"))
        self.assertFalse(_classify("IR_hei_vis_g.bmp", "vis"))

    def test_explicit_visible_label_precedes_scene_fragment_and_photo(self):
        explicit = "VIS_hei_vis_r.bmp"
        scene_fragment = "hei_vis-rg.bmp"
        generic_photo = "photo.bmp"

        self.assertTrue(_classify(explicit, "vis"))
        self.assertTrue(_classify(scene_fragment, "vis"))
        self.assertLess(_score(explicit, "vis"), _score(scene_fragment, "vis"))
        self.assertLess(_score(scene_fragment, "vis"), _score(generic_photo, "vis"))

    def test_visible_and_infrared_tokens_do_not_cross_classify(self):
        self.assertFalse(_classify("VIS_IR_reference.bmp", "ir"))
        self.assertTrue(_classify("VIS_IR_reference.bmp", "vis"))

    def test_sample_ids_are_stable_and_short_for_versioned_windows_paths(self):
        scene = PurePosixPath("TNO_Image_Fusion_Dataset/Triclobs_images/soldier_behind_smoke")
        sample_id = _sample_id(scene)
        self.assertEqual(sample_id, _sample_id(scene))
        self.assertLessEqual(len(sample_id), 47)
        self.assertNotEqual(sample_id, _sample_id(scene.parent / "soldier_behind_smoke_2"))


if __name__ == "__main__":
    unittest.main()
