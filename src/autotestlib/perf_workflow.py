from __future__ import annotations

from pathlib import Path
from typing import Optional

from autotestlib.android.perf import (
    PerfMetricStats,
    PerfStatsSnapshot,
    collect_perfstats_series,
    summarize_perfstats_series,
)
from autotestlib.perf_report import append_perfstats_run


def run_perf_common_flow(
    *,
    duration_seconds: int,
    interval_seconds: int,
    clear_log_before_collect: bool = True,
    write_report: bool = False,
) -> tuple[list[PerfStatsSnapshot], dict[str, PerfMetricStats], Optional[Path], Optional[str]]:
    """
    Unified performance test flow:
    1) collect PerfStats.cpp series
    2) summarize min/max/avg
    3) optionally write report with charts
    """
    points = collect_perfstats_series(
        duration_seconds=duration_seconds,
        interval_seconds=interval_seconds,
        clear_log_before_collect=clear_log_before_collect,
    )
    summary = summarize_perfstats_series(points)

    report_path: Optional[Path] = None
    report_sheet: Optional[str] = None
    if write_report:
        report_path, report_sheet = append_perfstats_run(points, summary)

    return points, summary, report_path, report_sheet

