from __future__ import annotations

import datetime as _dt
from pathlib import Path

from openpyxl import Workbook, load_workbook


def _report_file() -> Path:
    root = Path(__file__).resolve().parents[2]
    results_dir = root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir / "stress_result.xlsx"


def _open_or_create_report(path: Path):
    if path.exists():
        return load_workbook(path)
    return Workbook()


def _sheet_title_now() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def append_trackingservice_reboot_run(
    rows: list[dict[str, str | int | bool]],
) -> tuple[Path, str]:
    """
    Append one stress test run into a new timestamp sheet (front-most).
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "压力测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["次数", "测试结果", "进程PID", "说明"])

    for row in rows:
        ws.append(
            [
                row.get("attempt", ""),
                "PASS" if row.get("ok", False) else "FAIL",
                row.get("pid", ""),
                row.get("message", ""),
            ]
        )

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title


def append_longrun_controller_pose_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将长时手柄位姿压力测试结果写入 stress_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "压力测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "duration_seconds",
        "poll_interval_seconds",
        "round_count",
        "total_samples",
        "hidden_hits_count",
        "passed",
    ]
    for k in keys:
        if k in summary:
            ws.append([k, summary.get(k, "")])

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title


def append_longrun_hmd_pose_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将长时头显位姿压力测试结果写入 stress_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "压力测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "duration_seconds",
        "poll_interval_seconds",
        "round_count",
        "total_samples",
        "rounds_with_zero_samples",
        "passed",
    ]
    for k in keys:
        if k in summary:
            ws.append([k, summary.get(k, "")])

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title


def append_longrun_hand_tracking_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将长时手势追踪压力测试结果写入 stress_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "压力测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "duration_seconds",
        "poll_interval_seconds",
        "round_count",
        "total_samples",
        "rounds_with_zero_samples",
        "samples_with_zero_fps",
        "passed",
    ]
    for k in keys:
        if k in summary:
            ws.append([k, summary.get(k, "")])

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title


def append_longrun_tracking_stability_run(
    summary: dict[str, object],
) -> tuple[Path, str]:
    """
    Append one long-run tracking stability result to stress report workbook.
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "压力测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "process_name",
        "duration_seconds",
        "poll_interval_seconds",
        "start_pid",
        "end_pid",
        "tracking_loss_found",
        "process_crashed",
        "start_pose",
        "end_pose",
        "position_delta_cm",
        "rotation_delta_deg",
        "severe_drift",
        "position_severe_threshold_cm",
        "rotation_severe_threshold_deg",
    ]
    for k in keys:
        if k in summary:
            ws.append([k, summary.get(k, "")])

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title

