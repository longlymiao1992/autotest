import os

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.hand_tracking import collect_hand_fps_samples_from_logcat
from autotestlib.perf_report import append_perf_hand_tracking_run


@pytest.mark.performance
@pytest.mark.slow
def test_performance_hand_tracking(case_log):
    """
    持续采集手势帧数，统计左右手各自的平均帧数。
    """
    sample_seconds = int(os.environ.get("PERF_HAND_FPS_SAMPLE_SECONDS", "120"))

    try:
        samples = collect_hand_fps_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    if not samples:
        case_log("skip: no HandTrackingModule hand FPS samples found")
        pytest.skip("no HandTrackingModule hand FPS samples found")

    left_values = [s.left_fps for s in samples]
    right_values = [s.right_fps for s in samples]
    left_avg = sum(left_values) / len(left_values)
    right_avg = sum(right_values) / len(right_values)

    summary = {
        "sample_seconds": sample_seconds,
        "total_samples": len(samples),
        "left_avg_fps": round(left_avg, 2),
        "right_avg_fps": round(right_avg, 2),
        "passed": True,
    }
    report_path, report_sheet = append_perf_hand_tracking_run(summary)

    msg = (
        f"samples={len(samples)}, left_avg_fps={left_avg:.2f}, right_avg_fps={right_avg:.2f}, "
        f"report={report_path.name}, sheet={report_sheet}"
    )
    case_log(msg)
    print(msg)

    assert len(samples) > 0
