import pytest
from pathlib import Path
import subprocess
import sys
from datetime import datetime

from autotestlib.results_logger import ResultStatus, append_case_result


_CASE_LOG_KEY = pytest.StashKey[list[str]]()
_RUN_ID = datetime.now().strftime("%Y%m%d_%H%M%S")


@pytest.fixture
def case_log(request):
    """
    用例内调用 case_log("xxx")，把关键信息写入结果表的“测试信息打印”列。
    """
    request.node.stash[_CASE_LOG_KEY] = []

    def _log(msg: str):
        request.node.stash[_CASE_LOG_KEY].append(str(msg))

    return _log


def _extract_skip_reason(report) -> str:
    longrepr = report.longrepr
    # Common form: (path, lineno, reason)
    if isinstance(longrepr, tuple) and len(longrepr) >= 3:
        return str(longrepr[2])
    text = str(longrepr)
    # Prefer right-most reason part from "Skipped: reason"
    if "Skipped:" in text:
        return text.split("Skipped:", 1)[1].strip()
    return text.strip() or "skipped"


def _append_skip_reason(nodeid: str, reason: str) -> None:
    log_path = Path(__file__).resolve().parents[1] / "results" / "skip_reasons.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {nodeid} | {reason}\n")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    # 先让 pytest 生成原始报告
    outcome = yield
    report = outcome.get_result()

    # 只在 call 阶段（真正执行用例）记录结果
    if report.when != "call":
        return

    status: ResultStatus
    message: str = ""

    if report.skipped:
        status = "SKIPPED"
        try:
            message = _extract_skip_reason(report)
        except Exception:
            message = "skipped"
    elif report.failed:
        status = "FAILED"
        try:
            message = str(report.longrepr)
        except Exception:
            message = "failed"
    else:
        status = "PASSED"
        message = "passed"

    # 优先写入用例通过/失败/跳过时收集到的自定义信息
    extra_msgs = item.stash.get(_CASE_LOG_KEY, [])
    if extra_msgs:
        message = " | ".join(extra_msgs)

    if status == "SKIPPED":
        _append_skip_reason(report.nodeid, message)
        print(f"SKIP_REASON: {report.nodeid} -> {message}")

    # performance / stress 分类用例写入各自专用表，不写入 test_result.xlsx
    if item.get_closest_marker("performance") or item.get_closest_marker("stress"):
        return

    case_name = item.name  # 测试用例名称（函数名；参数化时包含 [...]）
    try:
        append_case_result(case_name, status, message, run_id=_RUN_ID)
    except PermissionError:
        # 结果表被占用（例如用户正在打开 Excel）时，不中断测试执行
        print("WARN: test_result.xlsx is locked, skip writing this record")


def pytest_sessionfinish(session, exitstatus):
    """
    每次 pytest 结束后自动生成展示报告（showcase_report.html）。
    """
    script = Path(__file__).resolve().parents[1] / "scripts" / "generate_showcase_report.py"
    if not script.exists():
        return
    try:
        subprocess.run([sys.executable, str(script)], check=False, capture_output=True, text=True)
        print("INFO: showcase report refreshed")
    except Exception as e:
        print(f"WARN: failed to refresh showcase report: {e}")

