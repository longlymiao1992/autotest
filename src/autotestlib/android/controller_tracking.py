from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

from . import adb


@dataclass(frozen=True)
class ControllerPoseSample:
    mask: int  # 0 = left controller, 1 = right controller
    position: tuple[float, float, float]
    orientation: tuple[float, float, float, float]
    raw_line: str


_NUM = r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_CTRL_RE = re.compile(
    rf"TrackingClientController.*?mask\s+([01]).*?final_pose:\s*\(\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*\)\s*\(\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*,\s*({_NUM})\s*\)",
    re.IGNORECASE,
)


def extract_controller_pose_samples(log_text: str) -> list[ControllerPoseSample]:
    samples: list[ControllerPoseSample] = []
    for line in log_text.splitlines():
        if "TrackingClientController" not in line:
            continue
        m = _CTRL_RE.search(line)
        if not m:
            continue
        mask = int(m.group(1))
        pos = (float(m.group(2)), float(m.group(3)), float(m.group(4)))
        ori = (float(m.group(5)), float(m.group(6)), float(m.group(7)), float(m.group(8)))
        samples.append(
            ControllerPoseSample(
                mask=mask,
                position=pos,
                orientation=ori,
                raw_line=line.strip(),
            )
        )
    return samples


def collect_controller_pose_samples_from_logcat(
    *,
    sample_seconds: int = 60,
    clear_before_sample: bool = True,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> list[ControllerPoseSample]:
    if sample_seconds <= 0:
        raise ValueError("sample_seconds must be > 0")
    target = adb.resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    if clear_before_sample:
        adb.shell("logcat -c", serial=target, adb_path=adb_path)
    time.sleep(sample_seconds)
    out = adb.shell("logcat -d", serial=target, adb_path=adb_path)
    return extract_controller_pose_samples(out)


def _norm_quat(q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    n = math.sqrt(sum(x * x for x in q))
    if n == 0:
        raise ValueError("zero quaternion")
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def _quat_angle_deg(q1: tuple[float, float, float, float], q2: tuple[float, float, float, float]) -> float:
    a = _norm_quat(q1)
    b = _norm_quat(q2)
    dot = abs(sum(x * y for x, y in zip(a, b)))
    dot = max(-1.0, min(1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


def _position_delta_m(p1: tuple[float, float, float], p2: tuple[float, float, float]) -> float:
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    dz = p2[2] - p1[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def calc_controller_max_deviation(samples: list[ControllerPoseSample]) -> tuple[float, float]:
    """
    Return (max_position_delta_m, max_rotation_delta_deg) against first sample.
    """
    if len(samples) < 2:
        raise ValueError("need at least 2 samples")
    base = samples[0]
    max_pos_m = 0.0
    max_rot_deg = 0.0
    for s in samples[1:]:
        max_pos_m = max(max_pos_m, _position_delta_m(base.position, s.position))
        max_rot_deg = max(max_rot_deg, _quat_angle_deg(base.orientation, s.orientation))
    return max_pos_m, max_rot_deg

