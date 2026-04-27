from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from openpyxl import load_workbook


VERSION_RE = re.compile(r"^D3(?:_DEV)?_(\d+)\.(\d+)\.(\d+)\.(\d+)$")


def parse_version(name: str) -> tuple[int, int, int, int] | None:
    m = VERSION_RE.match(name.strip())
    if not m:
        return None
    return tuple(int(m.group(i)) for i in range(1, 5))


def find_latest_version_name(dev_root: Path) -> str:
    best_name = ""
    best_ver: tuple[int, int, int, int] | None = None
    for p in dev_root.iterdir():
        if not p.is_dir():
            continue
        v = parse_version(p.name)
        if v is None:
            continue
        if best_ver is None or v > best_ver:
            best_ver = v
            best_name = p.name
    if not best_name:
        raise RuntimeError(f"未在 {dev_root} 找到版本目录")
    return best_name


def _read_record_kv(record_file: Path) -> dict[str, str]:
    if not record_file.exists():
        return {}
    try:
        text = record_file.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _write_record_kv(record_file: Path, data: dict[str, str]) -> None:
    record_file.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{k}={v}" for k, v in data.items()]
    record_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _mark_version_tested(
    *,
    record_file: Path,
    version: str,
    branch: str,
    test_result: str,
) -> None:
    data = _read_record_kv(record_file)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data["branch"] = branch
    data["version"] = version
    data["tested"] = "yes"
    data["tested_version"] = version
    data["tested_at"] = now
    data["test_result"] = test_result
    _write_record_kv(record_file, data)


def run_cmd(cmd: list[str], *, cwd: Path) -> int:
    proc = subprocess.run(cmd, cwd=str(cwd))
    return proc.returncode


def _kill_process_tree(pid: int) -> None:
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        pass


def run_cmd_with_timeout(
    cmd: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    env: dict[str, str] | None = None,
) -> int:
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env)
    try:
        return proc.wait(timeout=max(1, timeout_seconds))
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc.pid)
        return 124


def _run_smoke_pytest_in_new_console(
    *,
    repo_root: Path,
    timeout_seconds: int,
) -> tuple[int, str]:
    """
    Windows：用 CREATE_NEW_CONSOLE 直接拉起 pytest，不依赖 start 引号解析。
    返回 (exit_code, method_label)。
    """
    if sys.platform != "win32":
        return -1, "skip_non_win32"
    env = os.environ.copy()
    env["SMOKE_RUN_FLASH"] = "1"
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        "smoke",
        "-v",
        "-s",
        "--tb=short",
    ]
    creation = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(repo_root),
            creationflags=creation,
            env=env,
        )
        rc = proc.wait(timeout=max(1, timeout_seconds))
        return rc, "new_console_direct"
    except subprocess.TimeoutExpired:
        if proc is not None:
            _kill_process_tree(proc.pid)
        return 124, "new_console_direct"
    except OSError as e:
        return -2, f"os_error:{e}"


def _run_smoke_via_bat_in_new_console(
    *,
    repo_root: Path,
    timeout_seconds: int,
) -> tuple[int, str]:
    """
    回退：通过 scripts/run_smoke_visible.bat 在新控制台执行（仍用 CREATE_NEW_CONSOLE）。
    """
    if sys.platform != "win32":
        return -1, "skip_non_win32"
    bat = repo_root / "scripts" / "run_smoke_visible.bat"
    if not bat.exists():
        return -3, "bat_missing"
    env = os.environ.copy()
    env["SMOKE_RUN_FLASH"] = "1"
    creation = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    proc: subprocess.Popen[str] | None = None
    try:
        # cmd /c bat.exe <python> — bat 内 %~1 为解释器路径
        proc = subprocess.Popen(
            ["cmd.exe", "/c", str(bat), sys.executable],
            cwd=str(repo_root),
            creationflags=creation,
            env=env,
        )
        rc = proc.wait(timeout=max(1, timeout_seconds))
        return rc, "bat_new_console"
    except subprocess.TimeoutExpired:
        if proc is not None:
            _kill_process_tree(proc.pid)
        return 124, "bat_new_console"
    except OSError as e:
        return -2, f"os_error:{e}"


