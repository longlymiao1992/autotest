from __future__ import annotations

import re

from . import adb


_LEVEL_RE = re.compile(r"^\s*level:\s*(\d+)\s*$", re.IGNORECASE)


def get_battery_level(*, serial: str | None = None, adb_path: str | None = None) -> int:
    """
    Return Android battery level percentage (0-100) via `adb shell dumpsys battery`.
    """
    serial = serial or adb.pick_connected_device_serial(adb_path=adb_path)
    out = adb.shell("dumpsys battery", serial=serial, adb_path=adb_path)
    for line in out.splitlines():
        m = _LEVEL_RE.match(line)
        if m:
            level = int(m.group(1))
            if 0 <= level <= 100:
                return level
            raise ValueError(f"battery level out of range: {level}")
    raise RuntimeError("failed to parse battery level from `dumpsys battery` output")


def battery_change_over_seconds(
    seconds: int = 60, *, serial: str | None = None, adb_path: str | None = None
) -> tuple[int, int, int]:
    """
    Sample battery level now and after `seconds`, return (start, end, delta=end-start).
    """
    import time

    if seconds <= 0:
        raise ValueError("seconds must be > 0")
    start = get_battery_level(serial=serial, adb_path=adb_path)
    time.sleep(seconds)
    end = get_battery_level(serial=serial, adb_path=adb_path)
    return start, end, end - start

