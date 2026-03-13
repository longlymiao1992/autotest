import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError

from testcase.functional.device_perf_common import collect_common_summary


@pytest.mark.functional
@pytest.mark.slow
def test_device_cpu_usage(case_log):
    """
    走公共性能流程，校验 CPU 使用率指标。
    """
    try:
        points, summary, duration_seconds = collect_common_summary()
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"perf log cpu not supported: {e}")
        pytest.skip(str(e))

    cpu_stats = summary["cpu_percent"]
    msg = (
        f"PerfStats CPU(min/avg/max)="
        f"{cpu_stats.min_value:.2f}/{cpu_stats.avg_value:.2f}/{cpu_stats.max_value:.2f} "
        f"over {duration_seconds}s samples={len(points)}"
    )
    case_log(msg)
    print(msg)

    assert 0.0 <= cpu_stats.min_value <= 100.0
    assert 0.0 <= cpu_stats.max_value <= 100.0
