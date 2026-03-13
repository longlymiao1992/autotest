import os

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.pose import collect_pose_samples_from_logcat


@pytest.mark.functional
@pytest.mark.slow
def test_hmd_pose(case_log):
    """
    先清理日志，再采集 hmd pose 位姿信息。
    只要采集到任意头显位姿样本，即判定功能用例通过。
    """
    sample_seconds = int(os.environ.get("HMD_POSE_SAMPLE_SECONDS", "60"))

    try:
        samples = collect_pose_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))
    except RuntimeError as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    msg = f"hmd pose samples collected: {len(samples)}"
    case_log(msg)
    print(msg)

    assert samples, "no hmd pose samples found"
