from __future__ import annotations

import datetime as _dt
import os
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
_LOG_TS_RE = re.compile(r"^(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})")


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
        # 部分固件日志级别不是 I，或 tag 略有差异；拉取尾部再筛一遍。
        tail_n = int(os.environ.get("AUTOTEST_PERFSTATS_LOGCAT_TAIL", "8000"))
        tail_n = max(500, min(tail_n, 50000))
        out2 = adb.shell(f"logcat -d -t {tail_n}", serial=serial, adb_path=adb_path)
        lines = [
            ln.strip()
            for ln in out2.splitlines()
            if "PerfStats" in ln and "FPS=" in ln and "CPU%=" in ln
        ]
    if not lines:
        raise RuntimeError("no PerfStats.cpp logs found in logcat")
    return lines


def _extract_log_timestamp(line: str) -> str:
    m = _LOG_TS_RE.search(line.strip())
    if not m:
        return ""
    return m.group(1)


def _parse_snapshot(line: str) -> PerfStatsSnapshot | None:
    fps_m = _FPS_RE.search(line)
    free_m = _FREE_RE.search(line)
    cpu_m = _CPU_RE.search(line)
    gpu_m = _GPU_RE.search(line)
    if not (fps_m and free_m and cpu_m and gpu_m):
        return None
    ts = _extract_log_timestamp(line) or _dt.datetime.now().strftime("%H:%M:%S")
    return PerfStatsSnapshot(
        collected_at=ts,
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
    在指定时间窗口内采集日志，结束后一次性抓取 PerfStats 日志并解析。
    解析后按日志时间戳去重（同时间戳只保留一条）。
    若去重后样本相对原始样本骤减，视为日志抓取异常，交由上层重试。
    """
    if duration_seconds <= 0:
        raise ValueError("duration_seconds must be > 0")
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be > 0")

    serial = serial or adb.pick_connected_device_serial(adb_path=adb_path)
    if clear_log_before_collect:
        adb.shell("logcat -c", serial=serial, adb_path=adb_path)

    # 仅在开始前做一次亮屏确认：若此时仍灭屏，直接视为用例失败。
    adb.ensure_screen_on(serial=serial, adb_path=adb_path)
    try:
        if not adb.get_screen_on_state(serial=serial, adb_path=adb_path):
            raise RuntimeError("screen is off before perf collection starts")
    except Exception as e:
        raise RuntimeError(f"screen state check failed before collection: {e}")

    # 按时间窗口采集：期间不做额外保亮屏，依赖会话层已设置的灭屏超时策略。
    time.sleep(duration_seconds)

    lines = _collect_perfstats_lines(
        sample_seconds=0,
        clear_before_sample=False,
        serial=serial,
        adb_path=adb_path,
    )
    raw_points: list[PerfStatsSnapshot] = []
    for line in lines:
        snap = _parse_snapshot(line)
        if snap is not None:
            raw_points.append(snap)
    if not raw_points:
        raise RuntimeError("no parsed PerfStats snapshots in collected log window")

    points: list[PerfStatsSnapshot] = []
    seen_ts: set[str] = set()
    for snap in raw_points:
        ts_key = _extract_log_timestamp(snap.raw_line) or snap.collected_at or snap.raw_line
        if ts_key in seen_ts:
            continue
        seen_ts.add(ts_key)
        points.append(snap)

    min_ratio = float(os.environ.get("AUTOTEST_PERF_DEDUP_MIN_RATIO", "0.35"))
    min_ratio = max(0.05, min(min_ratio, 1.0))
    if len(raw_points) >= 20 and len(points) < int(len(raw_points) * min_ratio):
        raise RuntimeError(
            f"perf log dedup dropped too many points ({len(raw_points)} -> {len(points)})"
        )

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

