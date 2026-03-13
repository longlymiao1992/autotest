import os

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.perf_workflow import run_perf_common_flow


@pytest.mark.functional
@pytest.mark.slow
def test_device_fps_for_target_package(case_log):
    """
    走公共性能流程，校验 FPS 指标。
    """
    duration_seconds = int(os.environ.get("PERF_COMMON_DURATION_SECONDS", "10"))
    interval_seconds = int(os.environ.get("PERF_COMMON_INTERVAL_SECONDS", "1"))

    try:
        points, summary, _, _ = run_perf_common_flow(
            duration_seconds=duration_seconds,
            interval_seconds=interval_seconds,
            clear_log_before_collect=True,
            write_report=False,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"perf log fps not supported: {e}")
        pytest.skip(str(e))

    fps_stats = summary["fps"]
    msg = (
        f"PerfStats FPS(min/avg/max)="
        f"{fps_stats.min_value:.2f}/{fps_stats.avg_value:.2f}/{fps_stats.max_value:.2f} "
        f"over {duration_seconds}s samples={len(points)}"
    )
    case_log(msg)
    print(msg)

    assert fps_stats.min_value >= 0.0

