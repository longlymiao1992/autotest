import os

import pytest

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    get_pids_by_name,
    pick_connected_device_serial,
    reboot_device,
    wait_for_boot_completed,
)
from autotestlib.stress_report import append_trackingservice_reboot_run


@pytest.mark.stress
@pytest.mark.slow
def test_stress_trackingservice_reboot_three_times(case_log):
    """
    压力测试：设备连续重启 3 次后，trackingservice 均能正常启动。
    """
    process_name = os.environ.get("STRESS_TARGET_PROCESS", "trackingservice")
    reboot_times = int(os.environ.get("STRESS_REBOOT_TIMES", "3"))
    boot_timeout = int(os.environ.get("STRESS_BOOT_TIMEOUT_SECONDS", "240"))

    rows: list[dict[str, str | int | bool]] = []

    try:
        serial = pick_connected_device_serial()
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    for i in range(1, reboot_times + 1):
        reboot_device(serial=serial)
        serial = wait_for_boot_completed(serial=serial, timeout_seconds=boot_timeout)
        pids = get_pids_by_name(process_name, serial=serial)
        ok = len(pids) > 0
        rows.append(
            {
                "attempt": i,
                "ok": ok,
                "pid": pids[0] if pids else "",
                "message": f"{process_name} {'started' if ok else 'not started'}",
            }
        )

    report_path, sheet = append_trackingservice_reboot_run(rows)
    case_log(f"stress report={report_path.name}, sheet={sheet}, rows={rows}")

    failed_attempts = [str(r["attempt"]) for r in rows if not r["ok"]]
    assert not failed_attempts, (
        f"{process_name} not started after reboot attempts: {', '.join(failed_attempts)}"
    )

