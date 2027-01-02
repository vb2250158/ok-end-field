"""Application-wide cloud browser preferences."""

from functools import lru_cache

from ok import Config

HIDE_OVERLAY = "hide_overlay"
HIDE_ONLY_DURING_TASK = "hide_only_during_task"


@lru_cache(maxsize=1)
def cloud_settings():
    # Share the same object with the resolution settings so either change
    # preserves the other values in Cloud Browser.json.
    return Config(
        "Cloud Browser",
        {
            "resolution": "1920x1080",
            HIDE_OVERLAY: False,
            HIDE_ONLY_DURING_TASK: False,
        },
    )
