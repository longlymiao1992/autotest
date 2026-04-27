from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


class AdbNotFoundError(RuntimeError):
    pass


class NoAndroidDeviceError(RuntimeError):
    pass


@dataclass(frozen=True)
class AdbDevice:
    serial: str
    state: str
    description: str = ""


def _preset_json_path() -> Path:
    # .../src/autotestlib/android/adb.py -> project root
    root = Path(__file__).resolve().parents[3]
    return root / "data" / "presets" / "device_presets.json"


def get_device_sn_list_from_preset_json() -> list[str]:
    """
    Read SN list from data/presets/device_presets.json.
    Expected format: {"SN": ["serial1", "serial2", ...]}
    """
    path = _preset_json_path()
    if not path.exists():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(obj, dict):
        return []
    raw = obj.get("SN", [])
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def get_pose_drift_thresholds_from_preset() -> tuple[float, float]:
    """
    Read pose drift thresholds from data/presets/device_presets.json.
    Returns (pos_threshold_cm, rot_threshold_deg), default (1.0, 1.0).
    """
    path = _preset_json_path()
    if not path.exists():
        return 1.0, 1.0
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 1.0, 1.0
    if not isinstance(obj, dict):
        return 1.0, 1.0
    pos = obj.get("pose_drift_threshold_cm", 1.0)
    rot = obj.get("pose_drift_threshold_deg", 1.0)
    try:
        return float(pos), float(rot)
    except (TypeError, ValueError):
        return 1.0, 1.0


def resolve_adb_path(adb_path: str | None = None) -> str:
    candidate = adb_path or os.environ.get("ADB") or "adb"
    if os.path.isabs(candidate) and os.path.exists(candidate):
        return candidate
    found = shutil.which(candidate)
    if found:
        return found
    raise AdbNotFoundError(
        f"adb not found (tried {candidate!r}). Install Android platform-tools or set ADB env var."
    )


def _run_adb(args: list[str], *, serial: str | None = None, adb_path: str | None = None) -> str:
    adb = resolve_adb_path(adb_path)
    cmd = [adb]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    # 用二进制读取并自行宽松解码，避免 logcat 中非 GBK/UTF-8 字节导致 stdout/stderr 变为 None。
    proc = subprocess.run(cmd, capture_output=True, text=False, check=False)
    stdout = (proc.stdout or b"").decode("utf-8", errors="ignore")
    stderr = (proc.stderr or b"").decode("utf-8", errors="ignore")
    if proc.returncode != 0:
        msg = stderr or stdout or f"adb exited with code {proc.returncode}"
        raise RuntimeError(f"adb command failed: {' '.join(cmd)}\n{msg}")
    return stdout


def list_devices(*, adb_path: str | None = None) -> list[AdbDevice]:
    out = _run_adb(["devices", "-l"], adb_path=adb_path)
    devices: list[AdbDevice] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("list of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        devices.append(
            AdbDevice(
                serial=parts[0],
                state=parts[1],
                description=" ".join(parts[2:]) if len(parts) > 2 else "",
            )
        )
    return devices


def wait_for_device_connected(
    *,
    serial: str | None = None,
    adb_path: str | None = None,
    timeout_seconds: int = 60,
    poll_interval_seconds: float = 1.0,
) -> str:
    """
    Wait until a device is connected (state == 'device').
    """
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be > 0")

    serial = serial or os.environ.get("ANDROID_SERIAL")
    deadline = time.time() + timeout_seconds

    while time.time() < deadline:
        devices = list_devices(adb_path=adb_path)
        if serial:
            if any(d.serial == serial and d.state == "device" for d in devices):
                return serial
        else:
            ready = [d.serial for d in devices if d.state == "device"]
            if ready:
                return ready[0]
        time.sleep(poll_interval_seconds)

    if serial:
        raise NoAndroidDeviceError(
            f"device {serial} not connected (adb state 'device') within {timeout_seconds}s"
        )
    raise NoAndroidDeviceError(f"no connected Android device (adb state 'device') within {timeout_seconds}s")


def pick_connected_device_serial(*, adb_path: str | None = None) -> str:
    serial_env = os.environ.get("ANDROID_SERIAL")
    if serial_env:
        return wait_for_device_connected(serial=serial_env, adb_path=adb_path, timeout_seconds=60)

    ready = [d.serial for d in list_devices(adb_path=adb_path) if d.state == "device"]
    if ready:
        return ready[0]

    wait_seconds = int(os.environ.get("ADB_WAIT_FOR_DEVICE_SECONDS", "10"))
    return wait_for_device_connected(adb_path=adb_path, timeout_seconds=wait_seconds)


