import os
import time

import pytest

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    acquire_root_via_dev_mode,
    get_pids_by_name,
    kill_process,
)


PROCESS_NAME = "trackingservice"


@pytest.mark.functional
@pytest.mark.slow
def test_trackingservice_restart_after_kill(case_log):
    """
    杀掉当前连接安卓设备上的 trackingservice 进程，
    30 秒后检查该进程是否重新启动：

    - 未重启：测试失败
    - 已重启：测试通过

    会在日志中打印前后进程 PID。
    """
    wait_seconds = int(os.environ.get("TRACKINGSERVICE_WAIT_SECONDS", "30"))

    try:
        acquire_root_via_dev_mode()
        before_pids = get_pids_by_name(PROCESS_NAME)
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        pytest.skip(str(e))

    if not before_pids:
        pytest.skip(f"{PROCESS_NAME} is not running on device")

    pid_to_kill = before_pids[0]
    try:
        kill_process(pid_to_kill)
    except RuntimeError as e:
        pytest.skip(f"cannot kill {PROCESS_NAME}: {e}")

    time.sleep(wait_seconds)

    after_pids = get_pids_by_name(PROCESS_NAME)

    message = (
        f"{PROCESS_NAME} before_pids={before_pids}, "
        f"killed_pid={pid_to_kill}, after_pids={after_pids}"
    )
    case_log(message)
    print(message)

    assert after_pids, f"{PROCESS_NAME} did not restart within {wait_seconds}s"
    assert pid_to_kill not in after_pids, (
        f"{PROCESS_NAME} PID did not change after kill within {wait_seconds}s; "
        f"killed_pid={pid_to_kill}, after_pids={after_pids}"
    )
