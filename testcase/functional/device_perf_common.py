"""设备性能用例公共逻辑。"""
import os

from autotestlib.perf_workflow import run_perf_common_flow


def collect_common_summary():
    duration_seconds = int(os.environ.get("PERF_COMMON_DURATION_SECONDS", "10"))
    interval_seconds = int(os.environ.get("PERF_COMMON_INTERVAL_SECONDS", "1"))
    points, summary, _, _ = run_perf_common_flow(
        duration_seconds=duration_seconds,
        interval_seconds=interval_seconds,
        clear_log_before_collect=True,
        write_report=False,
    )
    return points, summary, duration_seconds
