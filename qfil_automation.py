"""
QFIL 自动化脚本 - 完整烧录流程

步骤：
1. 启动 QFIL（若未运行）
2. 检查是否有设备连接，若有则执行 adb reboot edl
3. 选择 Flat Build
4. 点击 Browse 选择 Programmer，双击 prog_firehose_ddr
5. 点击 Load XML，双击选择 rawprogram 文件
6. 双击 Patch 列，选择 patch 文件
7. 点击 Download 按钮
"""
import glob
import os
import subprocess
import sys
import time

# 可配置参数
QFIL_PATH = r"C:\Program Files (x86)\Qualcomm\QPST\bin\QFIL.exe"
PROGRAMMER_PATH = r"C:\workspace\version\D3\D3_4.2.0.154_qfil"
PROGRAMMER_FILENAME = "prog_firehose_ddr"
RAWPROGRAM_PATH = r"C:\workspace\version\D3\D3_4.2.0.154_qfil"
RAWPROGRAM_FILENAME = "rawprogram"  # 匹配 rawprogram0.xml 等
PATCH_PATH = r"C:\workspace\version\D3\D3_4.2.0.154_qfil"
PATCH_FILENAME = "patch"  # 匹配 patch0.xml 等
ADB_REBOOT_EDL_WAIT = 10  # adb reboot edl 后等待秒数
SKIP_TO_BROWSE = False  # True=从点击 Browse 开始执行（跳过设备检查、Flat Build）

try:
    from pywinauto import Application
    from pywinauto.keyboard import send_keys
except ImportError:
    subprocess.run([sys.executable, "-m", "pip", "install", "pywinauto", "-q"])
    from pywinauto import Application
    from pywinauto.keyboard import send_keys


def get_qfil_pid():
    """获取 QFIL 进程 ID"""
    result = subprocess.run(
        ["powershell", "-c", "(Get-Process -Name QFIL -ErrorAction SilentlyContinue).Id"],
        capture_output=True, text=True
    )
    pid_str = result.stdout.strip()
    return int(pid_str) if pid_str else None


def start_qfil():
    """启动 QFIL"""
    subprocess.Popen([QFIL_PATH])
    print("已启动 QFIL，等待窗口加载...")
    for _ in range(30):
        time.sleep(1)
        pid = get_qfil_pid()
        if pid:
            time.sleep(2)  # 额外等待界面完全加载
            return pid
    raise RuntimeError("QFIL 启动超时")


