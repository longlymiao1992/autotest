import os
import time

import pytest

from autotestlib.android import adb
from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pids_by_name,
    get_pose_drift_thresholds_from_preset,
)
from autotestlib.android.pose import calc_pose_max_deviation, collect_pose_samples_from_logcat
from autotestlib.stress_report import append_longrun_tracking_stability_run


def _fmt_pose(sample) -> str:
    o = sample.orientation
    p = sample.position
    return f"orientation=({o[0]:.6f} {o[1]:.6f} {o[2]:.6f} {o[3]:.6f}), position=({p[0]:.6f} {p[1]:.6f} {p[2]:.6f})"


@pytest.mark.stress
@pytest.mark.slow
def test_longrun_tracking_stability(case_log):
    """
    长时间运行稳定性：
    - 监控日志是否出现 `VrGuardianService: tracking loss`
    - 监控 trackingservice 进程是否崩溃/重启
    - 记录开始和结束 pose，并判断是否有严重漂移
    """
    duration_seconds = int(os.environ.get("LONGRUN_DURATION_SECONDS", "600"))
    poll_interval_seconds = int(os.environ.get("LONGRUN_POLL_INTERVAL_SECONDS", "5"))
    process_name = os.environ.get("LONGRUN_TARGET_PROCESS", "trackingservice")
    loss_keyword = "VrGuardianService: tracking loss"

    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    severe_pos_cm = float(
        os.environ.get("LONGRUN_SEVERE_POSITION_CM", str(preset_pos))
    )
    severe_rot_deg = float(
        os.environ.get("LONGRUN_SEVERE_ROTATION_DEG", str(preset_rot))
    )

    try:
        start_samples = collect_pose_samples_from_logcat(sample_seconds=3, clear_before_sample=True)
        if not start_samples:
            pytest.skip("no pose samples at start")
        start_pose = start_samples[-1]

        pids = get_pids_by_name(process_name)
        if not pids:
            pytest.skip(f"{process_name} not running at start")
        start_pid = pids[0]

        # 清日志后开始监控窗口
        adb.shell("logcat -c")
        tracking_loss_found = False
        process_crashed = False
        current_pid = start_pid

        end_time = time.time() + duration_seconds
        while time.time() < end_time:
            time.sleep(poll_interval_seconds)

            # 1) 监控 tracking loss 关键字
            logs = adb.shell("logcat -d")
            if loss_keyword in logs:
                tracking_loss_found = True
            adb.shell("logcat -c")

            # 2) 监控进程是否崩溃（消失或 PID 变化）
            now_pids = get_pids_by_name(process_name)
            if not now_pids:
                process_crashed = True
                break
            if current_pid not in now_pids:
                process_crashed = True
                current_pid = now_pids[0]
                break

        end_samples = collect_pose_samples_from_logcat(sample_seconds=3, clear_before_sample=True)
        if not end_samples:
            pytest.skip("no pose samples at end")
        end_pose = end_samples[0]

        pos_m, rot_deg = calc_pose_max_deviation([start_pose, end_pose])
        pos_cm = pos_m * 100.0
        severe_drift = pos_cm > severe_pos_cm or rot_deg > severe_rot_deg

        summary = {
            "process_name": process_name,
            "duration_seconds": duration_seconds,
            "poll_interval_seconds": poll_interval_seconds,
            "start_pid": start_pid,
            "end_pid": current_pid,
            "tracking_loss_found": tracking_loss_found,
            "process_crashed": process_crashed,
            "start_pose": _fmt_pose(start_pose),
            "end_pose": _fmt_pose(end_pose),
            "position_delta_cm": round(pos_cm, 6),
            "rotation_delta_deg": round(rot_deg, 6),
            "severe_drift": severe_drift,
            "position_severe_threshold_cm": severe_pos_cm,
            "rotation_severe_threshold_deg": severe_rot_deg,
        }

        report_path, sheet = append_longrun_tracking_stability_run(summary)
        msg = (
            f"tracking_loss_found={tracking_loss_found}, process_crashed={process_crashed}, "
            f"position_delta_cm={pos_cm:.3f}, rotation_delta_deg={rot_deg:.3f}, "
            f"severe_drift={severe_drift}, report={report_path.name}, sheet={sheet}"
        )
        case_log(msg)
        print(msg)

        assert not tracking_loss_found, "tracking loss detected in logs"
        assert not process_crashed, f"{process_name} crashed/restarted during monitoring"
        assert not severe_drift, (
            f"severe drift detected: pos={pos_cm:.3f}cm (>{severe_pos_cm:.3f}) "
            f"or rot={rot_deg:.3f}deg (>{severe_rot_deg:.3f})"
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

