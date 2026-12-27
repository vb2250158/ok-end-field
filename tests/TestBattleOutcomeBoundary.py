import re
import json
from pathlib import Path
import types
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.data.FeatureList import FeatureList as fL
from src.tasks.mixin.battle_mixin import BattleMixin, BattleOutcomeError
from src.tasks.onetime.AutoCombatLogic import AutoCombatLogic
from src.tasks.onetime.BattleTask import BattleTask
from tests.TestDailyBattleToEnd import _ToEndTaskHarness, _make_impl


def outcome_language():
    resource = json.loads((Path(__file__).resolve().parents[1] / 'assets/lang/battle_outcome.json').read_text(encoding='utf-8'))
    return SimpleNamespace(**{key: re.compile(value['zh_CN']['pattern']) for key, value in resource.items()})


class TestBattleOutcomeBoundary(unittest.TestCase):
    def test_explicit_defeat_cannot_be_success_after_hud_exit(self):
        task = SimpleNamespace(now=0, lang=SimpleNamespace(battle_outcome=outcome_language()))
        task.active_time = lambda: task.now
        task.get_battle_config = lambda *args: 0
        task.log_info = Mock()
        task.sleep = lambda delay: None
        task.box_of_screen = lambda *args: args
        task.ocr = lambda **kwargs: [object()] if kwargs['match'].search('行动失败') else []
        task._raise_if_battle_failed = lambda: BattleMixin._raise_if_battle_failed(task)
        task.is_battle_settlement = lambda: False
        task.next_frame = lambda: setattr(task, 'now', task.now + 16)
        with patch('src.tasks.mixin.battle_mixin.AutoCombatLogic') as combat:
            combat.return_value.run.return_value = True
            with self.assertRaisesRegex(RuntimeError, 'battle_defeated'):
                BattleMixin.auto_battle(task)
        self.assertEqual(combat.return_value.run.call_count, 1)

    def test_entry_cost_text_is_not_a_claim_button(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
        task.lang.battle_outcome = outcome_language()
        task._check_reward_scene = types.MethodType(BattleTask._check_reward_scene, task)
        task.ocr = lambda **kwargs: [object()] if kwargs['match'].search('进入协议空间') else []
        task.next_frame = Mock()
        task.wait_ocr = Mock(return_value=[SimpleNamespace(name='领取奖励消耗80')])
        task.click_with_alt = Mock()
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'battle_reward_stage_entry'):
                task.to_end()
        task.click_with_alt.assert_not_called()

    def test_no_marker_no_claim_is_a_failed_search(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
        task._check_reward_scene = Mock()
        task.yolo_detect = lambda *args, **kwargs: []
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
            self.assertFalse(task.to_end())

    def test_claim_phase_rejects_stage_entry_without_input_or_wait(self):
        task = SimpleNamespace(battle_ctx=SimpleNamespace(left_ticket=200), _battle_stage_cost=80,
                               lang=SimpleNamespace(battle_outcome=outcome_language()),
                               box=SimpleNamespace(bottom_right=object()))
        task.ocr = lambda **kwargs: [object()] if kwargs['match'].search('进入协议空间') else []
        task.box_of_screen = lambda *args: args
        task.next_frame = Mock()
        task._raise_if_battle_failed = lambda: BattleMixin._raise_if_battle_failed(task)
        task._check_reward_scene = lambda: BattleTask._check_reward_scene(task)
        task.log_info = Mock()
        task.wait_ui_stable = Mock()
        task.wait_feature = Mock(return_value=False)
        task.press_key = Mock()
        task.active_time = Mock(side_effect=[0, 61])
        with self.assertRaisesRegex(RuntimeError, 'battle_reward_stage_entry'):
            BattleTask.get_claim(task)
        task.wait_ui_stable.assert_not_called()
        task.press_key.assert_not_called()

    def test_defeat_detected_before_hud_absence_debounce_can_report_end(self):
        from tests.TestSquadHudDetector import _ExitHarness
        task = _ExitHarness()
        task.present = False
        task.lang = SimpleNamespace(battle_outcome=outcome_language())
        task.box_of_screen = lambda *args: args
        task.ocr = lambda **kwargs: [object()] if kwargs['match'].search('行 动 失 败') else []
        task._raise_if_battle_failed = lambda: BattleMixin._raise_if_battle_failed(task)
        with self.assertRaisesRegex(RuntimeError, 'battle_defeated'):
            task._check_single_exit_condition()
        self.assertEqual(task.exit_check_count, 0)

    def _reward_wait(self, task, prompts, page):
        def wait(*, feature, **kwargs):
            if feature == fL.space_get_claim:
                return prompts()
            self.assertEqual(fL.get_claim_page, feature)
            return page(**kwargs)

        task.wait_feature = Mock(side_effect=wait)

    def test_stable_real_claim_without_failure_or_entry_remains_successful(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
        task.lang.battle_outcome = outcome_language()
        task._check_reward_scene = types.MethodType(BattleTask._check_reward_scene, task)
        task.ocr = lambda **kwargs: []
        task.next_frame = Mock()
        prompts = Mock(return_value=object())
        task.click_with_alt = Mock()
        def wait_page(*, pre_action, **kwargs):
            pre_action()
            return task.click_with_alt.called

        self._reward_wait(task, prompts, wait_page)
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
            self.assertTrue(task.to_end())
        task.click_with_alt.assert_called_once_with(prompts.return_value)

    def test_retry_ignores_already_open_page_between_ticks(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
        prompts = Mock(return_value=object())
        task.click_with_alt = Mock()
        task.find_one = Mock(side_effect=lambda **kwargs: task.click_with_alt.called)

        def wait_page(*, pre_action, **kwargs):
            pre_action()
            pre_action()
            return task.click_with_alt.called

        self._reward_wait(task, prompts, wait_page)
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
            self.assertTrue(task.to_end())
        task.click_with_alt.assert_called_once_with(prompts.return_value)

    def test_claim_interrupted_by_entry_or_defeat_after_icon_wait(self):
        for title, reason in (('进入协议空间', 'battle_reward_stage_entry'), ('行动失败', 'battle_defeated')):
            with self.subTest(title=title):
                task = _make_impl(_ToEndTaskHarness())
                task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
                task.lang.battle_outcome = outcome_language()
                task._check_reward_scene = types.MethodType(BattleTask._check_reward_scene, task)
                prompts = Mock(return_value=object())
                task.ocr = lambda **kw: [object()] if prompts.call_count >= 3 and kw['match'].search(title) else []
                task.next_frame = Mock()
                task.click_with_alt = Mock()
                self._reward_wait(task, prompts, lambda **kw: kw['pre_action']())
                with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
                    with self.assertRaisesRegex(BattleOutcomeError, reason):
                        task.to_end()
                task.click_with_alt.assert_not_called()

    def test_page_appears_during_icon_wait(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='normal')
        prompts = Mock(return_value=object())
        task.click_with_alt = Mock()
        task.find_one = Mock(side_effect=lambda **kwargs: prompts.call_count >= 3)
        self._reward_wait(task, prompts, lambda **kw: kw['pre_action']() or task.find_one())
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=False):
            self.assertTrue(task.to_end())
        task.click_with_alt.assert_not_called()

    def test_cost_explanation_is_excluded_even_without_entry_anchor(self):
        pattern = outcome_language().claim_interaction
        self.assertIsNone(pattern.search('领取奖励消耗80'))
        self.assertIsNotNone(pattern.search('领取奖励'))

    def test_explicit_defeat_never_triggers_gather_navigation_recovery(self):
        task = _make_impl(_ToEndTaskHarness())
        task.battle_ctx = SimpleNamespace(is_extra_mode=False, category_name='gather')
        task.lang.battle_outcome = outcome_language()
        task._check_reward_scene = types.MethodType(BattleTask._check_reward_scene, task)
        task.ocr = lambda **kwargs: [object()] if kwargs['match'].search('行动失败') else []
        task.next_frame = Mock()
        task._gather_retry_navigate = Mock()
        with patch('src.tasks.onetime.BattleTask.is_world_map_text', return_value=True):
            with self.assertRaisesRegex(RuntimeError, 'battle_defeated'):
                task.to_end()
        task._gather_retry_navigate.assert_not_called()

    def test_actual_combat_loop_propagates_defeat_and_releases_held_attack(self):
        from tests.TestConditionalRotation import _FakeTask
        task = _FakeTask({})
        task.mouse_down = Mock()
        task.mouse_up = Mock()
        task._check_single_exit_condition = Mock(side_effect=BattleOutcomeError('battle_defeated'))
        logic = AutoCombatLogic(task)
        with self.assertRaisesRegex(BattleOutcomeError, 'battle_defeated'):
            logic.run(start_sleep=0, deadline=10)
        task.mouse_up.assert_called()
        self.assertFalse(logic._normal_attack_hold_enabled)


if __name__ == '__main__':
    unittest.main()