def resolve_target_serial(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> str:
    """
    Resolve target device SN by priority:
    1) explicit `device_sn`
    2) explicit `serial`
    3) env `ADB_DEVICE_SN`
    4) env `ANDROID_SERIAL`
    5) first SN in preset JSON `data/presets/device_presets.json` key `SN`
    6) first detected connected device
    """
    preset_sns = get_device_sn_list_from_preset_json()
    target = (
        device_sn
        or serial
        or os.environ.get("ADB_DEVICE_SN")
        or os.environ.get("ANDROID_SERIAL")
        or (preset_sns[0] if preset_sns else None)
    )
    if target:
        return wait_for_device_connected(serial=target, adb_path=adb_path, timeout_seconds=60)
    return pick_connected_device_serial(adb_path=adb_path)


def shell(
    command: str,
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> str:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    return _run_adb(["shell", command], serial=target, adb_path=adb_path)


def broadcast_action(
    action: str,
    *,
    include_stopped_packages: bool = True,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> str:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    cmd = f"am broadcast -a {action}"
    if include_stopped_packages:
        cmd += " --include-stopped-packages"
    return shell(cmd, serial=target, adb_path=adb_path)


def set_prop(
    key: str,
    value: str,
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    shell(f"setprop {key} {value}", serial=target, adb_path=adb_path)


def acquire_root_via_dev_mode(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    broadcast_action(
        "com.yvr.demo.action.dev.mode",
        include_stopped_packages=True,
        serial=target,
        adb_path=adb_path,
    )
    set_prop("service.dev.mode", "1", serial=target, adb_path=adb_path)
    time.sleep(10)
    wait_for_device_connected(serial=target, adb_path=adb_path, timeout_seconds=60)


def get_pids_by_name(
    process_name: str,
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> list[int]:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)

    # 1) pidof
    try:
        out = shell(f"pidof {process_name}", serial=target, adb_path=adb_path).strip()
        if out:
            return [int(p) for p in out.split() if p.isdigit()]
    except Exception:
        pass

    # 2) fallback parse ps -A
    out = shell("ps -A", serial=target, adb_path=adb_path)
    pids: list[int] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[-1]
        if not name.endswith(process_name):
            continue
        try:
            pids.append(int(parts[1]))
        except ValueError:
            continue
    return pids


def kill_process(
    pid: int,
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    try:
        shell(f"kill {pid}", serial=target, adb_path=adb_path)
        return
    except RuntimeError as e:
        msg = str(e).lower()
        if "not permitted" in msg:
            for cmd in [f"su -c 'kill -9 {pid}'", f"su 0 kill -9 {pid}"]:
                try:
                    shell(cmd, serial=target, adb_path=adb_path)
                    return
                except Exception:
                    pass
        raise


def reboot_device(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    _run_adb(["reboot"], serial=target, adb_path=adb_path)


def wait_for_boot_completed(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
    timeout_seconds: int = 240,
    poll_interval_seconds: float = 2.0,
) -> str:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    wait_for_device_connected(
        serial=target,
        adb_path=adb_path,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
    )

    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            state = shell("getprop sys.boot_completed", serial=target, adb_path=adb_path).strip()
            if state == "1":
                time.sleep(3)
                return target
        except Exception:
            pass
        time.sleep(poll_interval_seconds)
    raise RuntimeError(f"device {target} boot not completed within {timeout_seconds}s")


def press_power_key(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    """
    Press power key on target device (keyevent 26).
    This toggles screen state and may be remapped on some devices.
    Prefer `press_sleep_key()` / `ensure_screen_on()` for explicit off/on.
    """
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    shell("input keyevent 26", serial=target, adb_path=adb_path)


def press_sleep_key(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    """
    Put target device screen to sleep via KEYCODE_SLEEP (223).
    """
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    shell("input keyevent 223", serial=target, adb_path=adb_path)


def get_screen_on_state(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> bool:
    """
    Get screen state from `dumpsys deviceidle`.

    Returns:
    - True  -> mScreenOn=true (screen on)
    - False -> mScreenOn=false (screen off)
    """
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    out = shell("dumpsys deviceidle", serial=target, adb_path=adb_path)
    for line in out.splitlines():
        text = line.strip()
        if "mScreenOn=" not in text:
            continue
        if "mScreenOn=true" in text:
            return True
        if "mScreenOn=false" in text:
            return False
    raise RuntimeError("failed to parse mScreenOn from `dumpsys deviceidle` output")


def ensure_screen_on(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    """
    若当前为灭屏则发送 KEYCODE_WAKEUP (224) 点亮一次；已亮屏则不操作。
    使用 224 而非电源键 (26)，避免在亮屏时误触关屏。
    若无法从 dumpsys 解析亮灭屏状态，仍会尝试一次唤醒。
    """
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    try:
        if get_screen_on_state(serial=target, adb_path=adb_path):
            return
    except RuntimeError:
        pass
    shell("input keyevent 224", serial=target, adb_path=adb_path)


def set_screen_off_timeout_ms(
    ms: int,
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    """
    设置系统自动灭屏时间（毫秒），等价于 `settings put system screen_off_timeout`。
    """
    if ms <= 0:
        raise ValueError("ms must be positive")
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    shell(f"settings put system screen_off_timeout {int(ms)}", serial=target, adb_path=adb_path)


def clear_logcat(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
) -> None:
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    shell("logcat -c", serial=target, adb_path=adb_path)


def reset_test_environment(
    *,
    serial: str | None = None,
    device_sn: str | None = None,
    adb_path: str | None = None,
    require_screen_on: bool = True,
    clear_logs: bool = True,
    reboot_on_unhealthy: bool = True,
) -> str:
    """
    各测试前的轻量环境重置，尽量降低前序用例对后续用例的影响。
    """
    target = resolve_target_serial(serial=serial, device_sn=device_sn, adb_path=adb_path)
    wait_for_boot_completed(serial=target, adb_path=adb_path, timeout_seconds=240)

    def _prepare_once() -> None:
        if clear_logs:
            try:
                clear_logcat(serial=target, adb_path=adb_path)
            except Exception:
                pass
        if require_screen_on:
            ensure_screen_on(serial=target, adb_path=adb_path)
            time.sleep(1)
        shell("getprop ro.build.display.id", serial=target, adb_path=adb_path)
        shell("dumpsys deviceidle", serial=target, adb_path=adb_path)
        shell("settings get system screen_off_timeout", serial=target, adb_path=adb_path)

    try:
        _prepare_once()
    except Exception:
        if not reboot_on_unhealthy:
            raise
        reboot_device(serial=target, adb_path=adb_path)
        wait_for_boot_completed(serial=target, adb_path=adb_path, timeout_seconds=300)
        time.sleep(5)
        _prepare_once()
    return target

