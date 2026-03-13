import os

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.hand_tracking import collect_hand_fps_samples_from_logcat


@pytest.mark.functional
@pytest.mark.slow
def test_hand_tracking(case_log):
    """
    清除 log 后采集手势帧数，只要获取到任意手势帧即判定功能用例通过。
    """
    sample_seconds = int(os.environ.get("HAND_FPS_SAMPLE_SECONDS", "60"))

    try:
        samples = collect_hand_fps_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    msg = f"hand fps samples collected: {len(samples)}"
    case_log(msg)
    print(msg)

    assert samples, "no HandTrackingModule hand FPS samples found"