def run_smoke_in_visible_cmd(
    *,
    repo_root: Path,
    branch: str,
    timeout_seconds: int,
) -> int:
    """
    在独立控制台窗口执行冒烟，并等待其结束。
    优先直接拉起 Python；失败则改用 bat；再失败则退回同进程执行（保证能跑完）。
    """
    _ = branch  # 保留参数便于日志/未来扩展
    rc, how = _run_smoke_pytest_in_new_console(
        repo_root=repo_root, timeout_seconds=timeout_seconds
    )
    if rc >= 0:
        print(f"[smoke] 可见窗口启动方式: {how}", flush=True)
        return rc
    print(f"[smoke] 直接新控制台启动不可用 ({how})，改用 bat…", flush=True)
    rc2, how2 = _run_smoke_via_bat_in_new_console(
        repo_root=repo_root, timeout_seconds=timeout_seconds
    )
    if rc2 >= 0:
        print(f"[smoke] 可见窗口启动方式: {how2}", flush=True)
        return rc2
    print(f"[smoke] bat 启动仍失败 ({how2})，退回同进程执行 pytest", flush=True)
    return run_cmd_with_timeout(
        [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "smoke",
            "-v",
            "-s",
            "--tb=short",
        ],
        cwd=repo_root,
        timeout_seconds=timeout_seconds,
        env={**os.environ, "SMOKE_RUN_FLASH": "1"},
    )


def _restore_record_file(record_file: Path, previous_version: str) -> None:
    """
    冒烟失败时回滚版本记录，避免把“失败版本”错误标记为已巡检通过。
    """
    if previous_version:
        data = _read_record_kv(record_file)
        data["version"] = previous_version
        _write_record_kv(record_file, data)
    else:
        try:
            if record_file.exists():
                record_file.unlink()
        except Exception:
            pass


def _latest_smoke_sheet_status(repo_root: Path) -> tuple[str, int, int]:
    """
    返回 (build_id, total_rows, failed_rows)。
    若结果表不存在或无法解析，则返回空值。
    """
    xlsx = repo_root / "results" / "smoke" / "smoke_result.xlsx"
    if not xlsx.exists():
        xlsx = repo_root / "results" / "smoke_result.xlsx"
    if not xlsx.exists():
        return "", 0, 0
    try:
        wb = load_workbook(xlsx, data_only=True)
        if not wb.sheetnames:
            return "", 0, 0
        ws = wb[wb.sheetnames[0]]
        build_id = str(ws.cell(2, 2).value or "").strip()
        total = 0
        failed = 0
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not any(row):
                continue
            total += 1
            has_idx = len(row) >= 7 and isinstance(row[2], (int, float))
            outcome = row[4] if has_idx else row[3]
            if str(outcome).strip() == "不通过":
                failed += 1
        return build_id, total, failed
    except Exception:
        return "", 0, 0


def _is_recorded_version_verified(repo_root: Path, version: str) -> tuple[bool, str]:
    """
    记录文件里的版本是否已被“最新一轮冒烟成功”验证。
    """
    if not version:
        return False, "记录版本为空"
    build, total, failed = _latest_smoke_sheet_status(repo_root)
    if not build:
        return False, "未找到可用冒烟结果表"
    if build != version:
        return False, f"最新结果版本={build} 与记录版本={version} 不一致"
    if total < 17:
        return False, f"最新结果条目不足（{total}/17）"
    if failed > 0:
        return False, f"最新结果存在不通过项（{failed}）"
    return True, "ok"


