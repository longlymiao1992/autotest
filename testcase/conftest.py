import os
import pytest
from pathlib import Path
import subprocess
import sys
from datetime import datetime

from autotestlib.android.adb import (
    AdbNotFoundError,
    NoAndroidDeviceError,
    ensure_screen_on,
    reset_test_environment,
    set_screen_off_timeout_ms,
)
from autotestlib.results_logger import ResultStatus, append_case_result, append_unified_case_result

_DEFAULT_SCREEN_OFF_MS = 30 * 60 * 1000
_RESTORE_SCREEN_OFF_MS = 10 * 1000

_CASE_LOG_KEY = pytest.StashKey[list[str]]()
_RUN_ID = datetime.now().strftime("%Y%m%d_%H%M%S")
_screen_timeout_applied = False


def pytest_sessionstart(session):
    """
    测试会话开始时：将设备自动灭屏时间设为 30 分钟（可通过环境变量覆盖或关闭）。
    - AUTOTEST_SCREEN_OFF_TIMEOUT_MS：毫秒值，默认 1800000；设为 0 则跳过设置（开始/结束均不改灭屏时间）。
    """
    global _screen_timeout_applied
    _screen_timeout_applied = False
    raw = (os.environ.get("AUTOTEST_SCREEN_OFF_TIMEOUT_MS") or "").strip()
    if raw == "0":
        return
    try:
        ms = int(raw) if raw else _DEFAULT_SCREEN_OFF_MS
    except ValueError:
        print(f"WARN: invalid AUTOTEST_SCREEN_OFF_TIMEOUT_MS={raw!r}, skip screen timeout")
        return
    if ms <= 0:
        return
    try:
        set_screen_off_timeout_ms(ms)
        _screen_timeout_applied = True
        print(f"INFO: screen_off_timeout set to {ms} ms ({ms // 60000} min)")
    except (AdbNotFoundError, NoAndroidDeviceError):
        pass
    except Exception as e:
        print(f"WARN: set_screen_off_timeout_ms failed: {e}")


def pytest_runtest_setup(item):
    """每个用例执行前做环境重置，尽量避免前后用例互相影响。"""
    if "testcase" not in item.nodeid:
        return
    try:
        # 冒烟是单条长流程用例，依赖 logcat 缓冲（如 FanController 刷机后日志）。
        # 此处若清空 logcat，会导致风扇/VST 等步骤间歇性失败。
        if item.get_closest_marker("smoke"):
            reset_test_environment(
                require_screen_on=True,
                clear_logs=False,
                reboot_on_unhealthy=False,
            )
        else:
            reset_test_environment(
                require_screen_on=True,
                clear_logs=True,
                reboot_on_unhealthy=True,
            )
    except (AdbNotFoundError, NoAndroidDeviceError):
        pass
    except Exception as e:
        print(f"WARN: reset_test_environment failed: {e}")
        try:
            ensure_screen_on()
        except Exception:
            pass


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

    # 冒烟套件写入 smoke_result.xlsx，不写入 test_result.xlsx
    if item.get_closest_marker("smoke"):
        return

    suite = "functional"
    if item.get_closest_marker("performance"):
        suite = "performance"
    elif item.get_closest_marker("stress"):
        suite = "stress"

    # 统一结果表（functional/performance/stress）全部落同一套结构
    try:
        append_unified_case_result(
            suite=suite,
            case_name=item.name,
            status=status,
            message=message,
            run_id=_RUN_ID,
        )
    except PermissionError:
        print("WARN: unified_result.xlsx is locked, skip writing this record")

    # 兼容保留：functional 仍写历史 test_result.xlsx（便于旧流程过渡）
    if suite != "functional":
        return

    case_name = item.name  # 测试用例名称（函数名；参数化时包含 [...]）
    try:
        append_case_result(case_name, status, message, run_id=_RUN_ID)
    except PermissionError:
        # 结果表被占用（例如用户正在打开 Excel）时，不中断测试执行
        print("WARN: test_result.xlsx is locked, skip writing this record")


def pytest_sessionfinish(session, exitstatus):
    """
    若会话开始时曾写入灭屏时间，结束时改回 10 秒；
    刷新综合报告（showcase_report.html）与冒烟专报（smoke_report.html）。
    """
    global _screen_timeout_applied
    if _screen_timeout_applied:
        try:
            set_screen_off_timeout_ms(_RESTORE_SCREEN_OFF_MS)
            print(f"INFO: screen_off_timeout restored to {_RESTORE_SCREEN_OFF_MS} ms (10 s)")
        except (AdbNotFoundError, NoAndroidDeviceError):
            pass
        except Exception as e:
            print(f"WARN: restore screen_off_timeout failed: {e}")
        finally:
            _screen_timeout_applied = False

    script = Path(__file__).resolve().parents[1] / "scripts" / "generate_showcase_report.py"
    if script.exists():
        try:
            subprocess.run([sys.executable, str(script)], check=False, capture_output=True, text=True)
            print("INFO: showcase report refreshed")
        except Exception as e:
            print(f"WARN: failed to refresh showcase report: {e}")

    smoke_script = Path(__file__).resolve().parents[1] / "scripts" / "generate_smoke_report.py"
    if smoke_script.exists():
        try:
            subprocess.run([sys.executable, str(smoke_script)], check=False, capture_output=True, text=True)
            print("INFO: smoke report refreshed")
        except Exception as e:
            print(f"WARN: failed to refresh smoke report: {e}")