def check_device_and_reboot_edl():
    """检查是否有 ADB 设备连接，若有则执行 adb reboot edl"""
    try:
        result = subprocess.run(
            ["adb", "devices"],
            capture_output=True, text=True, timeout=5
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        print(f"      ADB 不可用或超时: {e}")
        return False
    lines = result.stdout.strip().splitlines()
    # 跳过首行 "List of devices attached"
    devices = [l for l in lines[1:] if l.strip() and "device" in l and "unauthorized" not in l]
    if not devices:
        print("      未检测到 ADB 设备，跳过 reboot edl")
        return False
    print(f"      检测到 {len(devices)} 个设备，执行 adb reboot edl...")
    try:
        subprocess.run(["adb", "reboot", "edl"], timeout=10)
    except Exception as e:
        print(f"      adb reboot edl 执行失败: {e}")
        return False
    print(f"      已执行，等待 {ADB_REBOOT_EDL_WAIT} 秒...")
    time.sleep(ADB_REBOOT_EDL_WAIT)
    return True


def find_matching_file(path, filename):
    """在目录中查找匹配的文件名，返回完整文件名"""
    if not os.path.isdir(path):
        return filename
    for f in os.listdir(path):
        if filename.lower() in f.lower():
            return f
    return filename


def navigate_and_select_file(app, path, filename, navigate_to_path=True):
    """在 QFIL 的文件对话框中定位到指定路径（可选），并双击指定文件"""
    full_filename = find_matching_file(path, filename) if path else filename
    for attempt in range(15):
        time.sleep(0.5)
        # 同时检查 app 子窗口和 Desktop 上的所有窗口（文件对话框可能独立）
        dialogs_to_check = []
        for dlg in app.windows():
            try:
                for c in dlg.children():
                    if "32770" in c.class_name():
                        dialogs_to_check.append(c)
            except Exception:
                pass
        try:
            from pywinauto import Desktop
            for w in Desktop(backend="uia").windows():
                if "32770" in w.class_name():
                    dialogs_to_check.append(w)
        except Exception:
            pass
        for file_dialog in dialogs_to_check:
            try:
                file_dialog.set_focus()
                time.sleep(0.3)
                # 定位到路径（仅当 navigate_to_path=True 时）
                if navigate_to_path and path:
                    send_keys("^l")
                    time.sleep(0.3)
                    send_keys(path)
                    time.sleep(0.3)
                    send_keys("{ENTER}")
                    time.sleep(2)  # 等待目录加载
                else:
                    time.sleep(1)  # 等待对话框就绪
                # 方法1: 查找 ListItem/DataItem 并双击
                for ctrl_type in ("ListItem", "DataItem"):
                    try:
                        for item in file_dialog.descendants(control_type=ctrl_type):
                            try:
                                name = item.window_text()
                                if full_filename.lower() in name.lower() or filename.lower() in name.lower():
                                    item.double_click_input()
                                    return True
                            except Exception:
                                pass
                    except Exception:
                        pass
                # 方法2: win32 后端查找 SysListView32
                try:
                    win_desktop = Desktop(backend="win32")
                    for w in win_desktop.windows():
                        if "32770" in w.class_name():
                            try:
                                lv = w.child_window(class_name="SysListView32")
                                items = lv.item_texts()
                                for i, txt in enumerate(items):
                                    if full_filename.lower() in txt.lower() or filename.lower() in txt.lower():
                                        lv.item(i).double_click()
                                        return True
                            except Exception:
                                pass
                except Exception:
                    pass
                # 方法3: 在文件名框输入完整路径（仅当有 path 时）
                if path and os.path.isdir(path):
                    try:
                        for edit in file_dialog.descendants(control_type="Edit"):
                            try:
                                edit.set_focus()
                                edit.set_edit_text(os.path.join(path, full_filename))
                                time.sleep(0.2)
                                send_keys("{ENTER}")
                                return True
                            except Exception:
                                pass
                    except Exception:
                        pass
                # 方法4: 键盘输入筛选后回车
                send_keys(full_filename)
                time.sleep(0.5)
                send_keys("{ENTER}")
                return True
            except Exception:
                pass
    return False


def main():
    print("=" * 50)
    print("QFIL 自动化脚本")
    print("=" * 50)

    # 步骤 1: 启动或连接 QFIL
    pid = get_qfil_pid()
    if not pid:
        pid = start_qfil()
    else:
        print(f"QFIL 已运行 (PID: {pid})")
    print(f"QFIL PID: {pid}\n")

    app = Application(backend="uia").connect(process=pid)
    dlg = app.window(title_re=".*")
    pane = dlg.child_window(auto_id="FireHoseDownloadTab", control_type="Pane")

    step = 1
    if not SKIP_TO_BROWSE:
        # 步骤 2: 检查设备并执行 adb reboot edl
        print("[1/7] 检查设备连接...")
        try:
            check_device_and_reboot_edl()
        except Exception as e:
            print(f"      检查失败: {e}")
        print("      完成\n")
        step = 2

        # 步骤 3: 选择 Flat Build
        print("[2/7] 选择 Flat Build...")
        rb = pane.child_window(title="Flat Build", auto_id="radioFlatBuild", control_type="RadioButton")
        rb.click_input()
        time.sleep(0.5)
        print("      完成\n")
        step = 3

    # 步骤 4: 点击 Browse 选择 Programmer
    print("[3/7] 点击 Browse 选择 Programmer...")
    btn = pane.child_window(title="Browse ...", auto_id="btnBrowseProgrammer", control_type="Button")
    btn.click_input()
    time.sleep(1.5)

    # 步骤 5: 在文件对话框中定位路径并双击 prog_firehose_ddr
    print("[4/7] 在对话框中定位并双击 prog_firehose_ddr...")
    if navigate_and_select_file(app, PROGRAMMER_PATH, PROGRAMMER_FILENAME):
        print(f"      已选择: {PROGRAMMER_FILENAME}")
    else:
        print("      未找到文件对话框，请手动选择 Programmer 文件")
    time.sleep(1)
    print("      完成\n")

    # 步骤 6: 点击 Load XML，选择 rawprogram 文件
    print("[5/7] 点击 Load XML，选择 rawprogram 文件...")
    load_btn = pane.child_window(title="Load XML ...", auto_id="btnBrowseImageRawProgram", control_type="Button")
    load_btn.click_input()
    time.sleep(1)
    if navigate_and_select_file(app, RAWPROGRAM_PATH, RAWPROGRAM_FILENAME, navigate_to_path=False):
        print(f"      已选择: {RAWPROGRAM_FILENAME}")
    else:
        print("      未找到文件对话框，请手动选择 rawprogram 文件")
    time.sleep(1)
    print("      完成\n")

    # 步骤 7: 双击 Patch 列，选择 patch 文件
    print("[6/7] 双击 Patch 列，选择 patch 文件...")
    table = pane.child_window(title="DataGridView", auto_id="qualTable", control_type="Table")
    patch_header = table.child_window(title="Patch", control_type="Header")
    patch_header.double_click_input()
    time.sleep(1)
    if navigate_and_select_file(app, PATCH_PATH, PATCH_FILENAME, navigate_to_path=False):
        print(f"      已选择: {PATCH_FILENAME}")
    else:
        print("      未找到文件对话框，请手动选择 patch 文件")
    time.sleep(1)
    print("      完成\n")

    # 步骤 8: 点击 Download 按钮
    print("[7/7] 点击 Download 按钮...")
    download_btn = pane.child_window(title="Download", auto_id="btnDownload", control_type="Button")
    download_btn.click_input()
    print("      完成")

    print("\n" + "=" * 50)
    print("自动化流程完成")
    print("=" * 50)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n错误: {e}")
        sys.exit(1)
