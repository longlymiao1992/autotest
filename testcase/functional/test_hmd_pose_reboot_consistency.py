import os
import time

import pytest

from autotestlib.android import adb as adb_utils
from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pose_drift_thresholds_from_preset,
    pick_connected_device_serial,
    reboot_device,
    wait_for_boot_completed,
)
from autotestlib.android.pose import calc_pose_max_deviation, collect_pose_samples_from_logcat


def _fmt_pose(sample) -> str:
    o = sample.orientation
    p = sample.position
    return (
        f"orientation=({o[0]:.6f} {o[1]:.6f} {o[2]:.6f} {o[3]:.6f}), "
        f"position=({p[0]:.6f} {p[1]:.6f} {p[2]:.6f})"
    )


@pytest.mark.functional
@pytest.mark.slow
def test_hmd_pose_error_between_two_reboots(case_log):
    """
    检查重启前后 pose 信息误差：
    1) 重启设备，等待设备 1 分钟，获取当前 pose
    2) 再次重启设备，等待设备 1 分钟，获取当前 pose
    3) 对比两次 pose 误差
    """
    wait_after_reboot_seconds = int(os.environ.get("POSE_REBOOT_WAIT_SECONDS", "60"))
    pose_sample_seconds = int(os.environ.get("POSE_REBOOT_SAMPLE_SECONDS", "3"))
    boot_timeout_seconds = int(os.environ.get("POSE_REBOOT_BOOT_TIMEOUT_SECONDS", "300"))
    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    pos_threshold_cm = float(
        os.environ.get("POSE_REBOOT_POSITION_THRESHOLD_CM", str(preset_pos))
    )
    rot_threshold_deg = float(
        os.environ.get("POSE_REBOOT_ROTATION_THRESHOLD_DEG", str(preset_rot))
    )

    try:
        serial = pick_connected_device_serial()

        # 第一次重启 -> 等待 1 分钟 -> 取 pose
        reboot_device(serial=serial)
        wait_for_boot_completed(serial=serial, timeout_seconds=boot_timeout_seconds)
        time.sleep(wait_after_reboot_seconds)
        adb_utils.shell("dumpsys android.yvr.trackingservice -l 8200", serial=serial)
        pose1_samples = collect_pose_samples_from_logcat(
            sample_seconds=pose_sample_seconds,
            clear_before_sample=True,
            serial=serial,
        )
        if not pose1_samples:
            pytest.skip("no pose samples after first reboot")
        pose1 = pose1_samples[-1]

        # 第二次重启 -> 等待 1 分钟 -> 取 pose
        reboot_device(serial=serial)
        wait_for_boot_completed(serial=serial, timeout_seconds=boot_timeout_seconds)
        time.sleep(wait_after_reboot_seconds)
        adb_utils.shell("dumpsys android.yvr.trackingservice -l 8200", serial=serial)
        pose2_samples = collect_pose_samples_from_logcat(
            sample_seconds=pose_sample_seconds,
            clear_before_sample=True,
            serial=serial,
        )
        if not pose2_samples:
            pytest.skip("no pose samples after second reboot")
        pose2 = pose2_samples[-1]

        pos_m, rot_deg = calc_pose_max_deviation([pose1, pose2])
        pos_cm = pos_m * 100.0

        msg = (
            f"pose1={_fmt_pose(pose1)} | pose2={_fmt_pose(pose2)} | "
            f"position_delta={pos_cm:.3f}cm (threshold={pos_threshold_cm:.3f}cm), "
            f"rotation_delta={rot_deg:.3f}deg (threshold={rot_threshold_deg:.3f}deg)"
        )
        case_log(msg)
        print(msg)

        assert pos_cm <= pos_threshold_cm, (
            f"position error too large between two reboots: {pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
        )
        assert rot_deg <= rot_threshold_deg, (
            f"rotation error too large between two reboots: {rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

