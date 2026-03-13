import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError

from testcase.functional.device_perf_common import collect_common_summary


@pytest.mark.functional
@pytest.mark.slow
def test_device_gpu_usage(case_log):
    """
    走公共性能流程，校验 GPU 使用率指标。
    """
    try:
        points, summary, duration_seconds = collect_common_summary()
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"perf log gpu not supported: {e}")
        pytest.skip(str(e))

    gpu_stats = summary["gpu_percent"]
    msg = (
        f"PerfStats GPU(min/avg/max)="
        f"{gpu_stats.min_value:.2f}/{gpu_stats.avg_value:.2f}/{gpu_stats.max_value:.2f} "
        f"over {duration_seconds}s samples={len(points)}"
    )
    case_log(msg)
    print(msg)

    assert 0.0 <= gpu_stats.min_value <= 100.0
    assert 0.0 <= gpu_stats.max_value <= 100.0
