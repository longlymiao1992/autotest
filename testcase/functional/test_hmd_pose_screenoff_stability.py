import os
import time

import pytest

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pose_drift_thresholds_from_preset,
    get_screen_on_state,
    press_power_key,
)
from autotestlib.android.pose import calc_pose_max_deviation, collect_pose_samples_from_logcat


@pytest.mark.functional
@pytest.mark.slow
def test_hmd_pose_deviation_before_after_screen_off(case_log):
    """
    判断灭屏前最后 pose 与亮屏后初始 pose 的偏移是否在允许范围内：
    - 位置偏移 > 1cm 判失败
    - 方向偏移 > 1° 判失败
    """
    pre_sample_seconds = int(os.environ.get("POSE_SCREENOFF_PRE_SAMPLE_SECONDS", "8"))
    post_sample_seconds = int(os.environ.get("POSE_SCREENOFF_POST_SAMPLE_SECONDS", "2"))
    wait_screen_off_seconds = int(os.environ.get("POSE_SCREENOFF_WAIT_OFF_SECONDS", "5"))
    wait_screen_on_seconds = int(os.environ.get("POSE_SCREENOFF_WAIT_ON_SECONDS", "10"))
    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    pos_threshold_cm = float(
        os.environ.get("POSE_SCREENOFF_POSITION_THRESHOLD_CM", str(preset_pos))
    )
    rot_threshold_deg = float(
        os.environ.get("POSE_SCREENOFF_ROTATION_THRESHOLD_DEG", str(preset_rot))
    )

    recovered_screen_on = False
    try:
        # 确保从亮屏态开始，避免状态不确定
        if not get_screen_on_state():
            press_power_key()
            time.sleep(2)
        if not get_screen_on_state():
            pytest.skip("failed to turn screen on before test")

        pre_samples = collect_pose_samples_from_logcat(
            sample_seconds=pre_sample_seconds,
            clear_before_sample=True,
        )
        if not pre_samples:
            pytest.skip("no pose samples before screen off")
        pre_last = pre_samples[-1]

        # 灭屏并等待 5 秒
        press_power_key()
        time.sleep(wait_screen_off_seconds)
        if get_screen_on_state():
            pytest.skip("screen is still on after power key press")

        # 亮屏并等待 10 秒
        press_power_key()
        time.sleep(wait_screen_on_seconds)
        if not get_screen_on_state():
            pytest.skip("screen is still off after wake operation")
        recovered_screen_on = True

        post_samples = collect_pose_samples_from_logcat(
            sample_seconds=post_sample_seconds,
            clear_before_sample=True,
        )
        if not post_samples:
            pytest.skip("no pose samples after screen on")
        post_first = post_samples[0]

        # 用“灭屏前最后一帧 vs 亮屏后第一帧”评估前后偏移
        max_pos_m, max_rot_deg = calc_pose_max_deviation([pre_last, post_first])
        max_pos_cm = max_pos_m * 100.0

        msg = (
            f"pre_samples={len(pre_samples)}, post_samples={len(post_samples)}, "
            f"position_delta={max_pos_cm:.3f}cm (threshold={pos_threshold_cm:.3f}cm), "
            f"rotation_delta={max_rot_deg:.3f}deg (threshold={rot_threshold_deg:.3f}deg)"
        )
        case_log(msg)
        print(msg)

        assert max_pos_cm <= pos_threshold_cm, (
            f"position deviation too large after screen off: {max_pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
        )
        assert max_rot_deg <= rot_threshold_deg, (
            f"rotation deviation too large after screen off: {max_rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    finally:
        # 兜底：保证结束时亮屏
        try:
            if not recovered_screen_on and not get_screen_on_state():
                press_power_key()
        except Exception:
            pass

