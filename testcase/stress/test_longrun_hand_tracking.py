import os
import time

import pytest

from autotestlib.android import adb
from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.hand_tracking import extract_hand_fps_samples
from autotestlib.stress_report import append_longrun_hand_tracking_run


@pytest.mark.stress
@pytest.mark.slow
def test_longrun_hand_tracking(case_log):
    """
    长时持续采集手势帧数。
    若任一轮次获取不到样本，或任一样本出现左右手帧数为 0，则判定失败。
    """
    duration_seconds = int(os.environ.get("LONGRUN_HAND_FPS_DURATION_SECONDS", "600"))
    poll_interval_seconds = int(os.environ.get("LONGRUN_HAND_FPS_POLL_INTERVAL_SECONDS", "5"))

    rounds_with_zero_samples = 0
    samples_with_zero_fps = 0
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

            samples = extract_hand_fps_samples(log_text)
            if not samples:
                rounds_with_zero_samples += 1
            total_samples += len(samples)

            for s in samples:
                if s.left_fps == 0 or s.right_fps == 0:
                    samples_with_zero_fps += 1

        passed = total_samples > 0 and rounds_with_zero_samples == 0 and samples_with_zero_fps == 0
        summary = {
            "duration_seconds": duration_seconds,
            "poll_interval_seconds": poll_interval_seconds,
            "round_count": round_count,
            "total_samples": total_samples,
            "rounds_with_zero_samples": rounds_with_zero_samples,
            "samples_with_zero_fps": samples_with_zero_fps,
            "passed": passed,
        }
        report_path, report_sheet = append_longrun_hand_tracking_run(summary)

        msg = (
            f"rounds={round_count}, total_samples={total_samples}, "
            f"rounds_with_zero_samples={rounds_with_zero_samples}, samples_with_zero_fps={samples_with_zero_fps}, "
            f"duration_seconds={duration_seconds}, report={report_path.name}, sheet={report_sheet}"
        )
        case_log(msg)
        print(msg)

        assert total_samples > 0, "no hand FPS samples collected during longrun"
        assert rounds_with_zero_samples == 0, (
            f"hand tracking lost: {rounds_with_zero_samples} round(s) with 0 samples"
        )
        assert samples_with_zero_fps == 0, (
            f"hand tracking lost: {samples_with_zero_fps} sample(s) with left/right FPS=0"
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
