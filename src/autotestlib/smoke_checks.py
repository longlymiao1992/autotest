from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import csv
from pathlib import Path
from typing import Any

from autotestlib.android import adb
from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError, get_pose_drift_thresholds_from_preset
from autotestlib.perf_report import append_perf_hmd_pose_run
from autotestlib.android.battery import battery_change_over_seconds
from autotestlib.android.perf import collect_perfstats_series, summarize_perfstats_series
from autotestlib.android.pose import calc_pose_max_deviation, collect_pose_samples_from_logcat


def _preset_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "presets" / "device_presets.json"


def load_smoke_preset() -> dict[str, Any]:
    path = _preset_path()
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def expected_build_id_from_preset(preset: dict[str, Any]) -> str:
    ex = (preset.get("smoke_expected_build_id") or "").strip()
    if ex:
        return ex
    prog = preset.get("programmer_path") or preset.get("PROGRAMMER_PATH") or ""
    if prog:
        return Path(str(prog).strip()).name
    return ""


def get_device_build_id(*, serial: str | None = None) -> str:
    return adb.shell("getprop ro.build.display.id", serial=serial).strip()


def run_qfil_flash_subprocess(*, timeout_seconds: int = 7200) -> tuple[bool, str]:
    root = Path(__file__).resolve().parents[2]
    script = root / "qfil_automation.py"
    if not script.exists():
        return False, f"未找到 {script}"
    logs: list[str] = []
    try:
        proc = subprocess.Popen(
            [sys.executable, str(script)],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None
        deadline = time.time() + timeout_seconds
        while True:
            line = proc.stdout.readline()
            if line:
                txt = line.rstrip("\n")
                logs.append(txt)
                # 把刷机过程实时打印到当前控制台，避免“卡住无输出”错觉
                print(f"[QFIL] {txt}", flush=True)
            if proc.poll() is not None:
                break
            if time.time() >= deadline:
                try:
                    proc.kill()
                except Exception:
                    pass
                return False, f"刷机脚本超时 ({timeout_seconds}s)"
        tail = "\n".join(logs)[-3000:]
        ok = proc.returncode == 0
        return ok, f"exit={proc.returncode} tail={tail!r}"
    except Exception as e:
        return False, str(e)


_MSG_FLASH_OK = "刷机成功"
_MSG_FLASH_FAIL = "刷机失败，请确认版本是否可更新"


def _ensure_post_flash_device_ready(*, serial: str) -> tuple[bool, str]:
    """
    刷机成功并开机后，执行：
    1) 设置灭屏时间
    2) 点亮屏幕
    3) 校验灭屏时间与亮屏状态
    任一步失败都视为失败。
    """
    expect_timeout_ms = int(os.environ.get("SMOKE_POST_FLASH_TIMEOUT_MS", "1800000"))
    try:
        adb.set_screen_off_timeout_ms(expect_timeout_ms, serial=serial)
        got_raw = adb.shell("settings get system screen_off_timeout", serial=serial).strip()
        got_ms = int((got_raw or "0").strip())
    except Exception as e:
        return False, f"刷机后灭屏时间设置/校验失败: {e}"
    if got_ms != expect_timeout_ms:
        return False, f"刷机后灭屏时间校验失败: 期望{expect_timeout_ms} 实际{got_ms}"
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
        if not adb.get_screen_on_state(serial=serial):
            return False, "刷机后点亮屏幕失败: 屏幕仍未亮起"
    except Exception as e:
        return False, f"刷机后点亮屏幕失败: {e}"
    return True, "ok"


def check_step_flash_and_version(preset: dict[str, Any], *, serial: str) -> tuple[str, str]:
    """步骤1：版本校验；若与预期不一致则自动刷机后再次校验。"""
    force_flash = (os.environ.get("SMOKE_RUN_FLASH") or "").strip() in ("1", "true", "True", "yes")
    expected = expected_build_id_from_preset(preset)
    current_before = get_device_build_id(serial=serial).strip()
    need_flash = force_flash or (bool(expected) and current_before != expected.strip())

    if need_flash:
        ok, _msg = run_qfil_flash_subprocess()
        if not ok:
            return "不通过", _MSG_FLASH_FAIL
        time.sleep(5)
        try:
            serial = adb.wait_for_boot_completed(serial=serial, timeout_seconds=300)
        except Exception:
            return "不通过", _MSG_FLASH_FAIL
        ready_ok, ready_msg = _ensure_post_flash_device_ready(serial=serial)
        if not ready_ok:
            return "不通过", ready_msg
    current = get_device_build_id(serial=serial).strip()
    if not expected:
        return "通过", _MSG_FLASH_OK
    if current == expected.strip():
        return "通过", _MSG_FLASH_OK
    return "不通过", _MSG_FLASH_FAIL


def process_running(name: str, *, serial: str) -> bool:
    out = adb.shell("ps -A", serial=serial)
    return name.lower() in out.lower()


def _spatialhome_marker() -> str:
    # 按需求：默认必须完全匹配 com.yvr.spatialhome
    return (os.environ.get("SMOKE_SPATIALHOME_MARKER") or "com.yvr.spatialhome").strip()


def get_pids_by_cmdline_exact(name_exact: str, *, serial: str) -> list[int]:
    """从 ps -A 解析进程名“完全等于” name_exact 的 PID 列表（去重排序）。"""
    out = adb.shell("ps -A", serial=serial)
    exact_l = name_exact.lower()
    pids: set[int] = set()
    for line in out.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("user"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[-1].strip()
        if name.lower() != exact_l:
            continue
        try:
            pids.add(int(parts[1]))
        except ValueError:
            continue
    return sorted(pids)


def check_trackingservice(*, serial: str) -> tuple[str, str]:
    pids = adb.get_pids_by_name("trackingservice", serial=serial)
    if pids:
        return "通过", f"trackingservice的PID：{pids}"
    return "不通过", "无trackingservice进程"


def check_spatialhome(*, serial: str) -> tuple[str, str]:
    marker = _spatialhome_marker()
    pids = get_pids_by_cmdline_exact(marker, serial=serial)
    if pids:
        return "通过", f"Spatialhome的PID：{pids}"
    return "不通过", "无Spatialhome进程"


def check_wm_size(*, serial: str) -> tuple[str, str]:
    want = (os.environ.get("SMOKE_EXPECTED_WM_SIZE") or "2856x3072").strip()
    out = adb.shell("wm size", serial=serial)
    m = re.search(r"(\d+)\s*x\s*(\d+)", out.replace(" ", ""))
    if not m:
        return "不通过", f"屏幕分辨率为（无法解析）raw={out.strip()[:200]!r}"
    got = f"{m.group(1)}x{m.group(2)}"
    line = f"屏幕分辨率为{got}"
    if got == want.replace(" ", ""):
        return "通过", line
    return "不通过", line


# 来自 `dumpsys vrruntimeservice_native -d` 输出中的行，仅接受这一种形态，例如：
# PID: 3884, W:1536, H:1421, MEM:16.8 MB, Count:12, Index:47
# 不匹配 inner[1536x1421]、W=... H:...、单独出现的 W:/H: 等其它片段。
_EYEBUFFER_PID_LOG_LINE_RE = re.compile(
    r"PID\s*:\s*\d+\s*,\s*W\s*:\s*(\d+)\s*,\s*H\s*:\s*(\d+)",
    re.IGNORECASE,
)
# 期望三组 eyebuffer（与上述 log 行中的 W/H 数字对应）
_EYEBUFFER_NEED: set[tuple[int, int]] = {
    (1536, 1421),
    (1689, 1563),
    (1996, 1847),
}
_EYEBUFFER_PASS_DISPLAY = "eyebuffer为[(1536, 1421), (1689, 1563), (1996, 1847)]"


def _eyebuffer_pairs_pid_lines_only(text: str) -> set[tuple[int, int]]:
    found: set[tuple[int, int]] = set()
    for m in _EYEBUFFER_PID_LOG_LINE_RE.finditer(text):
        found.add((int(m.group(1)), int(m.group(2))))
    return found


def _eyebuffer_fetch_pairs_from_dumpsys(*, serial: str) -> set[tuple[int, int]]:
    out = adb.shell("dumpsys vrruntimeservice_native -d", serial=serial)
    return _eyebuffer_pairs_pid_lines_only(out)


def _eyebuffer_screen_off_on_then_wake(*, serial: str) -> None:
    """亮灭屏一次，并确保当前为亮屏。"""
    adb.press_sleep_key(serial=serial)
    time.sleep(1)
    time.sleep(float(os.environ.get("SMOKE_EYEBUFFER_SCREEN_OFF_SEC", "1")))
    adb.ensure_screen_on(serial=serial)
    time.sleep(float(os.environ.get("SMOKE_EYEBUFFER_AFTER_WAKE_SEC", "2")))
    if not adb.get_screen_on_state(serial=serial):
        adb.shell("input keyevent 224", serial=serial)
        time.sleep(1)


def check_eyebuffer_dumpsys(*, serial: str) -> tuple[str, str]:
    """
    从 `dumpsys vrruntimeservice_native -d` 输出中，仅匹配固定格式行：
    `PID: <pid>, W:<w>, H:<h>, ...`
    三组 (W,H) 均出现即通过。若首次未取全，则亮灭屏一次后再 dumpsys 一次。
    """
    def _eyebuffer_fail_display(found: set[tuple[int, int]]) -> str:
        pairs = sorted(found)
        return f"eyebuffer为{pairs}"

    # 先确保亮屏，减少 dumpsys 中仅出现非目标小层尺寸的概率。
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
        if not adb.get_screen_on_state(serial=serial):
            return "不通过", "eyebuffer检查前屏幕未点亮"
    except Exception as e:
        return "不通过", f"eyebuffer检查前亮屏失败: {e}"

    try:
        found1 = _eyebuffer_fetch_pairs_from_dumpsys(serial=serial)
    except Exception:
        return "不通过", "eyebuffer为[]"

    if _EYEBUFFER_NEED <= found1:
        return "通过", _EYEBUFFER_PASS_DISPLAY

    try:
        _eyebuffer_screen_off_on_then_wake(serial=serial)
    except Exception:
        return "不通过", _eyebuffer_fail_display(found1)

    try:
        if not adb.get_screen_on_state(serial=serial):
            adb.ensure_screen_on(serial=serial)
            time.sleep(1)
    except Exception:
        pass

    try:
        found2 = _eyebuffer_fetch_pairs_from_dumpsys(serial=serial)
    except Exception:
        return "不通过", _eyebuffer_fail_display(found1)

    if _EYEBUFFER_NEED <= found2:
        return "通过", _EYEBUFFER_PASS_DISPLAY
    return "不通过", _eyebuffer_fail_display(found2)


def check_vst_fps(*, serial: str) -> tuple[str, str]:
    vmin = float(os.environ.get("SMOKE_VST_FPS_MIN", "68"))
    vmax = float(os.environ.get("SMOKE_VST_FPS_MAX", "76"))
    adb.shell("logcat -c", serial=serial)
    time.sleep(int(os.environ.get("SMOKE_VST_LOG_SECONDS", "10")))
    out = adb.shell("logcat -d -s VSTDisplayManager:*", serial=serial)
    if not out.strip():
        out = adb.shell("logcat -d", serial=serial)
    nums: list[float] = []
    for m in re.finditer(r"VST\s*FPS[:\s=]+(\d+(?:\.\d+)?)", out, re.IGNORECASE):
        nums.append(float(m.group(1)))
    if not nums:
        return "不通过", "无VST FPS数据"
    last = nums[-1]
    disp = f"VST FPS为{last}"
    if vmin <= last <= vmax:
        return "通过", disp
    return "不通过", disp


def check_fancontroller_started(*, serial: str) -> tuple[str, str]:
    """
    检查 FanController 日志：
    - Set fan2 speed level to <任意数字>
    - Set fan1 speed level to <任意数字>
    任一出现即判定风扇启动成功。
    """
    sample_seconds = int(os.environ.get("SMOKE_FAN_LOG_SECONDS", "30"))
    # 不清 logcat，避免把刷机后短时间内出现的 FanController 关键日志清掉。
    out = adb.shell("logcat -d -s FanController:*", serial=serial) or ""
    if not out.strip():
        out = adb.shell("logcat -d", serial=serial) or ""
    pat = re.compile(r"Set\s+fan[12]\s+speed\s+level\s+to", re.IGNORECASE)
    hits = [ln.strip() for ln in out.splitlines() if pat.search(ln)]
    if not hits and sample_seconds > 0:
        # 若当前缓存没有，再等待一段时间补采一次。
        time.sleep(sample_seconds)
        out2 = adb.shell("logcat -d -s FanController:*", serial=serial) or ""
        if not out2.strip():
            out2 = adb.shell("logcat -d", serial=serial) or ""
        hits = [ln.strip() for ln in out2.splitlines() if pat.search(ln)]
    if hits:
        return "通过", "检测到风扇启动相关日志"
    return "不通过", "未检查到风扇启动相关日志"


_PERFSTAT_FPS_SLASH_RE = re.compile(
    r"FPS=([0-9]+(?:\.[0-9]+)?)/([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)


def _screen_keep_on_diagnosis(*, serial: str) -> tuple[bool, str]:
    """
    诊断当前是否能保持亮屏。
    返回 (可保持亮屏, 原因说明)。
    """
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
        on1 = adb.get_screen_on_state(serial=serial)
        time.sleep(2)
        on2 = adb.get_screen_on_state(serial=serial)
    except Exception as e:
        return False, f"无法检查屏幕状态: {e}"
    if not on1 or not on2:
        return False, "屏幕无法一直保持亮屏"
    return True, "屏幕可保持亮屏"


def _trim_perf_points(points: list[Any], drop_first: int) -> list[Any]:
    """去掉采样序列前若干个点（用于去掉启动初期不稳定数据）。"""
    if drop_first <= 0 or not points:
        return points
    if len(points) <= drop_first:
        return []
    return points[drop_first:]


def _trim_perf_points_fallback(points: list[Any], drop_first: int) -> tuple[list[Any], int]:
    """样本不足时自动少丢一些点，避免把仅有的有效采样全部丢掉。"""
    if not points:
        return [], 0
    if drop_first <= 0:
        return points, 0
    if len(points) > drop_first:
        return points[drop_first:], drop_first
    actual_drop = min(max(len(points) // 2, 0), max(len(points) - 1, 0))
    return points[actual_drop:], actual_drop


def _collect_perfstats_with_retries(
    *,
    serial: str,
    duration_seconds: int,
    interval_seconds: int,
    retries_when_no_data: int = 0,
) -> tuple[list[Any], str | None]:
    """
    采集 PerfStats：
    - 首次失败/无数据时先诊断亮屏状态；
    - 若可保持亮屏，再额外重试 N 次；
    - 若不可保持亮屏，直接返回屏幕原因。
    返回 (points, error_message)。
    """
    _ = retries_when_no_data  # 兼容旧调用参数：不再重试
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
        points = collect_perfstats_series(
            duration_seconds=duration_seconds,
            interval_seconds=max(1, interval_seconds),
            clear_log_before_collect=True,
            serial=serial,
        )
        if points:
            return points, None
        keep_on, reason = _screen_keep_on_diagnosis(serial=serial)
        if not keep_on:
            return [], f"{reason}（no PerfStats.cpp snapshots collected in sampling window）"
        return [], "单次采集未获取到PerfStats数据"
    except Exception as e:
        keep_on, reason = _screen_keep_on_diagnosis(serial=serial)
        if not keep_on:
            return [], f"{reason}（{e}）"
        return [], f"单次采集失败: {e}"


def _save_perf_raw_samples(
    *,
    points: list[Any],
    serial: str,
    sample_seconds: int,
    interval_seconds: int,
    drop_first: int,
) -> tuple[str, str]:
    """
    保存性能原始采样点，便于后续校验：
    - JSON: 完整字段（含 raw_line）
    - CSV : 便于表格查看
    返回 (json_path, csv_path)。
    """
    now = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    out_dir = Path(__file__).resolve().parents[2] / "results" / "smoke" / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"perf_raw_{now}.json"
    csv_path = out_dir / f"perf_raw_{now}.csv"

    rows: list[dict[str, Any]] = []
    for i, p in enumerate(points):
        rows.append(
            {
                "index": i + 1,
                "collected_at": getattr(p, "collected_at", ""),
                "fps": float(getattr(p, "fps", 0.0)),
                "cpu_percent": float(getattr(p, "cpu_percent", 0.0)),
                "gpu_percent": float(getattr(p, "gpu_percent", 0.0)),
                "free_mem_mb": float(getattr(p, "free_mem_mb", 0.0)),
                "raw_line": str(getattr(p, "raw_line", "")),
            }
        )

    payload = {
        "serial": serial,
        "sample_seconds": sample_seconds,
        "interval_seconds": interval_seconds,
        "drop_first_skipped": drop_first,
        "total_samples": len(rows),
        "saved_at": now,
        "samples": rows,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "index",
                "collected_at",
                "fps",
                "cpu_percent",
                "gpu_percent",
                "free_mem_mb",
                "raw_line",
            ],
        )
        w.writeheader()
        w.writerows(rows)

    return str(json_path), str(csv_path)


def check_refresh_rate_72hz(*, serial: str) -> tuple[str, str]:
    """
    从 PerfStats.cpp 日志解析 `FPS=72.00/72`：斜杠后为当前屏幕刷新率（Hz）。
    """
    sec = int(os.environ.get("SMOKE_REFRESH_RATE_SAMPLE_SECONDS", "5"))
    rmin = float(os.environ.get("SMOKE_REFRESH_RATE_MIN", "70"))
    rmax = float(os.environ.get("SMOKE_REFRESH_RATE_MAX", "74"))
    refresh_vals: list[float] = []
    retries = 0
    for i in range(0, retries + 1):
        try:
            adb.ensure_screen_on(serial=serial)
            time.sleep(1)
        except Exception:
            pass
        adb.shell("logcat -c", serial=serial)
        if sec > 0:
            time.sleep(sec)
        out = adb.shell("logcat -d -s PerfStats.cpp:I", serial=serial)
        refresh_vals = []
        for line in out.splitlines():
            m = _PERFSTAT_FPS_SLASH_RE.search(line)
            if m:
                refresh_vals.append(float(m.group(2)))
        if refresh_vals:
            break
        keep_on, reason = _screen_keep_on_diagnosis(serial=serial)
        if not keep_on:
            return "不通过", reason
        if i < retries:
            print(f"WARN: 刷新率第{i+1}次未采集到数据，屏幕正常，准备重试...")
    if not refresh_vals:
        return "不通过", "单次采集无屏幕刷新率数据"
    hz = refresh_vals[-1]
    disp = f"屏幕刷新率为{hz:g}Hz"
    if rmin <= hz <= rmax:
        return "通过", disp
    return "不通过", disp


def check_perf_fps_full(*, serial: str) -> tuple[str, str]:
    sec = int(os.environ.get("SMOKE_PERF_CHECK_SECONDS", "15"))
    fmin = float(os.environ.get("SMOKE_PERF_FPS_MIN", "71"))
    # 设备灭屏时可能不再输出 PerfStats，采样前先确保亮屏。
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
    except Exception as e:
        return "不通过", f"亮屏失败，无法采集性能: {e}"
    points, err = _collect_perfstats_with_retries(
        serial=serial,
        duration_seconds=sec,
        interval_seconds=1,
        retries_when_no_data=0,
    )
    if err:
        return "不通过", f"PerfStats 采集失败: {err}"
    drop_n = int(os.environ.get("SMOKE_PERF_DROP_FIRST", "10"))
    points, actual_drop = _trim_perf_points_fallback(points, drop_n)
    if not points:
        return "不通过", f"PerfStats 去掉前{drop_n}个采样点后无有效数据"
    summary = summarize_perfstats_series(points)
    lo = summary["fps"].min_value
    hi = summary["fps"].max_value
    avg = summary["fps"].avg_value
    disp = f"FPS信息 min/avg/max={lo:.2f}/{avg:.2f}/{hi:.2f}"
    if actual_drop != drop_n:
        disp += f"（样本不足，实际丢弃前{actual_drop}个点）"
    if lo >= fmin:
        return "通过", disp
    return "不通过", disp


def _settings_get(ns: str, key: str, *, serial: str) -> str:
    out = adb.shell(f"settings get {ns} {key}", serial=serial).strip()
    return "" if out == "null" else out


def check_hand_tracking_getprop(*, serial: str) -> tuple[str, str]:
    """仅记录手势开关：persist.tracking.hand.enable，未设置时按默认关（false）理解。不做通过/不通过判定。"""
    v = adb.shell("getprop persist.tracking.hand.enable", serial=serial).strip()
    if not v:
        return "记录", "关"
    vl = v.lower()
    if vl == "false":
        return "记录", "关"
    if vl in ("true", "1"):
        return "记录", "开"
    return "记录", f"未知({v})"


def check_eye_tracking_getprop(*, serial: str) -> tuple[str, str]:
    """仅记录眼动开关：persist.yvr.eyetracking（273 开 / 272 关）。不做通过/不通过判定。"""
    v = adb.shell("getprop persist.yvr.eyetracking", serial=serial).strip()
    if not v:
        return "记录", "未知(空)"
    if v == "273":
        return "记录", "开"
    if v == "272":
        return "记录", "关"
    return "记录", f"未知({v})"


def check_settings_flag(
    preset: dict[str, Any],
    preset_key: str,
    label: str,
    *,
    serial: str,
) -> tuple[str, str]:
    cfg = preset.get(preset_key)
    if not isinstance(cfg, dict):
        return "跳过", f"未在 device_presets.json 配置 {preset_key}"
    ns = str(cfg.get("namespace") or "secure").strip()
    key = str(cfg.get("key") or "").strip()
    if not key:
        return "跳过", f"{preset_key} 缺少 key"
    expected = cfg.get("expected_values") or cfg.get("expected")
    if expected is None:
        exp_one = cfg.get("expected_value")
        expected = [str(exp_one)] if exp_one is not None else []
    if isinstance(expected, (str, int, float)):
        expected = [str(expected)]
    if not isinstance(expected, list):
        return "跳过", f"{preset_key} expected_values 格式无效"
    exp_list = [str(x).strip() for x in expected]
    val = _settings_get(ns, key, serial=serial)
    if val in exp_list or any(str(e) in val for e in exp_list if e):
        return "通过", f"{label} {ns}.{key}={val!r}"
    return "不通过", f"{label} {ns}.{key}={val!r} 期望其一 {exp_list}"


def check_pose_drift_one_minute(*, serial: str) -> tuple[str, str]:
    """
    与 testcase/performance/test_performance_hmd_pose.py 相同采集与阈值逻辑；
    采样时长：优先 SMOKE_POSE_SAMPLE_SECONDS，否则 PERF_HMD_POSE_SAMPLE_SECONDS（默认 60 秒，约一分钟）。
    阈值：get_pose_drift_thresholds_from_preset + PERF_HMD_POSE_THRESHOLD_CM/DEG。
    结果同时写入 performance_result.xlsx（append_perf_hmd_pose_run）。
    """
    if "SMOKE_POSE_SAMPLE_SECONDS" in os.environ:
        sample_seconds = int(os.environ["SMOKE_POSE_SAMPLE_SECONDS"])
    else:
        sample_seconds = int(os.environ.get("PERF_HMD_POSE_SAMPLE_SECONDS", "60"))

    preset_pos, preset_rot = get_pose_drift_thresholds_from_preset()
    pos_threshold_cm = float(
        os.environ.get("PERF_HMD_POSE_THRESHOLD_CM", str(preset_pos))
    )
    rot_threshold_deg = float(
        os.environ.get("PERF_HMD_POSE_THRESHOLD_DEG", str(preset_rot))
    )

    try:
        samples = collect_pose_samples_from_logcat(
            sample_seconds=sample_seconds,
            clear_before_sample=True,
            serial=serial,
        )
    except (AdbNotFoundError, NoAndroidDeviceError) as e:
        return "跳过", str(e)
    except RuntimeError as e:
        return "跳过", str(e)

    errors: list[str] = []

    max_pos_cm = max_rot_deg = None
    if len(samples) >= 2:
        max_pos_m, max_rot_deg = calc_pose_max_deviation(samples)
        max_pos_cm = max_pos_m * 100.0
        if max_pos_cm > pos_threshold_cm:
            errors.append(
                f"position drift too large: {max_pos_cm:.3f}cm > {pos_threshold_cm:.3f}cm"
            )
        if max_rot_deg > rot_threshold_deg:
            errors.append(
                f"rotation drift too large: {max_rot_deg:.3f}deg > {rot_threshold_deg:.3f}deg"
            )
    else:
        errors.append("hmd pose samples < 2")

    passed = not errors
    summary: dict[str, Any] = {
        "sample_seconds": sample_seconds,
        "total_samples": len(samples),
        "position_delta_cm": round(max_pos_cm, 6) if max_pos_cm is not None else None,
        "rotation_delta_deg": round(max_rot_deg, 6) if max_rot_deg is not None else None,
        "pos_threshold_cm": pos_threshold_cm,
        "rot_threshold_deg": rot_threshold_deg,
        "passed": passed,
    }
    try:
        append_perf_hmd_pose_run(summary)
    except Exception:
        pass

    if len(samples) >= 2 and max_pos_cm is not None and max_rot_deg is not None:
        drift_disp = f"{max_pos_cm:.3f}cm/{max_rot_deg:.3f}度"
    else:
        drift_disp = "无法计算偏移量"
    base_msg = f"总采样数{len(samples)} 偏移量{drift_disp}"

    if errors:
        return "不通过", base_msg
    return "通过", base_msg


def check_battery_drop_one_percent(*, serial: str) -> tuple[str, str]:
    sec = int(os.environ.get("SMOKE_BATTERY_SAMPLE_SECONDS", "60"))
    max_drop = float(os.environ.get("SMOKE_BATTERY_MAX_DROP_PERCENT", "4"))
    start, end, _delta = battery_change_over_seconds(sec, serial=serial)
    drop = start - end
    window = "1分钟内" if sec == 60 else f"{sec}秒内"
    line = f"{window}电量变化从百分之{start}到百分之{end}"
    if drop <= max_drop:
        return "通过", line
    return "不通过", line


def collect_perf_one_minute(*, serial: str) -> tuple[dict[str, Any], str]:
    sec = int(os.environ.get("SMOKE_PERF_MINUTE_SECONDS", "90"))
    interval = int(os.environ.get("SMOKE_PERF_INTERVAL_SECONDS", "1"))
    target_points = int(os.environ.get("SMOKE_PERF_TARGET_POINTS", "60"))
    min_points = int(os.environ.get("SMOKE_PERF_MIN_ACCEPT_POINTS", "50"))
    # 本步骤按最新要求：固定先采90s，直接取最后60个点；不足则再采一次90s。
    drop_first = 0
    post_wake_timeout_ms = int(os.environ.get("SMOKE_POST_WAKE_TIMEOUT_MS", "1800000"))
    # 单独执行该步骤时也先亮屏，避免无 PerfStats 数据。
    try:
        adb.ensure_screen_on(serial=serial)
        time.sleep(1)
        if not adb.get_screen_on_state(serial=serial):
            return {}, "性能采集前屏幕仍未点亮"
    except Exception as e:
        return {}, f"性能采集前亮屏失败: {e}"
    try:
        points, err = _collect_perfstats_with_retries(
            serial=serial,
            duration_seconds=sec,
            interval_seconds=max(1, interval),
            retries_when_no_data=0,
        )
        if err:
            return {}, f"性能采集失败(首轮{sec}s): {err}"

        # 少于最低可接受点数时，补采一次，并与前次结果合并。
        if len(points) < min_points:
            try:
                screen_on = adb.get_screen_on_state(serial=serial)
            except Exception:
                screen_on = False
            if not screen_on:
                try:
                    adb.ensure_screen_on(serial=serial)
                    adb.set_screen_off_timeout_ms(post_wake_timeout_ms, serial=serial)
                    time.sleep(1)
                except Exception as e:
                    return {}, f"性能采集补采前亮屏/设置灭屏失败: {e}"
            points2, err = _collect_perfstats_with_retries(
                serial=serial,
                duration_seconds=sec,
                interval_seconds=max(1, interval),
                retries_when_no_data=0,
            )
            if err:
                return {}, f"性能采集失败(补采{sec}s): {err}"
            points = points + points2

        # 最终仅使用最后60个点。
        points = points[-target_points:]
        if not points:
            return {}, "1分钟性能采集失败: 有效窗口无数据"
        if len(points) < min_points:
            return {}, f"性能采集失败: 采样点不足（{len(points)}/{min_points}）"
        summary = summarize_perfstats_series(points)
    except Exception as e:
        return {}, f"1分钟性能采集失败: {e}"

    raw_json_path, raw_csv_path = _save_perf_raw_samples(
        points=points,
        serial=serial,
        sample_seconds=sec,
        interval_seconds=max(1, interval),
        drop_first=drop_first,
    )

    rec = {
        "fps_avg": summary["fps"].avg_value,
        "fps_min": summary["fps"].min_value,
        "fps_max": summary["fps"].max_value,
        "cpu_min": summary["cpu_percent"].min_value,
        "cpu_avg": summary["cpu_percent"].avg_value,
        "cpu_max": summary["cpu_percent"].max_value,
        "gpu_min": summary["gpu_percent"].min_value,
        "gpu_avg": summary["gpu_percent"].avg_value,
        "gpu_max": summary["gpu_percent"].max_value,
        "free_mem_min_mb": summary["free_mem_mb"].min_value,
        "free_mem_avg_mb": summary["free_mem_mb"].avg_value,
        "free_mem_max_mb": summary["free_mem_mb"].max_value,
        "samples": len(points),
        "drop_first_skipped": drop_first,
        "fps_series": [float(p.fps) for p in points],
        "cpu_series": [float(p.cpu_percent) for p in points],
        "gpu_series": [float(p.gpu_percent) for p in points],
        "raw_samples_json": raw_json_path,
        "raw_samples_csv": raw_csv_path,
    }
    # 复用 DoubleFrame.py 的出图思路，生成 CPU&GPU 与 FPS 两张图。
    chart_msg = ""
    try:
        import matplotlib.pyplot as plt

        now = time.strftime("%Y%m%d%H%M%S", time.localtime())
        chart_dir = Path(__file__).resolve().parents[2] / "results" / "smoke" / "charts"
        chart_dir.mkdir(parents=True, exist_ok=True)

        cpu_gpu_path = chart_dir / f"{now}_CPU_GPU.png"
        fps_path = chart_dir / f"{now}_FPS.png"

        fig, ax = plt.subplots(1, 2, figsize=(8, 4))
        time_x = [i * max(1, interval) for i in range(len(rec["cpu_series"]))]
        ax[0].plot(time_x, rec["cpu_series"])
        ax[0].set_ylabel("cpu")
        ax[0].set_xlabel("time (s)")
        ax[0].set_title(f"CPU {sec}s")
        ax[0].set_ylim(0, 1)
        ax[0].set_xlim(0, sec)
        ax[1].plot(time_x, rec["gpu_series"])
        ax[1].set_ylabel("gpu")
        ax[1].set_xlabel("time (s)")
        ax[1].set_title(f"GPU {sec}s")
        ax[1].set_ylim(0, 1)
        ax[1].set_xlim(0, sec)
        fig.tight_layout()
        fig.savefig(cpu_gpu_path)
        plt.close(fig)

        fig2 = plt.figure(figsize=(8, 4))
        plt.title(f"FPS {sec}s")
        plt.ylabel("FPS")
        plt.xlabel("time (s)")
        plt.xlim(0, sec)
        plt.ylim(20, 105)
        fps_x = [i * max(1, interval) for i in range(len(rec["fps_series"]))]
        plt.plot(fps_x, rec["fps_series"])
        fig2.tight_layout()
        fig2.savefig(fps_path)
        plt.close(fig2)

        rec["cpu_gpu_image"] = str(cpu_gpu_path)
        rec["fps_image"] = str(fps_path)
        chart_msg = f" | charts={cpu_gpu_path.name},{fps_path.name}"
    except Exception as e:
        chart_msg = f" | charts_failed={e}"

    msg = (
        "1分钟内FPS、CPU、GPU："
        f"FPS(min/avg/max)={rec['fps_min']:.2f}/{rec['fps_avg']:.2f}/{rec['fps_max']:.2f}，"
        f"CPU(min/avg/max)={rec['cpu_min']:.2f}/{rec['cpu_avg']:.2f}/{rec['cpu_max']:.2f}，"
        f"GPU(min/avg/max)={rec['gpu_min']:.2f}/{rec['gpu_avg']:.2f}/{rec['gpu_max']:.2f}"
        f"（采样窗口{sec}s，取最后{target_points}个点）"
        f" raw={Path(raw_json_path).name},{Path(raw_csv_path).name}"
        f"{chart_msg}"
    )
    return rec, msg


def check_reboot_services(*, serial: str) -> tuple[str, str]:
    adb.reboot_device(serial=serial)
    try:
        sn = adb.wait_for_boot_completed(serial=serial, timeout_seconds=300)
    except Exception:
        return "不通过", "启动失败的进程：设备未正常开机"
    time.sleep(int(os.environ.get("SMOKE_AFTER_REBOOT_WAIT", "60")))
    ts_ok = bool(adb.get_pids_by_name("trackingservice", serial=sn))
    sp_ok = process_running(_spatialhome_marker(), serial=sn)
    if ts_ok and sp_ok:
        return "通过", "启动正常"
    if not ts_ok and not sp_ok:
        return "不通过", "启动失败的进程：trackingservice、Spatialhome"
    if not ts_ok:
        return "不通过", "启动失败的进程：trackingservice"
    return "不通过", "启动失败的进程：Spatialhome"


def _snapshot_ts_sp_pids(*, serial: str) -> tuple[list[int], list[int]]:
    ts = adb.get_pids_by_name("trackingservice", serial=serial)
    sp = get_pids_by_cmdline_exact(_spatialhome_marker(), serial=serial)
    return ts, sp


def _screen_cycle_crash_processes(
    ts_b: list[int],
    sp_b: list[int],
    ts_a: list[int],
    sp_a: list[int],
) -> str:
    parts: list[str] = []
    if sorted(ts_a) != sorted(ts_b):
        parts.append("trackingservice")
    if sorted(sp_a) != sorted(sp_b):
        parts.append("Spatialhome")
    return "、".join(parts) if parts else "未知进程"


def check_screen_cycle_short(*, serial: str) -> tuple[str, str]:
    """灭屏约 5s 再亮屏；PID 集合须与灭屏前一致，否则视为崩溃重启。"""
    ts_b, sp_b = _snapshot_ts_sp_pids(serial=serial)
    if not ts_b:
        return "不通过", "崩溃的进程：trackingservice（灭屏前无进程）"
    if not sp_b:
        return "不通过", "崩溃的进程：Spatialhome（灭屏前无进程）"
    adb.press_sleep_key(serial=serial)
    time.sleep(1)
    time.sleep(int(os.environ.get("SMOKE_SCREEN_OFF_SHORT_SEC", "5")))
    adb.ensure_screen_on(serial=serial)
    time.sleep(2)
    ts_a, sp_a = _snapshot_ts_sp_pids(serial=serial)
    if not ts_a:
        return "不通过", "崩溃的进程：trackingservice（亮屏后无进程）"
    if not sp_a:
        return "不通过", "崩溃的进程：Spatialhome（亮屏后无进程）"
    if sorted(ts_a) != sorted(ts_b) or sorted(sp_a) != sorted(sp_b):
        who = _screen_cycle_crash_processes(ts_b, sp_b, ts_a, sp_a)
        return "不通过", f"崩溃的进程：{who}"
    return "通过", "无崩溃"


def check_screen_cycle_long(*, serial: str) -> tuple[str, str]:
    ts_b, sp_b = _snapshot_ts_sp_pids(serial=serial)
    if not ts_b:
        return "不通过", "崩溃的进程：trackingservice（灭屏前无进程）"
    if not sp_b:
        return "不通过", "崩溃的进程：Spatialhome（灭屏前无进程）"
    adb.press_sleep_key(serial=serial)
    time.sleep(1)
    wait_sec = int(os.environ.get("SMOKE_SCREEN_OFF_LONG_SEC", "120"))
    time.sleep(wait_sec)
    adb.ensure_screen_on(serial=serial)
    time.sleep(int(os.environ.get("SMOKE_AFTER_LONG_WAKE_WAIT", "10")))
    try:
        adb.wait_for_device_connected(serial=serial, timeout_seconds=120, poll_interval_seconds=2.0)
    except Exception:
        return "不通过", "崩溃的进程：设备连接异常"
    ts_a, sp_a = _snapshot_ts_sp_pids(serial=serial)
    if not ts_a:
        return "不通过", "崩溃的进程：trackingservice（亮屏后无进程）"
    if not sp_a:
        return "不通过", "崩溃的进程：Spatialhome（亮屏后无进程）"
    if sorted(ts_a) != sorted(ts_b) or sorted(sp_a) != sorted(sp_b):
        who = _screen_cycle_crash_processes(ts_b, sp_b, ts_a, sp_a)
        return "不通过", f"崩溃的进程：{who}"
    return "通过", "无崩溃"
