"""Control the cloud page's floating menu and network indicator."""

import asyncio
from functools import wraps

from ok import Logger, TriggerTask, og

from src.cloud.settings import HIDE_ONLY_DURING_TASK, HIDE_OVERLAY, cloud_settings

logger = Logger.get_logger(__name__)
_UPDATE_TIMEOUT = 2

# These selectors target the website UI, outside the streamed video.
_SET_OVERLAY = r"""({hidden, url}) => {
    const root = document.documentElement;
    if (!root) return false;
    const target = new URL(url);
    const matches = location.origin === target.origin &&
        location.pathname.replace(/\/$/, '') === target.pathname.replace(/\/$/, '');
    const id = 'ef-cloud-overlay-style';
    const attribute = 'data-ef-cloud-overlay-hidden';
    const existing = document.getElementById(id);
    if (!hidden || !matches) {
        root.removeAttribute(attribute);
        existing?.remove();
        return !hidden;
    }
    if (!existing) {
        const style = document.createElement('style');
        style.id = id;
        style.textContent =
            'html[' + attribute + '] div:has(> button[aria-label="游戏菜单"]),' +
            'html[' + attribute + '] #game-video:has(> video#WelinkGameVideo) + div:has(> span > svg):not(:has(input, textarea, button)) {' +
            'visibility: hidden !important; pointer-events: none !important; }';
        (document.head || root).appendChild(style);
    }
    root.setAttribute(attribute, '');
    return true;
}"""


def overlay_should_hide(settings, executor):
    if not settings.get(HIDE_OVERLAY, False):
        return False
    if not settings.get(HIDE_ONLY_DURING_TASK, False):
        return True
    task = getattr(executor, "current_task", None)
    return bool(
        task is not None
        and (not isinstance(task, TriggerTask) or getattr(task, "_auto_combat_active", False))
        and getattr(task, "running", False)
        and not getattr(task, "paused", False)
        and not getattr(executor, "paused", True)
    )


def _is_cloud_capture(capture):
    from ok.device.capture_methods.browser import BrowserCaptureMethod

    if not isinstance(capture, BrowserCaptureMethod):
        return False

    from src.cloud.start_game import _same_page
    from src.config import config

    return _same_page(capture.config.get("url"), config["browser"]["url"])


async def sync_cloud_overlay(capture, *, force=False):
    page = capture.page
    if page is None or page.is_closed():
        return
    # Serialize updates on the browser loop and cache only successful writes.
    if not hasattr(page, "_ef_overlay_lock"):
        page._ef_overlay_lock = asyncio.Lock()
    async with page._ef_overlay_lock:
        if capture.page is not page or page.is_closed():
            return
        hidden = overlay_should_hide(cloud_settings(), getattr(og, "executor", None))
        if not force and getattr(page, "_ef_overlay_hidden", None) is hidden:
            return
        page._ef_overlay_hidden = None
        try:
            applied = await asyncio.wait_for(
                page.evaluate(_SET_OVERLAY, {"hidden": hidden, "url": capture.config["url"]}),
                timeout=_UPDATE_TIMEOUT,
            )
        except Exception as exc:
            logger.warning(f"Cloud overlay update failed: {exc}")
            return
        if applied:
            page._ef_overlay_hidden = hidden


def request_cloud_overlay_sync(*_args, **_kwargs):
    manager = getattr(og, "device_manager", None)
    capture = getattr(manager, "capture_method", None)
    if _is_cloud_capture(capture) and capture.page is not None and capture.loop.is_running():
        asyncio.run_coroutine_threadsafe(sync_cloud_overlay(capture), capture.loop)


def _listen_for_document(capture):
    page = capture.page
    if getattr(page, "_ef_overlay_listening", False):
        return

    def context_created(params):
        context = params.get("context", {}).get("auxData") or {}
        if (
            capture.page is page
            and context.get("isDefault")
            and page.main_frame
            and context.get("frameId") == page.main_frame.id
        ):
            asyncio.run_coroutine_threadsafe(sync_cloud_overlay(capture, force=True), capture.loop)

    def navigated_within_document(params):
        if capture.page is page and page.main_frame and params.get("frameId") == page.main_frame.id:
            asyncio.run_coroutine_threadsafe(sync_cloud_overlay(capture, force=True), capture.loop)

    # The framework disposes the CDP session and its handlers when the page closes.
    page._session.on("Runtime.executionContextCreated", context_created)
    page._session.on("Page.navigatedWithinDocument", navigated_within_document)
    page._ef_overlay_listening = True


def install_cloud_overlay():
    from ok.core.events import communicate
    from ok.device.capture_methods.browser import BrowserCaptureMethod
    from ok.device.interaction_methods.browser import BrowserInteraction

    launch = BrowserCaptureMethod._launch_browser_async
    if getattr(launch, "_ef_cloud_overlay", False):
        return
    on_run = BrowserInteraction.on_run

    @wraps(launch)
    async def launch_with_overlay(self, *args, **kwargs):
        result = await launch(self, *args, **kwargs)
        if _is_cloud_capture(self) and self.page is not None:
            _listen_for_document(self)
            await sync_cloud_overlay(self, force=True)
        return result

    @wraps(on_run)
    def on_run_with_overlay(self, *args, **kwargs):
        result = on_run(self, *args, **kwargs)
        executor = getattr(og, "executor", None)
        if _is_cloud_capture(self.capture) and executor is not None and executor.is_executor_thread():
            # TaskExecutor calls on_run before requesting the first frame or input.
            capture = self.capture
            if capture.page is not None and capture.loop.is_running():
                capture.run_in_loop(asyncio.wait_for(sync_cloud_overlay(capture), timeout=_UPDATE_TIMEOUT + 0.5))
        return result

    launch_with_overlay._ef_cloud_overlay = True
    BrowserCaptureMethod._launch_browser_async = launch_with_overlay
    BrowserInteraction.on_run = on_run_with_overlay
    communicate.task.connect(request_cloud_overlay_sync)
    communicate.executor_paused.connect(request_cloud_overlay_sync)