def _diagnose_last_smoke(repo_root: Path) -> str:
    """冒烟失败后输出简要诊断，便于计划任务日志排查。"""
    lines: list[str] = ["=== 冒烟失败诊断（自动） ==="]
    try:
        r = subprocess.run(
            ["adb", "devices"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=25,
            encoding="utf-8",
            errors="replace",
        )
        lines.append("[adb devices]")
        lines.append((r.stdout or r.stderr or "").strip() or "(空)")
    except Exception as e:
        lines.append(f"[adb devices] 异常: {e}")

    xlsx = repo_root / "results" / "smoke" / "smoke_result.xlsx"
    if not xlsx.exists():
        xlsx = repo_root / "results" / "smoke_result.xlsx"
    if not xlsx.exists():
        lines.append("[xlsx] smoke_result.xlsx 不存在")
        return "\n".join(lines)
    try:
        wb = load_workbook(xlsx, data_only=True)
        ws = wb[wb.sheetnames[0]]
        fails: list[str] = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not any(row):
                continue
            has_idx = len(row) >= 7 and isinstance(row[2], (int, float))
            outcome = row[4] if has_idx else row[3]
            if outcome != "不通过":
                continue
            title = row[3] if has_idx else row[2]
            data = row[5] if has_idx else row[4]
            fails.append(f"  - {title}: {data}")
        lines.append(f"[最新 sheet] {ws.title}")
        if fails:
            lines.append("[不通过项]")
            lines.extend(fails)
        else:
            lines.append("[不通过项] 表中未解析到不通过行")
    except Exception as e:
        lines.append(f"[xlsx] 读取失败: {e}")
    return "\n".join(lines)


def check_one_branch(
    *,
    branch: str,
    dev_root: Path,
    record_file: Path,
    repo_root: Path,
) -> tuple[bool, str]:
    smoke_timeout_s = int(os.environ.get("SMOKE_WATCH_SMOKE_TIMEOUT_SECONDS", "10800"))
    prepare_timeout_s = int(os.environ.get("SMOKE_WATCH_PREPARE_TIMEOUT_SECONDS", "1800"))
    open_cmd_window = os.environ.get("SMOKE_WATCH_OPEN_CMD_WINDOW", "1").strip().lower() not in {
        "0",
        "false",
        "no",
    }

    latest = find_latest_version_name(dev_root)
    record = _read_record_kv(record_file)
    recorded = record.get("version", "")
    tested = (record.get("tested", "").strip().lower() in {"yes", "true", "1"})
    tested_version = record.get("tested_version", "")
    if latest == recorded and tested and tested_version == latest:
        return False, f"[{branch}] 无新版本（当前 {latest}，已测试）"

    print(f"[{branch}] 检测到新版本：{recorded or '无记录'} -> {latest}")
    prepare_cmd = [
        sys.executable,
        str(repo_root / "scripts" / "prepare_smoke_preset.py"),
        "--dev-root",
        str(dev_root),
    ]
    rc = run_cmd_with_timeout(prepare_cmd, cwd=repo_root, timeout_seconds=prepare_timeout_s)
    if rc != 0:
        if rc == 124:
            return True, f"[{branch}] prepare_smoke_preset 超时（{prepare_timeout_s}s）"
        return True, f"[{branch}] prepare_smoke_preset 执行失败，退出码={rc}"

    print(f"[{branch}] 开始执行冒烟（窗口模式={'开' if open_cmd_window else '关'}）", flush=True)
    if open_cmd_window:
        rc = run_smoke_in_visible_cmd(
            repo_root=repo_root,
            branch=branch,
            timeout_seconds=smoke_timeout_s,
        )
    else:
        smoke_cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "smoke",
            "-v",
            "-s",
            "--tb=short",
        ]
        rc = run_cmd_with_timeout(smoke_cmd, cwd=repo_root, timeout_seconds=smoke_timeout_s)
    if rc != 0:
        print(_diagnose_last_smoke(repo_root))
        _mark_version_tested(
            record_file=record_file,
            version=latest,
            branch=branch,
            test_result="failed",
        )
        if rc == 124:
            return True, f"[{branch}] 新版本冒烟失败（超时 {smoke_timeout_s}s）"
        return True, f"[{branch}] 新版本冒烟失败（不重试），退出码={rc}"
    _mark_version_tested(
        record_file=record_file,
        version=latest,
        branch=branch,
        test_result="passed",
    )
    return True, f"[{branch}] 新版本冒烟通过：{latest}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="每日巡检 RC/DEV 新版本；有新版本时自动执行冒烟。"
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[1]),
        help="autotest 工程根目录",
    )
    parser.add_argument(
        "--dev-root",
        default=r"\\192.168.9.116\sw\Img\D3\DEV",
        help="DEV 分支目录",
    )
    parser.add_argument(
        "--rc-root",
        default=r"\\192.168.9.116\sw\Img\D3\3.Pre_RC\ToC",
        help="RC 分支目录",
    )
    parser.add_argument(
        "--record-dir",
        default=r"C:\workspace\version\D3",
        help="版本记录目录（latest_D3_DEV_version.txt / latest_D3_RC_version.txt）",
    )
    args = parser.parse_args()

    repo_root = Path(args.repo_root)
    record_dir = Path(args.record_dir)
    record_dir.mkdir(parents=True, exist_ok=True)

    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"=== daily_smoke_watch @ {ts} ===")

    tasks = [
        ("DEV", Path(args.dev_root), record_dir / "latest_D3_DEV_version.txt"),
        ("RC", Path(args.rc_root), record_dir / "latest_D3_RC_version.txt"),
    ]

    touched = False
    failed = False
    for branch, root, rec in tasks:
        try:
            has_new, msg = check_one_branch(
                branch=branch,
                dev_root=root,
                record_file=rec,
                repo_root=repo_root,
            )
            touched = touched or has_new
            print(msg)
            if "失败" in msg:
                failed = True
        except Exception as e:
            failed = True
            print(f"[{branch}] 巡检异常: {e}")

    if not touched and not failed:
        print("今日巡检：RC/DEV 均无新版本，无需执行冒烟。")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
