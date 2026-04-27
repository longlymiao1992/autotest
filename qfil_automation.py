"""
QFIL 自动化脚本 - 完整烧录流程

步骤：
1. 启动 QFIL
2. 点击 Flat Build 按钮
3. 点击 Browse 按钮，弹窗内输入版本路径，选中 prog_firehose_ddr.elf，按 Enter
4. 点击 Load XML 按钮，弹窗内选中 rawprogram.xml，按 Enter（弹窗关闭后会自动打开）
5. 在新弹窗内选中 patch.xml，按 Enter
6. 若 Download 不可点击：点击 Select Port；若 OK 不可点击：执行 adb reboot edl，等待 OK 可点击后点击 OK
7. 点击 Download
8. 等待后检查设备版本：匹配则刷机成功，不匹配则提示刷机失败
9. 刷机结束后关闭 QFIL
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

QFIL_PATH = r"C:\Program Files (x86)\Qualcomm\QPST\bin\QFIL.exe"
PRESET_PATH = Path(__file__).resolve().parent / "data" / "presets" / "device_presets.json"

# 文件名匹配：prog_firehose_ddr(.elf)、rawprogram*.xml、patch*.xml
ADB_REBOOT_EDL_WAIT = 15
EDL_9008_DETECT_TIMEOUT_SECONDS = 90
EDL_9008_DETECT_INTERVAL_SECONDS = 3
POST_DOWNLOAD_WAIT_MINUTES = 3
VERSION_CHECK_INTERVAL_MINUTES = 1
VERSION_CHECK_TIMEOUT_MINUTES = 60

try:
    from pywinauto import Application
    from pywinauto.keyboard import send_keys
except ImportError:
    subprocess.run([sys.executable, "-m", "pip", "install", "pywinauto", "-q"])
    from pywinauto import Application
    from pywinauto.keyboard import send_keys


def _get_programmer_path_from_preset() -> str:
    if not PRESET_PATH.exists():
        print(f"[失败] 预设文件不存在: {PRESET_PATH}")
        sys.exit(1)
    try:
        obj = json.loads(PRESET_PATH.read_text(encoding="utf-8"))
        path = obj.get("programmer_path") or obj.get("PROGRAMMER_PATH")
        if not path or not str(path).strip():
            print("[失败] 预设中未配置 programmer_path")
            sys.exit(1)
        return str(path).strip()
    except Exception as e:
        print(f"[失败] 读取预设失败: {e}")
        sys.exit(1)


def _get_qfil_pid() -> int | None:
    result = subprocess.run(
        ["powershell", "-c", "(Get-Process -Name QFIL -ErrorAction SilentlyContinue).Id"],
        capture_output=True, text=True
    )
    pid_str = result.stdout.strip()
    return int(pid_str) if pid_str else None


def _page_has_text(pane_or_app, text: str) -> bool:
    """检查页面/窗口中是否包含指定文本"""
    try:
        items = [pane_or_app]
        if hasattr(pane_or_app, "windows"):
            items = list(pane_or_app.windows())
        for w in items:
            try:
                if text in (w.window_text() or ""):
                    return True
            except Exception:
                pass
            for ctrl in w.descendants():
                try:
                    if text in (ctrl.window_text() or ""):
                        return True
                except Exception:
                    pass
        return False
    except Exception:
        return False


def _is_device_connected() -> bool:
    try:
        result = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=5)
        lines = result.stdout.strip().splitlines()
        devices = [l for l in lines[1:] if l.strip() and "device" in l and "unauthorized" not in l]
        return len(devices) > 0
    except Exception:
        return False


def _is_9008_port_ready() -> bool:
    """
    检查 Windows 侧是否枚举到 Qualcomm 9008 端口/设备。
    """
    checks = [
        r"Get-PnpDevice | Where-Object { $_.FriendlyName -match '9008|QDLoader|Qualcomm' -or $_.Name -match '9008|QDLoader|Qualcomm' }",
        r"Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match '9008|QDLoader|Qualcomm' }",
    ]
    for cmd in checks:
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", cmd],
                capture_output=True,
                text=True,
                timeout=10,
            )
            out = (r.stdout or "") + "\n" + (r.stderr or "")
            if "9008" in out or "QDLoader" in out or "Qualcomm" in out:
                return True
        except Exception:
            continue
    return False


def _get_device_version() -> str | None:
    try:
        result = subprocess.run(
            ["adb", "shell", "getprop", "ro.build.display.id"],
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except Exception:
        return None


def _get_target_version(programmer_path: str) -> str:
    return Path(programmer_path).name.strip()


def _reboot_after_flash_success(*, timeout_seconds: int = 300) -> bool:
    """
    刷机成功后执行一次重启，并等待设备重新上线与开机完成。
    """
    try:
        subprocess.run(["adb", "reboot"], timeout=10)
    except Exception as e:
        print(f"  [失败] 刷机成功后执行重启失败: {e}")
        return False

    try:
        subprocess.run(["adb", "wait-for-device"], timeout=120)
    except Exception as e:
        print(f"  [失败] 重启后设备未及时连接: {e}")
        return False

    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        v = _get_device_version()
        if v:
            print("  重启完成，设备已上线")
            return True
        time.sleep(5)
    print(f"  [失败] 重启后等待设备开机超时（{timeout_seconds}s）")
    return False


def find_matching_file(path: str, pattern: str) -> str | None:
    """在目录中查找匹配的文件，返回完整文件名"""
    if not os.path.isdir(path):
        return None
    for f in os.listdir(path):
        if pattern.lower() in f.lower():
            return f
    return None


def _find_ok_button_in_dialog(dialog):
    """在对话框中查找 OK/确定 按钮，返回按钮对象或 None"""
    for btn in dialog.descendants(control_type="Button"):
        try:
            txt = (btn.window_text() or "").strip()
            if not txt:
                continue
            tlower = txt.lower()
            if tlower == "ok" or txt == "确定":
                return btn
        except Exception:
            pass
    return None




def _click_button_in_dialog(dialog, button_texts: list[str]) -> bool:
    """在对话框中查找并点击指定文字的按钮（支持中英文）"""
    for btn in dialog.descendants(control_type="Button"):
        try:
            txt = (btn.window_text() or "").strip()
            for want in button_texts:
                if want in txt or want == txt:
                    btn.click_input()
                    return True
        except Exception:
            pass
    return False


def _open_file_dialog_select_and_open(app, path: str, filename_pattern: str) -> bool:
    """
    在文件对话框中：输入路径、选中匹配文件、按 Enter 确认。
    支持通过 Ctrl+L 输入路径，或通过文件名输入框。
    """
    full_name = find_matching_file(path, filename_pattern)
    if not full_name:
        full_name = filename_pattern
    for attempt in range(20):
        time.sleep(0.5)
        dialogs = []
        for dlg in app.windows():
            try:
                for c in dlg.children():
                    if "32770" in (c.class_name() or ""):
                        dialogs.append(c)
            except Exception:
                pass
        try:
            from pywinauto import Desktop
            for w in Desktop(backend="uia").windows():
                if "32770" in (w.class_name() or ""):
                    dialogs.append(w)
        except Exception:
            pass
        for fd in dialogs:
            try:
                fd.set_focus()
                time.sleep(0.3)
                # 输入路径到地址栏 (Ctrl+L)
                send_keys("^l")
                time.sleep(0.3)
                send_keys(path)
                time.sleep(0.3)
                send_keys("{ENTER}")
                time.sleep(2)
                # 选中文件：先尝试 ListItem/DataItem
                selected = False
                for ctrl_type in ("ListItem", "DataItem"):
                    try:
                        for item in fd.descendants(control_type=ctrl_type):
                            try:
                                name = item.window_text()
                                if full_name.lower() in (name or "").lower() or filename_pattern.lower() in (name or "").lower():
                                    item.click_input()
                                    selected = True
                                    break
                            except Exception:
                                pass
                        if selected:
                            break
                    except Exception:
                        pass
                if not selected:
                    try:
                        lv = None
                        for w in Desktop(backend="win32").windows():
                            if "32770" in (w.class_name() or ""):
                                try:
                                    lv = w.child_window(class_name="SysListView32")
                                    items = lv.item_texts()
                                    for i, txt in enumerate(items):
                                        if full_name.lower() in (txt or "").lower() or filename_pattern.lower() in (txt or "").lower():
                                            lv.item(i).click()
                                            selected = True
                                            break
                                    if selected:
                                        break
                                except Exception:
                                    pass
                    except Exception:
                        pass
                if selected:
                    time.sleep(0.3)
                    send_keys("{ENTER}")
                    return True
            except Exception:
                pass
    return False


def _open_file_dialog_select_and_open_no_navigate(app, path: str, filename_pattern: str) -> bool:
    """不导航路径，直接选中文件并按 Enter 确认（用于已在正确目录的弹窗）"""
    full_name = find_matching_file(path, filename_pattern)
    if not full_name:
        full_name = filename_pattern
    for attempt in range(20):
        time.sleep(0.5)
        dialogs = []
        for dlg in app.windows():
            try:
                for c in dlg.children():
                    if "32770" in (c.class_name() or ""):
                        dialogs.append(c)
            except Exception:
                pass
        try:
            from pywinauto import Desktop
            for w in Desktop(backend="uia").windows():
                if "32770" in (w.class_name() or ""):
                    dialogs.append(w)
        except Exception:
            pass
        for fd in dialogs:
            try:
                fd.set_focus()
                time.sleep(0.5)
                selected = False
                for ctrl_type in ("ListItem", "DataItem"):
                    try:
                        for item in fd.descendants(control_type=ctrl_type):
                            try:
                                name = item.window_text()
                                if full_name.lower() in (name or "").lower() or filename_pattern.lower() in (name or "").lower():
                                    item.click_input()
                                    selected = True
                                    break
                            except Exception:
                                pass
                        if selected:
                            break
                    except Exception:
                        pass
                if not selected:
                    try:
                        for w in Desktop(backend="win32").windows():
                            if "32770" in (w.class_name() or ""):
                                try:
                                    lv = w.child_window(class_name="SysListView32")
                                    for i, txt in enumerate(lv.item_texts()):
                                        if full_name.lower() in (txt or "").lower() or filename_pattern.lower() in (txt or "").lower():
                                            lv.item(i).click()
                                            selected = True
                                            break
                                    if selected:
                                        break
                                except Exception:
                                    pass
                    except Exception:
                        pass
                if selected:
                    time.sleep(0.3)
                    send_keys("{ENTER}")
                    return True
            except Exception:
                pass
    return False


def main():
    print("=" * 60)
    print("QFIL 自动化脚本")
    print("=" * 60)

    programmer_path = _get_programmer_path_from_preset()
    target_version = _get_target_version(programmer_path)
    print(f"\n固件路径: {programmer_path}")
    print(f"目标版本: {target_version}")

    # 预检查文件
    prog_file = find_matching_file(programmer_path, "prog_firehose_ddr")
    raw_file = find_matching_file(programmer_path, "rawprogram")
    patch_file = find_matching_file(programmer_path, "patch")
    if not prog_file:
        print(f"[失败] 未找到 prog_firehose_ddr 文件: {programmer_path}")
        sys.exit(1)
    if not raw_file:
        print(f"[失败] 未找到 rawprogram 文件: {programmer_path}")
        sys.exit(1)
    if not patch_file:
        print(f"[失败] 未找到 patch 文件: {programmer_path}")
        sys.exit(1)
    print(f"  文件: {prog_file}, {raw_file}, {patch_file}")

    # ----- 步骤 1: 启动 QFIL -----
    print("\n[步骤 1] 启动 QFIL")
    pid = _get_qfil_pid()
    if not pid:
        subprocess.Popen([QFIL_PATH])
        for _ in range(30):
            time.sleep(1)
            pid = _get_qfil_pid()
            if pid:
                time.sleep(3)
                break
        if not pid:
            print("[失败] QFIL 启动超时")
            sys.exit(1)
    else:
        print(f"  QFIL 已运行 (PID: {pid})")

    app = Application(backend="uia").connect(process=pid)
    # 使用 title_re=".*" 匹配，若有多个窗口则取第一个
    from pywinauto import findwindows
    try:
        handles = findwindows.find_windows(process=pid, title_re=".*", backend="uia")
        dlg = app.window(handle=handles[0]) if handles else app.window(title_re=".*")
    except Exception:
        dlg = app.window(title_re=".*")
    pane = dlg.child_window(auto_id="FireHoseDownloadTab", control_type="Pane")
    time.sleep(1)

    # ----- 步骤 2: 点击 Flat Build -----
    print("\n[步骤 2] 点击 Flat Build")
    try:
        rb = pane.child_window(title="Flat Build", auto_id="radioFlatBuild", control_type="RadioButton")
        rb.click_input()
        print("  已选择 Flat Build")
    except Exception as e:
        print(f"  [警告] {e}")
    time.sleep(0.5)

    # ----- 步骤 3: Browse 选择 Programmer -----
    print("\n[步骤 3] Browse 选择 Programmer")
    btn = pane.child_window(title="Browse ...", auto_id="btnBrowseProgrammer", control_type="Button")
    btn.click_input()
    time.sleep(1.5)
    if not _open_file_dialog_select_and_open(app, programmer_path, "prog_firehose_ddr"):
        print("[失败] 未选择 Programmer 文件")
        sys.exit(1)
    print("  已选择 prog_firehose_ddr.elf")
    time.sleep(1)

    # ----- 步骤 4: Load XML 选择 rawprogram.xml -----
    print("\n[步骤 4] Load XML 选择 rawprogram.xml")
    load_btn = pane.child_window(title="Load XML ...", auto_id="btnBrowseImageRawProgram", control_type="Button")
    load_btn.click_input()
    time.sleep(1)
    if not _open_file_dialog_select_and_open_no_navigate(app, programmer_path, "rawprogram"):
        print("[失败] 未选择 rawprogram 文件")
        sys.exit(1)
    print("  已选择 rawprogram.xml，弹窗关闭后会自动打开")
    time.sleep(2)

    # ----- 步骤 5: 在新弹窗中选择 patch.xml（弹窗关闭后会自动打开）-----
    print("\n[步骤 5] 选择 patch.xml")
    if not _open_file_dialog_select_and_open_no_navigate(app, programmer_path, "patch"):
        # 若弹窗在其它目录，尝试带路径导航
        if not _open_file_dialog_select_and_open(app, programmer_path, "patch"):
            print("[失败] 未选择 patch 文件")
            sys.exit(1)
    print("  已选择 patch.xml")
    time.sleep(1)

    # ----- 步骤 6: 若 Download 不可点击或出现 Please Select 则 Select Port，OK 不可点击则 adb reboot edl -----
    print("\n[步骤 6] 检查 Download 与端口")
    download_btn = pane.child_window(title="Download", auto_id="btnDownload", control_type="Button")
    need_select_port = not download_btn.is_enabled() or _page_has_text(pane, "Please Select an Existing Port")
    if need_select_port:
        if not download_btn.is_enabled():
            print("  Download 按钮不可点击，点击 Select Port...")
        else:
            print("  发现 Please Select an Existing Port，点击 Select Port...")
        pane = dlg.child_window(auto_id="FireHoseDownloadTab", control_type="Pane")
        select_port_clicked = False
        try:
            btn = dlg.child_window(auto_id="btnSelectPort", control_type="Button")
            if btn.exists():
                btn.click_input()
                select_port_clicked = True
        except Exception:
            pass
        if not select_port_clicked:
            try:
                btn = dlg.child_window(title="Select Port ...", control_type="Button")
                if btn.exists():
                    btn.click_input()
                    select_port_clicked = True
            except Exception:
                pass
        if not select_port_clicked:
            try:
                btn = dlg.child_window(title_re=".*Select.*Port.*", control_type="Button")
                if btn.exists():
                    btn.click_input()
                    select_port_clicked = True
            except Exception:
                pass
        if not select_port_clicked:
            for b in dlg.descendants(control_type="Button"):
                try:
                    if "Select" in (b.window_text() or ""):
                        b.click_input()
                        select_port_clicked = True
                        break
                except Exception:
                    pass
        if not select_port_clicked:
            print("  [失败] 未找到 Select Port 按钮")
            sys.exit(1)
        ok_btn = None
        for wait_attempt in range(10):
            time.sleep(1)
            for w in app.windows():
                ok_btn = _find_ok_button_in_dialog(w)
                if ok_btn:
                    break
            if not ok_btn:
                try:
                    from pywinauto import Desktop
                    for w in Desktop(backend="uia").windows():
                        if w.process_id() == pid:
                            ok_btn = _find_ok_button_in_dialog(w)
                            if ok_btn:
                                break
                except Exception:
                    pass
            if ok_btn:
                break
        if ok_btn:
            if not ok_btn.is_enabled():
                print("  Select Port 弹窗的 OK 按钮不可点击，执行 adb reboot edl...")
                if _is_device_connected():
                    try:
                        subprocess.run(["adb", "reboot", "edl"], timeout=10)
                        print(f"  已执行，等待 {ADB_REBOOT_EDL_WAIT} 秒...")
                        time.sleep(ADB_REBOOT_EDL_WAIT)
                    except Exception as e:
                        print(f"  adb reboot edl 失败: {e}")
                else:
                    print("  [警告] 当前 adb 未检测到在线设备，仍尝试继续等待 9008")

                print("  检查设备是否进入 9008...")
                deadline = time.time() + EDL_9008_DETECT_TIMEOUT_SECONDS
                while time.time() < deadline:
                    if _is_9008_port_ready():
                        print("  已检测到 9008 设备")
                        break
                    left = int(max(0, deadline - time.time()))
                    print(f"  等待 9008 设备出现... 剩余 {left}s")
                    time.sleep(EDL_9008_DETECT_INTERVAL_SECONDS)
                else:
                    print(
                        f"  [失败] 未检测到设备进入 9008（超时 {EDL_9008_DETECT_TIMEOUT_SECONDS}s）"
                    )
                    print("  [失败] 终止刷机：请检查 USB 连接、驱动（QDLoader 9008）或设备按键/供电状态")
                    sys.exit(1)

                for attempt in range(60):
                    time.sleep(5)
                    ok_btn = None
                    for w in app.windows():
                        ok_btn = _find_ok_button_in_dialog(w)
                        if ok_btn:
                            break
                    if ok_btn and ok_btn.is_enabled():
                        print("  OK 按钮已可点击")
                        ok_btn.click_input()
                        break
                    print(f"  等待 OK 按钮可点击 ({attempt + 1}/60)...")
                else:
                    print("  [失败] 等待 OK 按钮超时")
                    sys.exit(1)
            else:
                ok_btn.click_input()
                print("  已点击 OK")
        else:
            print("  [警告] 未找到 OK 按钮，尝试通过按钮文字匹配点击...")
            clicked = False
            for w in app.windows():
                if _click_button_in_dialog(w, ["OK", "确定"]):
                    clicked = True
                    print("  已点击 OK")
                    break
            if not clicked:
                try:
                    from pywinauto import Desktop
                    for w in Desktop(backend="uia").windows():
                        if w.process_id() == pid and _click_button_in_dialog(w, ["OK", "确定"]):
                            clicked = True
                            print("  已点击 OK")
                            break
                except Exception:
                    pass
            if not clicked:
                print("  尝试按 Enter 键确认（OK 通常为默认按钮）...")
                send_keys("{ENTER}")
        time.sleep(1)
        download_btn = pane.child_window(title="Download", auto_id="btnDownload", control_type="Button")

    # ----- 步骤 7: 点击 Download -----
    print("\n[步骤 7] 点击 Download")
    if download_btn.is_enabled():
        download_btn.click_input()
        print("  烧录已启动，请等待...")
    else:
        print("  [失败] Download 按钮不可点击，请检查端口、Programmer、rawprogram、patch 是否已正确配置")
        sys.exit(1)

    # ----- 步骤 8: 等待并检查版本 -----
    wait_sec = POST_DOWNLOAD_WAIT_MINUTES * 60
    print(f"\n[步骤 8] 等待 {POST_DOWNLOAD_WAIT_MINUTES} 分钟...")
    time.sleep(wait_sec)

    print(f"检查设备版本（每 {VERSION_CHECK_INTERVAL_MINUTES} 分钟，超时 {VERSION_CHECK_TIMEOUT_MINUTES} 分钟）...")
    start_time = time.time()
    interval_sec = VERSION_CHECK_INTERVAL_MINUTES * 60
    timeout_sec = VERSION_CHECK_TIMEOUT_MINUTES * 60
    version_matched = False

    while time.time() - start_time < timeout_sec:
        if not _is_device_connected():
            print(f"  设备未连接，{VERSION_CHECK_INTERVAL_MINUTES} 分钟后重试...")
            time.sleep(interval_sec)
            continue
        device_version = _get_device_version()
        if device_version:
            print(f"  设备已连接，当前版本: {device_version}")
            if device_version.strip() == target_version.strip():
                print("\n" + "=" * 60)
                print("刷机成功！版本已匹配")
                print("=" * 60)
                print("刷机成功后执行设备重启...")
                if not _reboot_after_flash_success(timeout_seconds=300):
                    print("[失败] 刷机成功后重启设备失败")
                    sys.exit(1)
                version_matched = True
                break
            print(f"  版本未匹配（目标: {target_version}）")
        else:
            print("  设备已连接但无法获取版本")
        time.sleep(interval_sec)
    else:
        print("\n" + "=" * 60)
        print("刷机失败！设备版本与目标版本不匹配")
        print(f"  目标版本: {target_version}")
        print("=" * 60)

    # ----- 步骤 9: 关闭 QFIL -----
    print("\n[步骤 9] 关闭 QFIL")
    try:
        pid = _get_qfil_pid()
        if pid:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=5)
            print("  已关闭 QFIL")
        else:
            print("  QFIL 未运行")
    except Exception as e:
        print(f"  关闭 QFIL 失败: {e}")

    if not version_matched:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n[错误] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
