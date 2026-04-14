from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import tarfile
from pathlib import Path


VERSION_RE = re.compile(r"^D3(?:_DEV)?_(\d+)\.(\d+)\.(\d+)\.(\d+)$")


def _parse_version(name: str) -> tuple[int, int, int, int] | None:
    m = VERSION_RE.match(name.strip())
    if not m:
        return None
    return tuple(int(m.group(i)) for i in range(1, 5))


def _find_latest_version_dir(dev_root: Path) -> tuple[str, Path]:
    best_name = ""
    best_dir: Path | None = None
    best_ver: tuple[int, int, int, int] | None = None
    for p in dev_root.iterdir():
        if not p.is_dir():
            continue
        ver = _parse_version(p.name)
        if ver is None:
            continue
        if best_ver is None or ver > best_ver:
            best_ver = ver
            best_name = p.name
            best_dir = p
    if best_dir is None:
        raise RuntimeError(f"未在 {dev_root} 找到形如 D3_x.x.x.x 或 D3_DEV_x.x.x.x 的版本目录")
    return best_name, best_dir


def _find_qfil_archive(version_dir: Path, version_name: str) -> Path:
    exact = version_dir / f"{version_name}_qfil.tar.gz"
    if exact.exists():
        return exact
    cands = sorted(version_dir.glob("*_qfil.tar.gz"))
    if cands:
        return cands[0]
    raise RuntimeError(f"未找到 qfil 包：{version_dir}\\*_qfil.tar.gz")


def _detect_branch_name(dev_root: Path) -> str:
    s = str(dev_root).lower()
    if "pre_rc" in s or "\\toc" in s:
        return "RC"
    if "\\dev" in s:
        return "DEV"
    return "UNKNOWN"


def _write_record(dest_root: Path, info: dict[str, str], branch_name: str) -> None:
    record_path = dest_root / f"latest_D3_{branch_name}_version.txt"
    lines = [f"{k}={v}" for k, v in info.items()]
    record_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _update_preset(preset_path: Path, version_name: str, extract_dir: Path) -> None:
    obj = json.loads(preset_path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"preset 文件格式异常：{preset_path}")
    obj["programmer_path"] = str(extract_dir)
    obj["smoke_expected_build_id"] = version_name
    preset_path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def prepare(
    *,
    dev_root: Path,
    dest_root: Path,
    preset_path: Path,
    dry_run: bool,
) -> dict[str, str]:
    version_name, version_dir = _find_latest_version_dir(dev_root)
    qfil_archive = _find_qfil_archive(version_dir, version_name)

    dest_root.mkdir(parents=True, exist_ok=True)
    copied_archive = dest_root / qfil_archive.name
    extract_dir = dest_root / version_name
    branch_name = _detect_branch_name(dev_root)

    info = {
        "source_dir": str(version_dir),
        "version": version_name,
        "folder": version_name,
        "qfil_file": qfil_archive.name,
        "copied_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "extract_dir": version_name,
        "preset_path": str(preset_path),
        "branch": branch_name,
    }

    if not dry_run:
        shutil.copy2(qfil_archive, copied_archive)
        if extract_dir.exists():
            shutil.rmtree(extract_dir)
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(copied_archive, "r:gz") as tf:
            tf.extractall(extract_dir)
        _update_preset(preset_path, version_name, extract_dir)
        _write_record(dest_root, info, branch_name)

    return {
        **info,
        "copied_archive": str(copied_archive),
        "dev_root": str(dev_root),
        "dry_run": str(dry_run),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="冒烟预设步骤：自动获取最新 D3 版本并更新 preset。"
    )
    parser.add_argument(
        "--dev-root",
        default=r"\\192.168.9.116\sw\Img\D3\DEV",
        help="版本根目录（默认共享目录）",
    )
    parser.add_argument(
        "--dest-root",
        default=r"C:\workspace\version\D3",
        help="qfil 包复制与解压目标目录",
    )
    parser.add_argument(
        "--preset",
        default=str(Path(__file__).resolve().parents[1] / "data" / "presets" / "device_presets.json"),
        help="device_presets.json 路径",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅打印将执行的操作，不实际拷贝/解压/改文件",
    )
    args = parser.parse_args()

    result = prepare(
        dev_root=Path(args.dev_root),
        dest_root=Path(args.dest_root),
        preset_path=Path(args.preset),
        dry_run=bool(args.dry_run),
    )
    print("=== prepare_smoke_preset ===")
    for k in sorted(result):
        print(f"{k}={result[k]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
