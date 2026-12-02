"""Offline source-contract tests; SDK, capture, input and OCR are replaced."""
import importlib.util
from hashlib import sha256
from pathlib import Path
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image


def load_task():
    common = ModuleType('src.tasks.mixin.common')
    common.Common = object
    config = ModuleType('src.config')
    config.config = {}
    feature = ModuleType('src.data.FeatureList')
    feature.FeatureList = SimpleNamespace(claim_gift='claim_gift')
    path = Path(__file__).resolve().parents[1] / 'src/tasks/onetime/RewardStatusInspectionTask.py'
    spec = importlib.util.spec_from_file_location('isolated_endfield_inspector', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict('sys.modules', {'src.tasks.mixin.common': common, 'src.config': config, 'src.data.FeatureList': feature}):
        spec.loader.exec_module(module)
    return module


SOURCE = load_task()
Task = SOURCE.RewardStatusInspectionTask


def word(name, x, y, width=30, height=20):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class SourceTests(unittest.TestCase):
    def navigation(self, pages):
        task = object.__new__(Task)
        task.config = {'日常奖励状态': True}
        task.lang = SimpleNamespace(daily_routine_mixin=SimpleNamespace(
            k_8d0e83fc='daily', k_d7613f0e='tasks', k_727d1bec='rewards',
            k_105cdd5a='category', k_23926d61='go'))
        task.box = SimpleNamespace(top='top', bottom_right='bottom_right', left='left')
        task.actions, task.observed = [], []
        task.wait_click_ocr = lambda **kw: task.actions.append(('tab', kw['match'])) or True
        task.wait_ocr = lambda **kw: [word('daily tasks', 500, 800), word('weekly tasks', 500, 950)]
        task.click_box = lambda **kw: task.actions.append(('category', kw['box'].name))
        task.press_key = lambda key: task.actions.append(('key', key))
        task.ensure_main = lambda **kw: task.actions.append(('main', kw.get('time_out')))
        task.swipe_relative = lambda *args, **kw: task.actions.append(('swipe', args))
        iterator = iter(pages)

        def inspect(name, category=None):
            task.observed.append(name)
            if name.startswith('pass-rewards-'):
                level, tiers = next(iterator)
                return {'currentLevels': level, 'visibleLevels': tiers}
            return {'page': name}

        task.inspect_page = inspect
        return task

    def test_full_run_visits_categories_first_tier_and_final_account_without_claiming(self):
        task = self.navigation([([7], [5, 6, 7]), ([7], [2, 3, 4, 5]), ([7], [1, 2, 3])])
        self.assertTrue(task.run())
        self.assertEqual(task.observed, ['account-before', 'daily-status', 'pass-tasks-overview',
            'pass-tasks-0', 'pass-tasks-1', 'pass-rewards-0', 'pass-rewards-1', 'pass-rewards-2', 'account-after'])
        self.assertEqual({value for kind, value in task.actions if kind == 'tab'}, {'daily', 'go', 'tasks', 'rewards'})

    def test_daily_only_flag_cannot_select_partial_operation(self):
        task = self.navigation([])
        task.config = {'查看通行证': False}
        with self.assertRaises(ValueError):
            task.run()
        self.assertEqual(task.actions, [])

    def test_missing_first_tier_stuck_track_fails_without_account_closure(self):
        task = self.navigation([([7], [5, 6, 7])] * 2)
        self.assertFalse(task.run())
        self.assertNotIn('account-after', task.observed)
        self.assertEqual(sum(kind == 'swipe' for kind, _ in task.actions), 1)

    def test_reaching_first_tier_still_requires_missing_middle_tiers(self):
        task = self.navigation([([7], [5, 6, 7]), ([7], [1, 2, 3]), ([7], [3, 4, 5])])
        self.assertTrue(task.inspect_pass_rewards())
        self.assertEqual([value for kind, value in task.actions if kind == 'swipe'],
                         [tuple(SOURCE.POLICY['backwardSwipe']), tuple(SOURCE.POLICY['forwardSwipe'])])

    def test_conflicting_or_out_of_range_levels_stop(self):
        for pages in ([([7, 8], [1, 2])], [([70], [1, 2])], [([7], [5, 6]), ([8], [1, 2])]):
            with self.subTest(pages=pages):
                self.assertFalse(self.navigation(pages).inspect_pass_rewards())

    def test_fixed_budget_never_sends_a_final_extra_swipe(self):
        pages = [([60], [2 + index % 2]) for index in range(SOURCE.POLICY['maxRewardPages'])]
        task = self.navigation(pages)
        self.assertFalse(task.inspect_pass_rewards())
        self.assertEqual(sum(kind == 'swipe' for kind, _ in task.actions), SOURCE.POLICY['maxRewardPages'] - 1)

    def test_ambiguous_or_missing_task_categories_fail(self):
        for categories in ([], [word('same', 500, 800)] * 2, [word(str(n), 500, 800) for n in range(5)]):
            task = self.navigation([])
            task.wait_ocr = lambda **kw: categories
            self.assertFalse(task.inspect_pass_tasks())

    def test_number_parser_keeps_complete_numbers_and_rejects_other_regions(self):
        words = [word('100', 1200, 500), word('7', 1300, 500), word('60', 0, 0)]
        self.assertEqual(Task.numbers_in_region(words, SOURCE.POLICY['levelRegion'], (3840, 2160)), {7, 100})

    def test_capture_is_fresh_same_input_and_unmasked_with_matching_hash(self):
        class Frame:
            shape = (2160, 3840, 3)
            def copy(self): return self
            def __getitem__(self, key): return self
        frame = Frame()
        image = Image.new('RGB', (3840, 2160))
        image.putpixel((240, 2120), (20, 130, 240))
        task = self.navigation([])
        seen = []
        task.next_frame = lambda: frame
        task.ocr = lambda **kw: seen.append(kw['frame']) or [word('daily', 1100, 400)]
        task.find_one = lambda **kw: seen.append(kw['frame']) or None
        with tempfile.TemporaryDirectory() as folder, patch.dict(SOURCE.app_config, {'screenshots_folder': folder}), patch.object(SOURCE.Image, 'fromarray', return_value=image):
            result = Task.inspect_page(task, 'daily-status')
            raw = Path(result['imagePath']).read_bytes()
            self.assertEqual(result['inputImageSha256'], sha256(raw).hexdigest())
            self.assertEqual(seen, [frame, frame, frame])
            with Image.open(result['imagePath']) as saved:
                self.assertEqual(saved.getpixel((240, 2120)), (20, 130, 240))
            task._inspection_images = SOURCE.POLICY['maxImages']
            self.assertIsNone(Task.inspect_page(task, 'daily-status'))
            self.assertEqual(len(list(Path(folder).rglob('*.png'))), 1)


if __name__ == '__main__':
    unittest.main()
