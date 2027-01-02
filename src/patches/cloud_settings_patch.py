"""Add cloud settings to the system settings page."""

from functools import wraps
from pathlib import Path


def install_cloud_settings():
    from ok.ui.qt.settings.SettingTab import SettingTab

    original = SettingTab.add_global_config
    if getattr(original, "_ef_cloud_settings", False):
        return

    @wraps(original)
    def add_global_config(self, *args, **kwargs):
        from src.core.email_config import EMAIL_CONFIG_NAME
        from src.gui.CloudSettings import CloudSettingsCard

        group = self.basic_group
        add_card = group.addSettingCard
        added = False

        def add_with_cloud(card):
            nonlocal added
            config_file = getattr(getattr(card, "config", None), "config_file", "")
            if not added and config_file and Path(config_file).stem == EMAIL_CONFIG_NAME:
                self.cloud_settings_card = CloudSettingsCard(group)
                add_card(self.cloud_settings_card)
                added = True
            add_card(card)

        # The framework adds cards through this group in display order.
        group.addSettingCard = add_with_cloud
        try:
            result = original(self, *args, **kwargs)
        finally:
            del group.addSettingCard
        if not added:
            self.cloud_settings_card = CloudSettingsCard(group)
            add_card(self.cloud_settings_card)
        return result

    add_global_config._ef_cloud_settings = True
    SettingTab.add_global_config = add_global_config
