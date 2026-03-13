from __future__ import annotations

import datetime as _dt
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import LineChart, Reference

from autotestlib.android.perf import PerfMetricStats, PerfStatsSnapshot


def _report_file() -> Path:
    root = Path(__file__).resolve().parents[2]
    results_dir = root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir / "performance_result.xlsx"


def _open_or_create_report(path: Path):
    if path.exists():
        return load_workbook(path)
    return Workbook()


def _sheet_title_now() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def _create_line_chart(ws, title: str, data_col: int, pos: str, max_row: int):
    chart = LineChart()
    chart.title = title
    chart.style = 10
    chart.y_axis.title = title
    chart.x_axis.title = "sample_index"
    data = Reference(ws, min_col=data_col, min_row=9, max_row=max_row)
    cats = Reference(ws, min_col=1, min_row=10, max_row=max_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    ws.add_chart(chart, pos)


def append_perfstats_run(
    points: list[PerfStatsSnapshot],
    summary: dict[str, PerfMetricStats],
) -> tuple[Path, str]:
    """
    Write one performance run to performance_result.xlsx.

    - Every run creates a new sheet named by current timestamp.
    - New sheet is inserted at first position.
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "性能测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    ws.append([])
    ws.append(["指标", "最小值", "最大值", "平均值"])
    ws.append(["FPS", summary["fps"].min_value, summary["fps"].max_value, summary["fps"].avg_value])
    ws.append(
        [
            "FreeMem(MB)",
            summary["free_mem_mb"].min_value,
            summary["free_mem_mb"].max_value,
            summary["free_mem_mb"].avg_value,
        ]
    )
    ws.append(
        [
            "CPU(%)",
            summary["cpu_percent"].min_value,
            summary["cpu_percent"].max_value,
            summary["cpu_percent"].avg_value,
        ]
    )
    ws.append(
        [
            "GPU(%)",
            summary["gpu_percent"].min_value,
            summary["gpu_percent"].max_value,
            summary["gpu_percent"].avg_value,
        ]
    )

    ws.append([])
    ws.append(["sample_index", "time", "fps", "free_mem_mb", "cpu_percent", "gpu_percent"])
    for i, p in enumerate(points, start=1):
        ws.append([i, p.collected_at, p.fps, p.free_mem_mb, p.cpu_percent, p.gpu_percent])

    max_row = ws.max_row
    _create_line_chart(ws, "FPS", 3, "H2", max_row)
    _create_line_chart(ws, "FreeMem(MB)", 4, "H18", max_row)
    _create_line_chart(ws, "CPU(%)", 5, "H34", max_row)
    _create_line_chart(ws, "GPU(%)", 6, "H50", max_row)

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        default_ws = wb["Sheet"]
        if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
            wb.remove(default_ws)

    wb.save(path)
    return path, ws.title


def append_perf_hand_tracking_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将手势追踪性能测试结果写入 performance_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "性能测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "sample_seconds",
        "total_samples",
        "left_avg_fps",
        "right_avg_fps",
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


def append_perf_hmd_pose_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将头显位姿性能测试结果写入 performance_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "性能测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "sample_seconds",
        "total_samples",
        "position_delta_cm",
        "rotation_delta_deg",
        "pos_threshold_cm",
        "rot_threshold_deg",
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


def append_perf_controller_pose_run(summary: dict[str, object]) -> tuple[Path, str]:
    """
    将手柄位姿性能测试结果写入 performance_result.xlsx。
    """
    path = _report_file()
    wb = _open_or_create_report(path)

    sheet_name = _sheet_title_now()
    if sheet_name in wb.sheetnames:
        sheet_name = f"{sheet_name}_1"[:31]
    ws = wb.create_sheet(title=sheet_name[:31], index=0)

    ws["A1"] = "性能测试运行时间"
    ws["B1"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([])
    ws.append(["项目", "值"])

    keys = [
        "sample_seconds",
        "total_samples",
        "left_samples",
        "right_samples",
        "left_position_delta_cm",
        "left_rotation_delta_deg",
        "right_position_delta_cm",
        "right_rotation_delta_deg",
        "pos_threshold_cm",
        "rot_threshold_deg",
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

