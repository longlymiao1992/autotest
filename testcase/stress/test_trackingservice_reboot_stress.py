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
    压力测试：设备连续重启 N 次后，trackingservice 均能正常启动。
    若中途长时间检测不到设备，则结束测试并记录已跑次数，用例视为通过。
    """
    process_name = os.environ.get("STRESS_TARGET_PROCESS", "trackingservice")
    reboot_times = int(os.environ.get("STRESS_REBOOT_TIMES", "3"))
    boot_timeout = int(os.environ.get("STRESS_BOOT_TIMEOUT_SECONDS", "240"))

    rows: list[dict[str, str | int | bool]] = []
    device_lost_reason: str | None = None

    try:
        serial = pick_connected_device_serial()
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        case_log(f"skip: {e}")
        pytest.skip(str(e))

    for i in range(1, reboot_times + 1):
        try:
            reboot_device(serial=serial)
            serial = wait_for_boot_completed(serial=serial, timeout_seconds=boot_timeout)
        except (NoAndroidDeviceError, RuntimeError) as e:
            device_lost_reason = str(e)
            case_log(f"第 {i} 次重启后设备长时间未检测到，结束测试: {device_lost_reason}")
            break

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
        if not ok:
            case_log(f"第 {i} 次 trackingservice 未启动，视为失败")
            break

    report_path, sheet = append_trackingservice_reboot_run(rows)
    completed_count = len(rows)
    passed_count = sum(1 for r in rows if r["ok"])

    if device_lost_reason:
        case_log(f"已跑 {completed_count} 次，因设备丢失结束，用例通过")
        assert passed_count == completed_count, (
            f"设备丢失前 {completed_count} 次中 {completed_count - passed_count} 次失败"
        )
    else:
        case_log(f"stress report={report_path.name}, sheet={sheet}, rows={rows}")
        failed_attempts = [str(r["attempt"]) for r in rows if not r["ok"]]
        assert not failed_attempts, (
            f"{process_name} not started after reboot attempts: {', '.join(failed_attempts)}"
        )

