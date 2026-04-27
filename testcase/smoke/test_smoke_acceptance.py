"""
冒烟验收（16 步）：结果写入 results/smoke/smoke_result.xlsx，本次性能记录写入 results/smoke/smoke_perf_record.json。
邮件：配置 SMOKE_SMTP_HOST、SMOKE_EMAIL_TO 等后自动发送（见 smoke_report._smtp_config）。

刷机：默认不执行；设置环境变量 SMOKE_RUN_FLASH=1 时才会调用 qfil_automation.py（耗时长）。
手势/眼动：仅「记录」当前 getprop 状态（手势属性空则按默认关）；不参与通过/不通过统计。
eyebuffer：dumpsys vrruntimeservice_native -d。
重启后等待：默认 60s（SMOKE_AFTER_REBOOT_WAIT）。
短/长灭屏：亮屏后 trackingservice 与 spatialhome 的 PID 集合须与灭屏前一致，否则判不通过。
"""

from __future__ import annotations

from datetime import datetime

import pytest

from autotestlib.android import adb
from autotestlib.android.adb import AdbNotFoundError, NoAndroidDeviceError
from autotestlib import smoke_checks as sc
from autotestlib.smoke_report import (
    append_smoke_rows,
    build_smoke_email_brief_html,
    build_embedded_smoke_html,
    refresh_smoke_html_report,
    save_smoke_perf_record,
    send_smoke_report_email,
    smoke_result_email_recipients,
)


def _safe_append_row(rows: list[tuple[str, str, str]], title: str, fn) -> None:
    print(f"[SMOKE] 开始: {title}", flush=True)
    try:
        outcome, data = fn()
        rows.append((title, outcome, data))
        print(f"[SMOKE] 结果: {title} -> {outcome} | {data}", flush=True)
    except Exception as e:
        rows.append((title, "不通过", str(e)))
        print(f"[SMOKE] 异常: {title} -> 不通过 | {e}", flush=True)


@pytest.mark.smoke
@pytest.mark.slow
def test_smoke_acceptance_suite():
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    rows: list[tuple[str, str, str]] = []
    report_rows: list[tuple[str, str, str]] = []
    build_id = ""

    try:
        try:
            serial = adb.resolve_target_serial()
        except (AdbNotFoundError, NoAndroidDeviceError) as e:
            pytest.skip(str(e))

        preset = sc.load_smoke_preset()

        flash_fail = False
        try:
            fo, fd = sc.check_step_flash_and_version(preset, serial=serial)
            rows.append(("1.刷机并校验版本号", fo, fd))
            if fo == "不通过":
                flash_fail = True
        except Exception:
            rows.append(
                (
                    "1.刷机并校验版本号",
                    "不通过",
                    "刷机失败，请确认版本是否可更新",
                )
            )
            flash_fail = True

        if not flash_fail:
            serial = adb.resolve_target_serial()
            build_id = sc.get_device_build_id(serial=serial)

            _safe_append_row(
                rows,
                "2.FanController 风扇启动日志",
                lambda: sc.check_fancontroller_started(serial=serial),
            )
            _safe_append_row(
                rows,
                "3.trackingservice 是否启动",
                lambda: sc.check_trackingservice(serial=serial),
            )
            _safe_append_row(
                rows,
                "4.spatialhome 是否启动",
                lambda: sc.check_spatialhome(serial=serial),
            )
            _safe_append_row(
                rows,
                "5.屏幕分辨率是否为 2856x3072",
                lambda: sc.check_wm_size(serial=serial),
            )
            _safe_append_row(
                rows,
                "6.eyebuffer 三组尺寸",
                lambda: sc.check_eyebuffer_dumpsys(serial=serial),
            )
            _safe_append_row(
                rows,
                "7.VSTDisplayManager VST FPS 是否约 72",
                lambda: sc.check_vst_fps(serial=serial),
            )
            _safe_append_row(
                rows,
                "8.屏幕刷新率是否约 72Hz",
                lambda: sc.check_refresh_rate_72hz(serial=serial),
            )
            _safe_append_row(
                rows,
                "9.PerfStats 性能帧数是否满约 72 帧",
                lambda: sc.check_perf_fps_full(serial=serial),
            )
            _safe_append_row(
                rows,
                "10.手势开关是否打开",
                lambda: sc.check_hand_tracking_getprop(serial=serial),
            )
            _safe_append_row(
                rows,
                "11.眼动开关是否打开",
                lambda: sc.check_eye_tracking_getprop(serial=serial),
            )
            _safe_append_row(
                rows,
                "12.头显pose偏移量",
                lambda: sc.check_pose_drift_one_minute(serial=serial),
            )
            _safe_append_row(
                rows,
                "13.设备电量 1 分钟内是否降低超过 1%",
                lambda: sc.check_battery_drop_one_percent(serial=serial),
            )

            def _step14_perf() -> tuple[str, str]:
                rec, msg = sc.collect_perf_one_minute(serial=serial)
                if not rec:
                    return "不通过", msg or "无性能数据"
                ts = datetime.now().isoformat(timespec="seconds")
                current_full = {**rec, "build_id": build_id, "saved_at": ts}
                save_smoke_perf_record(current_full)
                line = (
                    "1分钟内FPS、CPU、GPU："
                    f"FPS(min/avg/max)={rec['fps_min']:.2f}/{rec['fps_avg']:.2f}/{rec['fps_max']:.2f}，"
                    f"CPU(min/avg/max)={rec['cpu_min']:.2f}/{rec['cpu_avg']:.2f}/{rec['cpu_max']:.2f}，"
                    f"GPU(min/avg/max)={rec['gpu_min']:.2f}/{rec['gpu_avg']:.2f}/{rec['gpu_max']:.2f}"
                )
                return "通过", line

            _safe_append_row(rows, "14.设备 1 分钟性能数据", _step14_perf)

            _safe_append_row(
                rows,
                "15.设备重启后 trackingservice 与 spatialhome",
                lambda: sc.check_reboot_services(serial=serial),
            )
            serial = adb.resolve_target_serial()

            _safe_append_row(
                rows,
                "16.短灭屏(约5s)后 trackingservice 与 spatialhome",
                lambda: sc.check_screen_cycle_short(serial=serial),
            )
            _safe_append_row(
                rows,
                "17.长灭屏(约2min)后 trackingservice 与 spatialhome",
                lambda: sc.check_screen_cycle_long(serial=serial),
            )
    finally:
        if rows:
            try:
                bid = build_id or sc.get_device_build_id()
            except Exception:
                bid = build_id or "unknown"
            xlsx_path, report_rows = append_smoke_rows(bid, run_id, rows)
            html_path = refresh_smoke_html_report()
            brief_html = build_smoke_email_brief_html(
                build_id=bid, run_id=run_id, rows=report_rows
            )
            _full_html, embedded_html_path = build_embedded_smoke_html(html_path)
            try:
                overall_passed = not any(r[1] == "不通过" for r in report_rows)
                send_smoke_report_email(
                    xlsx_path=xlsx_path,
                    html_body=brief_html,
                    subject=f"冒烟测试报告 {bid}",
                    extra_attachments=[embedded_html_path],
                    to_addresses=smoke_result_email_recipients(
                        overall_passed=overall_passed
                    ),
                )
            except Exception as e:
                print(f"WARN: smoke email: {e}")

    bad = [r for r in report_rows if r[1] == "不通过"]
    if bad:
        titles = "; ".join(t[0] for t in bad)
        pytest.fail(f"冒烟存在不通过项: {titles}，详见 results/smoke/smoke_result.xlsx")
