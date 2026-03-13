import os

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.perf_workflow import run_perf_common_flow


@pytest.mark.performance
@pytest.mark.slow
def test_performance_metrics_trend_one_minute(case_log):
    """
    记录一分钟性能变化（FPS / FreeMem / CPU% / GPU%），
    输出最大值、最小值、平均值，并写入性能结果表及折线图。
    """
    duration_seconds = int(os.environ.get("PERF_TREND_DURATION_SECONDS", "60"))
    interval_seconds = int(os.environ.get("PERF_TREND_INTERVAL_SECONDS", "1"))
    clear_log = os.environ.get("PERF_TREND_CLEAR_LOG", "1") == "1"

    try:
        points, summary, report_path, report_sheet = run_perf_common_flow(
            duration_seconds=duration_seconds,
            interval_seconds=interval_seconds,
            clear_log_before_collect=clear_log,
            write_report=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    msg = (
        f"samples={len(points)}, "
        f"fps[min/avg/max]={summary['fps'].min_value:.2f}/{summary['fps'].avg_value:.2f}/{summary['fps'].max_value:.2f}, "
        f"freeMB[min/avg/max]={summary['free_mem_mb'].min_value:.1f}/{summary['free_mem_mb'].avg_value:.1f}/{summary['free_mem_mb'].max_value:.1f}, "
        f"cpu[min/avg/max]={summary['cpu_percent'].min_value:.2f}/{summary['cpu_percent'].avg_value:.2f}/{summary['cpu_percent'].max_value:.2f}, "
        f"gpu[min/avg/max]={summary['gpu_percent'].min_value:.2f}/{summary['gpu_percent'].avg_value:.2f}/{summary['gpu_percent'].max_value:.2f}, "
        f"report={report_path.name if report_path else 'N/A'}, sheet={report_sheet or 'N/A'}"
    )
    case_log(msg)
    print(msg)

    assert len(points) > 0
    assert summary["fps"].min_value >= 0
    assert summary["free_mem_mb"].min_value > 0
    assert 0 <= summary["cpu_percent"].min_value <= 100
    assert 0 <= summary["gpu_percent"].min_value <= 100

