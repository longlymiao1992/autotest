from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass

from . import adb


@dataclass(frozen=True)
class PoseSample:
    orientation: tuple[float, float, float, float]
    position: tuple[float, float, float]
    raw_line: str


_NUM = r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
_POSE_RE = re.compile(
    rf"hmd\s+pose:\(\s*({_NUM})\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*\)\(\s*({_NUM})\s+({_NUM})\s+({_NUM})\s*\)",
    re.IGNORECASE,
)


def extract_pose_samples(log_text: str) -> list[PoseSample]:
    samples: list[PoseSample] = []
    for line in log_text.splitlines():
        m = _POSE_RE.search(line)
        if not m:
            continue
        o = tuple(float(m.group(i)) for i in range(1, 5))
        p = tuple(float(m.group(i)) for i in range(5, 8))
        samples.append(PoseSample(orientation=o, position=p, raw_line=line.strip()))
    return samples


def collect_pose_samples_from_logcat(
    *,
    sample_seconds: int = 60,
    clear_before_sample: bool = True,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> list[PoseSample]:
    """
    Collect pose samples from logcat by filtering `hmd pose` lines.

    在 YVR 设备上需先执行 ``dumpsys android.yvr.trackingservice -l <N>`` 后才会输出
    可解析的 pose 日志；默认在清 logcat 与采样前执行一次。
    设置环境变量 ``SKIP_HMD_POSE_TRACKINGSERVICE_PRIME=1`` 可跳过；
    ``HMD_POSE_TRACKINGSERVICE_DUMPSYS_LINES`` 可覆盖行数（默认 8200）。
    """
    if sample_seconds <= 0:
        raise ValueError("sample_seconds must be > 0")

    target = adb.resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    skip_prime = os.environ.get("SKIP_HMD_POSE_TRACKINGSERVICE_PRIME", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if not skip_prime:
        n_lines = (os.environ.get("HMD_POSE_TRACKINGSERVICE_DUMPSYS_LINES") or "8200").strip()
        adb.shell(
            f"dumpsys android.yvr.trackingservice -l {n_lines}",
            serial=target,
            adb_path=adb_path,
        )
    if clear_before_sample:
        adb.shell("logcat -c", serial=target, adb_path=adb_path)

    time.sleep(sample_seconds)
    out = adb.shell("logcat -d", serial=target, adb_path=adb_path)
    return extract_pose_samples(out)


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


def calc_pose_max_deviation(
    samples: list[PoseSample],
) -> tuple[float, float]:
    """
    Return (max_position_delta_m, max_orientation_delta_deg), against first sample.
    """
    if len(samples) < 2:
        raise ValueError("need at least 2 pose samples")

    base = samples[0]
    max_pos_m = 0.0
    max_rot_deg = 0.0
    for s in samples[1:]:
        max_pos_m = max(max_pos_m, _position_delta_m(base.position, s.position))
        max_rot_deg = max(max_rot_deg, _quat_angle_deg(base.orientation, s.orientation))
    return max_pos_m, max_rot_deg

