"""Cloud game settings in the application settings page."""

from qfluentwidgets import ExpandSettingCard, FluentIcon, IndicatorPosition, SwitchButton

from src.cloud.settings import HIDE_ONLY_DURING_TASK, HIDE_OVERLAY, cloud_settings
from src.gui.EndfieldEntryCards import style_expand_header
from src.gui.EndfieldPrimitives import ui_tr


class CloudSettingsCard(ExpandSettingCard):
    def __init__(self, parent=None, settings=None):
        from ok.ui.qt.tasks.LabelAndWidget import LabelAndWidget

        super().__init__(FluentIcon.SETTING, ui_tr("云游戏设置"), parent=parent)
        self.settings = settings if settings is not None else cloud_settings()

        def make_row(title, key, *, subconfig=False):
            row = LabelAndWidget(title)
            row.setParent(self.view)
            row.setProperty("subConfig", subconfig)
            row.layout.setContentsMargins(38 if subconfig else 14, 10, 14, 10)
            row.setMinimumHeight(64)
            row.switch_button = SwitchButton(parent=row, indicatorPos=IndicatorPosition.RIGHT)
            row.switch_button.setChecked(bool(self.settings.get(key, False)))
            row.add_widget(row.switch_button, stretch=0)
            self.viewLayout.addWidget(row)
            return row

        self.hide_card = make_row("隐藏云游戏悬浮球和网络延迟状态条", HIDE_OVERLAY)
        self.task_card = make_row("仅在运行任务时隐藏", HIDE_ONLY_DURING_TASK, subconfig=True)
        self.viewLayout.setContentsMargins(0, 0, 0, 0)
        self.task_card.setVisible(bool(self.settings.get(HIDE_OVERLAY, False)))
        self.hide_card.switch_button.checkedChanged.connect(self._hide_changed)
        self.task_card.switch_button.checkedChanged.connect(lambda checked: self._save(HIDE_ONLY_DURING_TASK, checked))
        style_expand_header(self)

    def _save(self, key, checked):
        self.settings[key] = bool(checked)
        from src.cloud.overlay import request_cloud_overlay_sync

        request_cloud_overlay_sync()

    def _hide_changed(self, checked):
        self._save(HIDE_OVERLAY, checked)
        self.task_card.setVisible(checked)
        self.viewLayout.invalidate()
        self.view.updateGeometry()
