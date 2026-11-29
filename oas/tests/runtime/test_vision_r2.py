import gc
import unittest
from unittest.mock import patch
import weakref

import cv2
import numpy as np

from module.atom.image import RuleImage, set_roi_match_padding
from module.atom.ocr import RuleOcr
from module.vision.frame_context import FrameContext, register_image_padding
from module.vision.template_cache import TemplateCache


def sample():
    tile = np.random.default_rng(34).integers(0, 255, (5, 5, 3), dtype=np.uint8)
    image = np.zeros((32, 32, 3), dtype=np.uint8)
    image[10:15, 10:15] = tile
    rule = RuleImage((10, 10, 5, 5), (12, 10, 5, 5), 'Template matching', 0.99, 'synthetic.png')
    rule._image = tile
    return image, rule


class FrameTests(unittest.TestCase):
    def tearDown(self):
        set_roi_match_padding(0)

    def test_desktop_and_emulator_padding_follow_the_image(self):
        desktop, rule = sample()
        emulator = desktop.copy()
        register_image_padding(desktop, 2)
        register_image_padding(emulator, 0)
        set_roi_match_padding(9)  # Last initialized device must not win.
        self.assertTrue(rule.match(desktop))
        self.assertEqual(rule.roi_front[:2], [10, 10])
        self.assertFalse(rule.match(emulator))
        self.assertTrue(rule.match(desktop))

    def test_snapshot_is_readonly_and_independent_of_legacy_image(self):
        image, _ = sample()
        frame = FrameContext(image)
        expected = frame.rgb.copy()
        image[:] = 255
        np.testing.assert_array_equal(frame.rgb, expected)
        with self.assertRaises(ValueError):
            frame.rgb[0, 0] = 1
        self.assertIs(frame.gray, frame.gray)
        self.assertFalse(frame.gray.flags.writeable)

    def test_match_cache_preserves_roi_score_and_threshold_semantics(self):
        image, rule = sample()
        frame = FrameContext(image, pad_px=2)
        with patch('module.atom.image.cv2.matchTemplate', wraps=cv2.matchTemplate) as match:
            self.assertTrue(rule.match(frame))
            score = rule.last_score
            rule.roi_front[:2] = [99, 99]
            self.assertTrue(rule.match(frame))
            self.assertEqual(rule.roi_front[:2], [10, 10])
            self.assertEqual(rule.last_score, score)
            self.assertEqual(match.call_count, 1)
            self.assertFalse(rule.match(frame, threshold=1.1))
            self.assertEqual(match.call_count, 2)
            self.assertTrue(rule.match(FrameContext(image, pad_px=2)))
            self.assertEqual(match.call_count, 3)

    def test_same_frame_ocr_is_cached_without_loading_a_model(self):
        calls = []
        rule = RuleOcr('test', 'Single', 'Default', (0, 0, 2, 2), (0, 0, 2, 2), '')
        rule.ocr_single_line = lambda image: calls.append(image.shape) or '文字'
        frame = FrameContext(np.zeros((5, 5, 3), dtype=np.uint8))
        self.assertEqual(rule.ocr(frame), '文字')
        self.assertEqual(rule.ocr(frame), '文字')
        self.assertEqual(len(calls), 1)
        self.assertEqual(frame.ocr_hits, 1)

    def test_template_pyramid_has_bounded_memory_and_no_reused_id_keys(self):
        cache = TemplateCache(max_bytes=4000, max_entries=2)
        image = np.zeros((10, 10, 3), dtype=np.uint8)
        source = weakref.ref(image)
        gray = cache.get(image, gray=True)
        self.assertIs(gray, cache.get(image, gray=True))
        cache.get(image, scale=0.8)
        cache.get(image, scale=0.9)
        self.assertLessEqual(len(cache.entries), 2)
        self.assertLessEqual(cache.bytes, 4000)
        del image
        gc.collect()
        self.assertIsNotNone(source())
        cache.clear()
        gc.collect()
        self.assertIsNone(source())


if __name__ == '__main__':
    unittest.main()
