from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Literal

from openpyxl import Workbook, load_workbook


ResultStatus = Literal["PASSED", "FAILED", "SKIPPED"]
UnifiedOutcome = Literal["通过", "不通过", "跳过", "记录"]


def _results_file() -> Path:
    root = Path(__file__).resolve().parents[2]  # project root (…/autotest)
    results_dir = root / "results" / "functional"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir / "test_result.xlsx"


def _unified_results_file() -> Path:
    root = Path(__file__).resolve().parents[2]
    results_dir = root / "results" / "unified"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir / "unified_result.xlsx"


def _open_or_create_workbook(path: Path):
    if path.exists():
        return load_workbook(path)
    wb = Workbook()
    return wb


def _get_or_create_sheet(wb: "Workbook", title: str, header: list[str]):
    if title in wb.sheetnames:
        return wb[title]
    ws = wb.create_sheet(title)
    ws.append(header)
    return ws


def _next_index_from_sheet(ws) -> int:
    # ws.max_row includes header; data starts from row 2
    return max(ws.max_row - 1, 0) + 1


_SHEET_INVALID_CHARS = re.compile(r"[\[\]\:\*\?\/\\]")


def _sheet_title_for_case(case_name: str) -> str:
    """
    Excel sheet title constraints:
    - max 31 chars
    - cannot contain: []:*?/\\
    """
    # case_name 来自 pytest 的 item.name，参数化时可能为 "test_xxx[...]"，先去掉参数部分
    base = case_name.split("[", 1)[0].strip()
    if base.startswith("test_"):
        base = base[len("test_") :]

    parts = [p for p in base.split("_") if p]
    two_words = "_".join(parts[:2]) if parts else ""

    sheet = two_words or (base or "case")
    sheet = _SHEET_INVALID_CHARS.sub("_", sheet).strip() or "case"
    return sheet[:31]


def append_case_result(
    case_name: str,
    status: ResultStatus,
    message: str,
    run_id: str | None = None,
) -> None:
    """
    给单条用例写入测试结果：每条 case 一个单独 sheet。
    sheet 名使用测试用例名称（函数名），会做合法化与长度截断。
    """
    path = _results_file()
    wb = _open_or_create_workbook(path)
    sheet = _sheet_title_for_case(case_name)
    ws = _get_or_create_sheet(wb, sheet, ["日期", "测试次数", "测试结果", "测试信息打印", "运行ID"])

    # 如果这是新建工作簿，且默认 Sheet 仍存在且为空，则删除，保证“每个 sheet 都对应 case”
    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        try:
            default_ws = wb["Sheet"]
            if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
                wb.remove(default_ws)
        except Exception:
            pass

    index = _next_index_from_sheet(ws)
    date_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # Backfill header when old sheets were created before '运行ID' column existed
    if ws.max_row >= 1 and ws.max_column < 5:
        ws.cell(row=1, column=5, value="运行ID")
    ws.append([date_str, index, status, message, run_id or ""])
    wb.save(path)


def _to_unified_outcome(status: ResultStatus) -> UnifiedOutcome:
    if status == "PASSED":
        return "通过"
    if status == "FAILED":
        return "不通过"
    if status == "SKIPPED":
        return "跳过"
    return "记录"


def append_unified_case_result(
    *,
    suite: str,
    case_name: str,
    status: ResultStatus,
    message: str,
    run_id: str,
) -> None:
    """
    functional / performance / stress 的统一结果汇总：
    - 文件：results/unified/unified_result.xlsx
    - 每次运行一个新 sheet（按 run_id 命名），最新放最前
    - 列：测试时间, 测试套件, 测试标题, 测试结果, 测试数据, 运行ID
    """
    path = _unified_results_file()
    wb = _open_or_create_workbook(path)
    sheet = _sheet_title_for_case(run_id or "run")
    if sheet in wb.sheetnames:
        ws = wb[sheet]
    else:
        ws = wb.create_sheet(sheet, 0)
        ws.append(["测试时间", "测试套件", "测试标题", "测试结果", "测试数据", "运行ID"])
    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        try:
            default_ws = wb["Sheet"]
            if default_ws.max_row == 1 and default_ws.max_column == 1 and default_ws["A1"].value is None:
                wb.remove(default_ws)
        except Exception:
            pass
    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ws.append([ts, suite, case_name, _to_unified_outcome(status), message, run_id])
    wb.save(path)

