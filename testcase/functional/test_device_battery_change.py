import os
import time

import pytest

from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib.android.battery import battery_change_over_seconds


@pytest.mark.functional
@pytest.mark.slow
def test_device_battery_change_in_one_minute(case_log):
    """
    获取当前连接的安卓设备电量，返回一分钟内电量变化（end-start）。

    - 默认等待 60 秒；可通过环境变量 BATTERY_SAMPLE_SECONDS 覆盖
    - 未安装 adb / 未连接设备时自动跳过
    """
    seconds = int(os.environ.get("BATTERY_SAMPLE_SECONDS", "60"))
    started = time.time()
    try:
        start, end, delta = battery_change_over_seconds(seconds=seconds)
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    duration = time.time() - started
    # 允许少量调度误差
    assert duration >= seconds - 1

    assert 0 <= start <= 100
    assert 0 <= end <= 100
    assert -100 <= delta <= 100

    # 输出变化量，便于在 CI/日志中查看
    message = f"battery start={start} end={end} delta={delta} over {seconds}s"
    case_log(message)
    print(message)
