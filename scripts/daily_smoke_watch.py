from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path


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


def read_record_version(record_file: Path) -> str:
    if not record_file.exists():
        return ""
    try:
        text = record_file.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    for line in text.splitlines():
        if line.startswith("version="):
            return line.split("=", 1)[1].strip()
    return ""


def run_cmd(cmd: list[str], *, cwd: Path) -> int:
    proc = subprocess.run(cmd, cwd=str(cwd))
    return proc.returncode


def check_one_branch(
    *,
    branch: str,
    dev_root: Path,
    record_file: Path,
    repo_root: Path,
) -> tuple[bool, str]:
    latest = find_latest_version_name(dev_root)
    recorded = read_record_version(record_file)
    if latest == recorded:
        return False, f"[{branch}] 无新版本（当前 {latest}）"

    print(f"[{branch}] 检测到新版本：{recorded or '无记录'} -> {latest}")
    prepare_cmd = [
        sys.executable,
        str(repo_root / "scripts" / "prepare_smoke_preset.py"),
        "--dev-root",
        str(dev_root),
    ]
    rc = run_cmd(prepare_cmd, cwd=repo_root)
    if rc != 0:
        return True, f"[{branch}] prepare_smoke_preset 执行失败，退出码={rc}"

    smoke_cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        "smoke",
        "-v",
        "--tb=short",
    ]
    rc = run_cmd(smoke_cmd, cwd=repo_root)
    if rc != 0:
        return True, f"[{branch}] 新版本冒烟失败，退出码={rc}"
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

    if not touched:
        print("今日巡检：RC/DEV 均无新版本，无需执行冒烟。")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
