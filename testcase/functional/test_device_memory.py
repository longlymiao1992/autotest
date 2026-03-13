import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError

from testcase.functional.device_perf_common import collect_common_summary


@pytest.mark.functional
@pytest.mark.slow
def test_device_memory_status(case_log):
    """
    走公共性能流程，校验剩余内存指标。
    """
    try:
        points, summary, duration_seconds = collect_common_summary()
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"perf log memory not supported: {e}")
        pytest.skip(str(e))

    mem_stats = summary["free_mem_mb"]
    msg = (
        f"PerfStats FreeMB(min/avg/max)="
        f"{mem_stats.min_value:.1f}/{mem_stats.avg_value:.1f}/{mem_stats.max_value:.1f} "
        f"over {duration_seconds}s samples={len(points)}"
    )
    case_log(msg)
    print(msg)

    assert mem_stats.min_value > 0
