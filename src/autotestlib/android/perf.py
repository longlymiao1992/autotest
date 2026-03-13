from __future__ import annotations

import datetime as _dt
import re
import time
from dataclasses import dataclass

from . import adb


@dataclass(frozen=True)
class PerfStatsSnapshot:
    collected_at: str
    fps: float
    free_mem_mb: float
    cpu_percent: float
    gpu_percent: float
    raw_line: str


_FPS_RE = re.compile(r"FPS=([0-9]+(?:\.[0-9]+)?)")
_FREE_RE = re.compile(r"Free=([0-9]+(?:\.[0-9]+)?)MB", re.IGNORECASE)
_CPU_RE = re.compile(r"CPU%=([0-9]+(?:\.[0-9]+)?)")
_GPU_RE = re.compile(r"GPU%=([0-9]+(?:\.[0-9]+)?)")


def _collect_perfstats_lines(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> list[str]:
    """
    Collect logcat lines for PerfStats.cpp.
    """
    if sample_seconds < 0:
        raise ValueError("sample_seconds must be >= 0")
    serial = serial or adb.pick_connected_device_serial(adb_path=adb_path)

    if clear_before_sample:
        adb.shell("logcat -c", serial=serial, adb_path=adb_path)

    if sample_seconds > 0:
        time.sleep(sample_seconds)

    out = adb.shell("logcat -d -s PerfStats.cpp:I", serial=serial, adb_path=adb_path)
    lines = [ln.strip() for ln in out.splitlines() if "PerfStats.cpp" in ln]
    if not lines:
        raise RuntimeError("no PerfStats.cpp logs found in logcat")
    return lines


def _parse_snapshot(line: str) -> PerfStatsSnapshot | None:
    fps_m = _FPS_RE.search(line)
    free_m = _FREE_RE.search(line)
    cpu_m = _CPU_RE.search(line)
    gpu_m = _GPU_RE.search(line)
    if not (fps_m and free_m and cpu_m and gpu_m):
        return None
    return PerfStatsSnapshot(
        collected_at=_dt.datetime.now().strftime("%H:%M:%S"),
        fps=float(fps_m.group(1)),
        free_mem_mb=float(free_m.group(1)),
        cpu_percent=float(cpu_m.group(1)),
        gpu_percent=float(gpu_m.group(1)),
        raw_line=line,
    )


def get_latest_perfstats_snapshot(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> PerfStatsSnapshot:
    """
    Parse latest available PerfStats.cpp line that contains FPS/Free/CPU%/GPU%.
    """
    lines = _collect_perfstats_lines(
        sample_seconds=sample_seconds,
        clear_before_sample=clear_before_sample,
        serial=serial,
        adb_path=adb_path,
    )
    for line in reversed(lines):
        snap = _parse_snapshot(line)
        if snap is not None:
            return snap
    raise RuntimeError("PerfStats.cpp log found but missing FPS/Free/CPU%/GPU% fields")


def get_fps_from_perfstats_log(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> float:
    return get_latest_perfstats_snapshot(
        sample_seconds=sample_seconds,
        clear_before_sample=clear_before_sample,
        serial=serial,
        adb_path=adb_path,
    ).fps


def get_free_memory_mb_from_perfstats_log(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> float:
    return get_latest_perfstats_snapshot(
        sample_seconds=sample_seconds,
        clear_before_sample=clear_before_sample,
        serial=serial,
        adb_path=adb_path,
    ).free_mem_mb


def get_cpu_usage_percent_from_perfstats_log(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> float:
    return get_latest_perfstats_snapshot(
        sample_seconds=sample_seconds,
        clear_before_sample=clear_before_sample,
        serial=serial,
        adb_path=adb_path,
    ).cpu_percent


def get_gpu_usage_percent_from_perfstats_log(
    *,
    sample_seconds: int = 2,
    clear_before_sample: bool = False,
    serial: str | None = None,
    adb_path: str | None = None,
) -> float:
    return get_latest_perfstats_snapshot(
        sample_seconds=sample_seconds,
        clear_before_sample=clear_before_sample,
        serial=serial,
        adb_path=adb_path,
    ).gpu_percent


@dataclass(frozen=True)
class PerfMetricStats:
    min_value: float
    max_value: float
    avg_value: float


def collect_perfstats_series(
    *,
    duration_seconds: int = 60,
    interval_seconds: int = 1,
    clear_log_before_collect: bool = True,
    serial: str | None = None,
    adb_path: str | None = None,
) -> list[PerfStatsSnapshot]:
    """
    Collect PerfStats.cpp snapshots continuously for a period of time.
    """
    if duration_seconds <= 0:
        raise ValueError("duration_seconds must be > 0")
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be > 0")

    serial = serial or adb.pick_connected_device_serial(adb_path=adb_path)
    if clear_log_before_collect:
        adb.shell("logcat -c", serial=serial, adb_path=adb_path)

    points: list[PerfStatsSnapshot] = []
    end_time = time.time() + duration_seconds

    while time.time() < end_time:
        time.sleep(interval_seconds)
        try:
            snap = get_latest_perfstats_snapshot(
                sample_seconds=0,
                clear_before_sample=False,
                serial=serial,
                adb_path=adb_path,
            )
            points.append(snap)
        except RuntimeError:
            # No new PerfStats.cpp line in this interval, keep waiting.
            continue

    if not points:
        raise RuntimeError("no PerfStats.cpp snapshots collected in sampling window")
    return points


def _stats(values: list[float]) -> PerfMetricStats:
    if not values:
        raise ValueError("values is empty")
    return PerfMetricStats(
        min_value=min(values),
        max_value=max(values),
        avg_value=sum(values) / len(values),
    )


def summarize_perfstats_series(
    points: list[PerfStatsSnapshot],
) -> dict[str, PerfMetricStats]:
    """
    Return max/min/avg for FPS, free memory, CPU%, GPU%.
    """
    if not points:
        raise ValueError("points is empty")
    return {
        "fps": _stats([p.fps for p in points]),
        "free_mem_mb": _stats([p.free_mem_mb for p in points]),
        "cpu_percent": _stats([p.cpu_percent for p in points]),
        "gpu_percent": _stats([p.gpu_percent for p in points]),
    }

