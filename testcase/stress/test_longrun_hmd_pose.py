import os
import time

import pytest

from autotestlib.android import adb
from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.pose import extract_pose_samples
from autotestlib.stress_report import append_longrun_hmd_pose_run


@pytest.mark.stress
@pytest.mark.slow
def test_longrun_hmd_pose(case_log):
    """
    长时持续采集头显位姿。
    若任一轮次获取不到样本，则判定失败。
    """
    duration_seconds = int(os.environ.get("LONGRUN_HMD_POSE_DURATION_SECONDS", "600"))
    poll_interval_seconds = int(os.environ.get("LONGRUN_HMD_POSE_POLL_INTERVAL_SECONDS", "5"))

    rounds_with_zero_samples = 0
    total_samples = 0
    round_count = 0

    try:
        adb.shell("logcat -c")

        end_time = time.time() + duration_seconds
        while time.time() < end_time:
            time.sleep(poll_interval_seconds)
            log_text = adb.shell("logcat -d")
            adb.shell("logcat -c")
            round_count += 1

            samples = extract_pose_samples(log_text)
            if not samples:
                rounds_with_zero_samples += 1
            total_samples += len(samples)

        passed = total_samples > 0 and rounds_with_zero_samples == 0
        summary = {
            "duration_seconds": duration_seconds,
            "poll_interval_seconds": poll_interval_seconds,
            "round_count": round_count,
            "total_samples": total_samples,
            "rounds_with_zero_samples": rounds_with_zero_samples,
            "passed": passed,
        }
        report_path, report_sheet = append_longrun_hmd_pose_run(summary)

        msg = (
            f"rounds={round_count}, total_samples={total_samples}, "
            f"rounds_with_zero_samples={rounds_with_zero_samples}, "
            f"duration_seconds={duration_seconds}, report={report_path.name}, sheet={report_sheet}"
        )
        case_log(msg)
        print(msg)

        assert total_samples > 0, "no hmd pose samples collected during longrun"
        assert rounds_with_zero_samples == 0, (
            f"hmd pose lost: {rounds_with_zero_samples} round(s) with 0 samples"
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
