from __future__ import annotations

import re
import time
from dataclasses import dataclass

from . import adb


@dataclass(frozen=True)
class HandFpsSample:
    left_fps: int
    right_fps: int
    raw_line: str


_HAND_FPS_RE = re.compile(r"hand\s*FPS:\(\s*(\d+)\s*:\s*(\d+)\s*\)", re.IGNORECASE)


def extract_hand_fps_samples(log_text: str) -> list[HandFpsSample]:
    samples: list[HandFpsSample] = []
    for line in log_text.splitlines():
        if "HandTrackingModule" not in line:
            continue
        m = _HAND_FPS_RE.search(line)
        if not m:
            continue
        samples.append(
            HandFpsSample(
                left_fps=int(m.group(1)),
                right_fps=int(m.group(2)),
                raw_line=line.strip(),
            )
        )
    return samples


def collect_hand_fps_samples_from_logcat(
    *,
    sample_seconds: int = 60,
    clear_before_sample: bool = True,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> list[HandFpsSample]:
    """
    Collect `HandTrackingModule` hand FPS samples from logcat.
    """
    if sample_seconds <= 0:
        raise ValueError("sample_seconds must be > 0")
    target = adb.resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    if clear_before_sample:
        adb.shell("logcat -c", serial=target, adb_path=adb_path)
    time.sleep(sample_seconds)
    out = adb.shell("logcat -d", serial=target, adb_path=adb_path)
    return extract_hand_fps_samples(out)

