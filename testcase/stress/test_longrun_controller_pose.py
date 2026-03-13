import os
import time

import pytest

from autotestlib.android import adb
from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.controller_tracking import extract_controller_pose_samples
from autotestlib.stress_report import append_longrun_controller_pose_run


@pytest.mark.stress
@pytest.mark.slow
def test_longrun_controller_pose(case_log):
    """
    长时持续采集手柄位姿。
    期间若日志出现 Pose hidden，判定手柄位姿获取失败并用例失败。
    """
    duration_seconds = int(os.environ.get("LONGRUN_CONTROLLER_POSE_DURATION_SECONDS", "600"))
    poll_interval_seconds = int(os.environ.get("LONGRUN_CONTROLLER_POSE_POLL_INTERVAL_SECONDS", "5"))
    hidden_keyword = os.environ.get("LONGRUN_CONTROLLER_POSE_HIDDEN_KEYWORD", "pose hidden").lower()

    hidden_hits: list[str] = []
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

            for line in log_text.splitlines():
                line_lower = line.lower()
                if "trackingclientcontroller" in line_lower and hidden_keyword in line_lower:
                    hidden_hits.append(line.strip())

            samples = extract_controller_pose_samples(log_text)
            total_samples += len(samples)

        passed = total_samples > 0 and not hidden_hits
        summary = {
            "duration_seconds": duration_seconds,
            "poll_interval_seconds": poll_interval_seconds,
            "round_count": round_count,
            "total_samples": total_samples,
            "hidden_hits_count": len(hidden_hits),
            "passed": passed,
        }
        report_path, report_sheet = append_longrun_controller_pose_run(summary)

        msg = (
            f"rounds={round_count}, total_samples={total_samples}, "
            f"hidden_hits={len(hidden_hits)}, duration_seconds={duration_seconds}, "
            f"poll_interval_seconds={poll_interval_seconds}, report={report_path.name}, sheet={report_sheet}"
        )
        case_log(msg)
        print(msg)

        assert total_samples > 0, "no controller pose samples collected during longrun"
        assert not hidden_hits, f"controller pose hidden detected: {hidden_hits[0]}"
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
