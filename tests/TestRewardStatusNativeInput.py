"""Pinned SDK class with a mock controller and real NumPy/Pillow input bytes."""
from hashlib import sha256
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from src.tasks.onetime.RewardStatusInspectionTask import RewardStatusInspectionTask, app_config


class NativeHarness(RewardStatusInspectionTask):
    def __init__(self, frame):
        self.input_frame = frame
        self.calls = []

    @property
    def box(self):
        return SimpleNamespace(top='top', left='left')

    @property
    def lang(self):
        return SimpleNamespace(daily_routine_mixin=SimpleNamespace(
            k_8d0e83fc='daily', k_d7613f0e='tasks', k_727d1bec='rewards'))

    def next_frame(self):
        self.calls.append(('next_frame', None))
        return self.input_frame

    def ocr(self, **kwargs):
        self.calls.append(('ocr', kwargs['frame']))
        return [SimpleNamespace(name='daily', x=1100, y=400, width=200, height=30)]

    def find_one(self, **kwargs):
        self.calls.append(('feature', kwargs['frame']))
        return None


class NativeInputTests(unittest.TestCase):
    def test_real_bgr_frame_survives_unmasked_and_only_one_fresh_input_is_used(self):
        frame = np.zeros((2160, 3840, 3), dtype=np.uint8)
        frame[2120, 240] = (240, 130, 20)
        task = NativeHarness(frame)
        with tempfile.TemporaryDirectory() as directory, patch.dict(app_config, {'screenshots_folder': directory}):
            result = task.inspect_page('daily-status')
            raw = Path(result['imagePath']).read_bytes()
            self.assertEqual(result['inputImageSha256'], sha256(raw).hexdigest())
            with Image.open(result['imagePath']) as image:
                self.assertEqual(image.getpixel((240, 2120)), (20, 130, 240))
        self.assertEqual([name for name, _ in task.calls], ['next_frame', 'ocr', 'ocr', 'feature'])
        observed = [value for _, value in task.calls if value is not None]
        self.assertTrue(all(value is observed[0] for value in observed))
        self.assertIsNot(observed[0], frame)

    def test_missing_or_wrong_geometry_does_not_invoke_ocr_or_save(self):
        for frame in (None, np.zeros((90, 160, 3), dtype=np.uint8)):
            task = NativeHarness(frame)
            self.assertIsNone(task.inspect_page('daily-status'))
            self.assertEqual(task.calls, [('next_frame', None)])


if __name__ == '__main__':
    unittest.main()
