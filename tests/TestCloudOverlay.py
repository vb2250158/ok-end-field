import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from ok import Config, TriggerTask

from src.cloud import overlay
from src.cloud.settings import HIDE_ONLY_DURING_TASK, HIDE_OVERLAY, cloud_settings


class CloudOverlayPolicyTest(unittest.TestCase):
    def test_policy_distinguishes_one_time_and_trigger_tasks(self):
        settings = {HIDE_OVERLAY: False, HIDE_ONLY_DURING_TASK: True}
        task = SimpleNamespace(running=True, paused=False)
        executor = SimpleNamespace(current_task=task, paused=False)
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        settings[HIDE_OVERLAY] = True
        self.assertTrue(overlay.overlay_should_hide(settings, executor))
        task.paused = True
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        task.paused = False
        executor.paused = True
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        executor.paused = False
        task.running = False
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        executor.current_task = unittest.mock.Mock(spec=TriggerTask, running=True, paused=False)
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        executor.current_task._auto_combat_active = True
        self.assertTrue(overlay.overlay_should_hide(settings, executor))
        executor.current_task.paused = True
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        executor.current_task.running = False
        executor.current_task.paused = False
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        executor.current_task = None
        self.assertFalse(overlay.overlay_should_hide(settings, executor))
        settings[HIDE_ONLY_DURING_TASK] = False
        self.assertTrue(overlay.overlay_should_hide(settings, executor))
        self.assertTrue(overlay.overlay_should_hide(settings, None))

    def test_existing_resolution_survives_new_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Config("Cloud Browser", {"resolution": "1920x1080"}, folder=folder)
            old["resolution"] = "1280x720"
            with patch(
                "src.cloud.settings.Config", side_effect=lambda name, defaults: Config(name, defaults, folder=folder)
            ):
                settings = cloud_settings.__wrapped__()
            self.assertEqual(settings["resolution"], "1280x720")
            self.assertFalse(settings[HIDE_OVERLAY])
            self.assertFalse(settings[HIDE_ONLY_DURING_TASK])
            settings[HIDE_OVERLAY] = True
            settings[HIDE_ONLY_DURING_TASK] = True
            from src.cloud.resolution import save_resolution

            save_resolution(settings, (1600, 900))
            with patch(
                "src.cloud.settings.Config", side_effect=lambda name, defaults: Config(name, defaults, folder=folder)
            ):
                restored = cloud_settings.__wrapped__()
            self.assertEqual(restored["resolution"], "1600x900")
            self.assertTrue(restored[HIDE_OVERLAY])
            self.assertTrue(restored[HIDE_ONLY_DURING_TASK])

    def test_install_preserves_on_run_and_waits_only_on_executor_thread(self):
        from ok.core.events import communicate
        from ok.device.capture_methods.browser import BrowserCaptureMethod
        from ok.device.interaction_methods.browser import BrowserInteraction

        calls = []

        def original(_self):
            calls.append("original")

        async def launch(_self):
            return None

        def run_in_loop(coroutine):
            calls.append("sync")
            asyncio.run(coroutine)

        capture = SimpleNamespace(page=object(), loop=SimpleNamespace(is_running=lambda: True), run_in_loop=run_in_loop)
        interaction = SimpleNamespace(capture=capture)
        executor = SimpleNamespace(is_executor_thread=lambda: True)
        with (
            patch.object(BrowserCaptureMethod, "_launch_browser_async", launch),
            patch.object(BrowserInteraction, "on_run", original),
            patch.object(overlay, "_is_cloud_capture", return_value=True),
            patch.object(overlay, "sync_cloud_overlay", new_callable=AsyncMock) as sync,
            patch.object(overlay, "_listen_for_document") as listen,
            patch.object(communicate.task, "connect") as task_connect,
            patch.object(communicate.executor_paused, "connect") as pause_connect,
            patch("ok.og.executor", executor),
        ):
            overlay.install_cloud_overlay()
            overlay.install_cloud_overlay()
            BrowserInteraction.on_run(interaction)
            self.assertEqual(calls, ["original", "sync"])
            sync.assert_awaited_once_with(capture)
            task_connect.assert_called_once()
            pause_connect.assert_called_once()
            executor.is_executor_thread = lambda: False
            BrowserInteraction.on_run(interaction)
            self.assertEqual(calls, ["original", "sync", "original"])
            sync.reset_mock()
            asyncio.run(BrowserCaptureMethod._launch_browser_async(capture))
            listen.assert_called_once_with(capture)
            sync.assert_awaited_once_with(capture, force=True)


class CloudOverlayEventsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = {HIDE_OVERLAY: True, HIDE_ONLY_DURING_TASK: True}
        self.task = SimpleNamespace(running=True, paused=False)
        self.executor = SimpleNamespace(current_task=self.task, paused=False)
        self.page = SimpleNamespace(
            is_closed=lambda: False,
            evaluate=AsyncMock(return_value=True),
            main_frame=SimpleNamespace(id="main"),
            _session=SimpleNamespace(on=Mock()),
        )
        self.capture = SimpleNamespace(
            page=self.page, config={"url": "https://example.test/cloud"}, loop=asyncio.get_running_loop()
        )
        self.patches = [
            patch.object(overlay, "cloud_settings", return_value=self.settings),
            patch.object(overlay, "_is_cloud_capture", return_value=True),
            patch("ok.og.executor", self.executor),
            patch("ok.og.device_manager", SimpleNamespace(capture_method=self.capture)),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def states(self):
        return [call.args[1]["hidden"] for call in self.page.evaluate.await_args_list]

    async def settle(self):
        await asyncio.sleep(0.02)

    async def test_initial_sync_and_duplicate_events(self):
        await overlay.sync_cloud_overlay(self.capture)
        overlay.request_cloud_overlay_sync(object())
        overlay.request_cloud_overlay_sync(None)
        await self.settle()
        self.assertEqual(self.states(), [True])

    async def test_task_pause_resume_finish_cancel_and_trigger(self):
        await overlay.sync_cloud_overlay(self.capture)
        self.task.paused = True
        overlay.request_cloud_overlay_sync(self.task)
        await self.settle()
        self.task.paused = False
        overlay.request_cloud_overlay_sync(None)
        await self.settle()
        self.executor.paused = True
        overlay.request_cloud_overlay_sync(False)
        await self.settle()
        self.executor.paused = False
        overlay.request_cloud_overlay_sync(True)
        await self.settle()
        self.task.running = False
        self.executor.current_task = None
        overlay.request_cloud_overlay_sync(self.task)
        await self.settle()
        self.executor.current_task = unittest.mock.Mock(spec=TriggerTask, running=True, paused=False)
        overlay.request_cloud_overlay_sync(self.executor.current_task)
        await self.settle()
        self.executor.current_task._auto_combat_active = True
        overlay.request_cloud_overlay_sync(self.executor.current_task)
        await self.settle()
        self.executor.current_task._auto_combat_active = False
        overlay.request_cloud_overlay_sync(self.executor.current_task)
        await self.settle()
        self.assertEqual(self.states(), [True, False, True, False, True, False, True, False])

    async def test_settings_and_navigation(self):
        self.settings[HIDE_OVERLAY] = False
        await overlay.sync_cloud_overlay(self.capture)
        self.settings[HIDE_OVERLAY] = True
        self.settings[HIDE_ONLY_DURING_TASK] = False
        overlay.request_cloud_overlay_sync()
        await self.settle()
        overlay._listen_for_document(self.capture)
        overlay._listen_for_document(self.capture)
        handlers = {call.args[0]: call.args[1] for call in self.page._session.on.call_args_list}
        self.assertEqual(set(handlers), {"Runtime.executionContextCreated", "Page.navigatedWithinDocument"})
        callback = handlers["Runtime.executionContextCreated"]
        callback({"context": {"auxData": {"isDefault": True, "frameId": "child"}}})
        await self.settle()
        self.assertEqual(self.states(), [False, True])
        callback({"context": {"auxData": {"isDefault": True, "frameId": "main"}}})
        await self.settle()
        self.assertEqual(self.states(), [False, True, True])
        handlers["Page.navigatedWithinDocument"]({"frameId": "main"})
        await self.settle()
        self.assertEqual(self.states(), [False, True, True, True])

    async def test_failure_and_timeout_do_not_cache_success(self):
        self.settings[HIDE_OVERLAY] = False
        await overlay.sync_cloud_overlay(self.capture)
        self.settings[HIDE_OVERLAY] = True
        self.page.evaluate.side_effect = RuntimeError("context destroyed")
        await overlay.sync_cloud_overlay(self.capture)

        async def hang(*_):
            await asyncio.Event().wait()

        self.page.evaluate.side_effect = hang
        with patch.object(overlay, "_UPDATE_TIMEOUT", 0.01):
            await overlay.sync_cloud_overlay(self.capture)
        self.settings[HIDE_OVERLAY] = False
        self.page.evaluate.side_effect = None
        await overlay.sync_cloud_overlay(self.capture)
        self.assertEqual(self.states(), [False, True, True, False])
        self.page.is_closed = lambda: True
        await overlay.sync_cloud_overlay(self.capture)
        self.assertEqual(len(self.states()), 4)

    async def test_rapid_changes_are_serialized(self):
        entered, release = asyncio.Event(), asyncio.Event()
        applied = []

        async def evaluate(_script, args):
            if not entered.is_set():
                entered.set()
                await release.wait()
            applied.append(args["hidden"])
            return True

        self.page.evaluate.side_effect = evaluate
        first = asyncio.create_task(overlay.sync_cloud_overlay(self.capture))
        await entered.wait()
        self.task.paused = True
        overlay.request_cloud_overlay_sync()
        await self.settle()
        release.set()
        await first
        await self.settle()
        self.assertEqual(applied, [True, False])


class CloudSettingsUiTest(unittest.TestCase):
    def test_child_visibility_and_saved_values(self):
        # Qt widgets and their animations share process-wide state. Keep this
        # settings interaction separate from the other offscreen UI suites.
        if os.environ.get("EF_CLOUD_SETTINGS_UI_TEST") != "1":
            env = {**os.environ, "EF_CLOUD_SETTINGS_UI_TEST": "1", "QT_QPA_PLATFORM": "offscreen"}
            result = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-m",
                    "unittest",
                    "tests.TestCloudOverlay.CloudSettingsUiTest.test_child_visibility_and_saved_values",
                ],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return

        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        from src.patches.ok_qt_compat import install_ok_qt_compat

        install_ok_qt_compat()
        from src.gui.CloudSettings import CloudSettingsCard

        settings = {HIDE_OVERLAY: False, HIDE_ONLY_DURING_TASK: False}
        with patch("src.gui.CloudSettings.ui_tr", side_effect=lambda text: text):
            group = CloudSettingsCard(settings=settings)
        self.assertTrue(group.task_card.isHidden())
        self.assertTrue(group.task_card.property("subConfig"))
        self.assertFalse(hasattr(group.task_card, "contentLabel"))
        group.hide_card.switch_button.setChecked(True)
        self.assertTrue(settings[HIDE_OVERLAY])
        self.assertFalse(group.task_card.isHidden())
        group.task_card.switch_button.setChecked(True)
        self.assertTrue(settings[HIDE_ONLY_DURING_TASK])
        group.hide_card.switch_button.setChecked(False)
        self.assertTrue(group.task_card.isHidden())
        self.assertTrue(settings[HIDE_ONLY_DURING_TASK])
        group.hide_card.switch_button.setChecked(True)
        self.assertTrue(group.task_card.switch_button.isChecked())
        group.deleteLater()
        app.processEvents()

        from ok.ui.qt.settings.SettingTab import SettingTab

        from src.patches.cloud_settings_patch import install_cloud_settings

        class Group:
            def __init__(self):
                self.cards = []

            def addSettingCard(self, card):
                self.cards.append(card)

        basic, email, cloud = (
            object(),
            SimpleNamespace(config=SimpleNamespace(config_file="Email Config.json")),
            object(),
        )

        def add_global_config(tab):
            tab.basic_group.addSettingCard(basic)
            tab.basic_group.addSettingCard(email)

        with (
            patch.object(SettingTab, "add_global_config", add_global_config),
            patch("src.gui.CloudSettings.CloudSettingsCard", return_value=cloud),
        ):
            install_cloud_settings()
            tab = SimpleNamespace(basic_group=Group())
            SettingTab.add_global_config(tab)
            self.assertEqual(tab.basic_group.cards, [basic, cloud, email])
