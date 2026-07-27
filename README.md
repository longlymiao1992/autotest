# Autotest 自动化测试工程

基于 pytest 的轻量级自动化测试框架，面向 Android/XR 设备的追踪、位姿、性能及稳定性测试，并集成 QFIL 烧录自动化。

---

## 一、工程结构

```
autotest/
├── src/
│   └── autotestlib/           # 测试库
│       ├── android/           # Android 设备相关
│       │   ├── adb.py         # ADB 封装（设备管理、shell、重启等）
│       │   ├── pose.py        # HMD 位姿采集与漂移计算
│       │   ├── controller_tracking.py  # 手柄位姿采集
│       │   ├── hand_tracking.py        # 手部追踪 FPS 采集
│       │   ├── perf.py        # 性能指标（CPU/GPU/内存/FPS）
│       │   └── battery.py     # 电池电量
│       ├── results_logger.py  # 功能用例结果写入 test_result.xlsx
│       ├── stress_report.py   # 压力测试报告
│       ├── perf_report.py     # 性能测试报告
│       └── perf_workflow.py   # 性能采集公共流程
├── testcase/
│   ├── conftest.py            # pytest 钩子、case_log fixture
│   ├── functional/            # 功能测试
│   ├── stress/                # 压力/稳定性测试
│   └── performance/           # 性能测试
├── data/
│   └── presets/
│       └── device_presets.json # 设备 SN、位姿漂移阈值等配置
├── scripts/
│   ├── generate_showcase_report.py  # 生成展示报告
│   ├── generate_smoke_report.py     # 生成冒烟报告
│   ├── prepare_smoke_preset.py      # 同步最新版本并更新 preset
│   └── daily_smoke_watch.py         # RC/DEV 日巡检（有新版本才跑冒烟）
├── results/                    # 测试结果输出目录
├── testcase/smoke/             # 冒烟测试用例
├── qfil_automation.py         # QFIL 烧录自动化脚本
├── pytest.ini                  # pytest 配置
└── pyproject.toml              # 项目依赖
```

---

## 二、测试用例分类

| 标记 | 说明 | 结果输出 |
|------|------|----------|
| `functional` | 功能测试 | test_result.xlsx |
| `stress` | 压力/稳定性测试 | stress_result.xlsx |
| `performance` | 性能指标测试 | performance_result.xlsx |
| `smoke` | 冒烟验收测试 | smoke_result.xlsx / smoke_report.html |
| `slow` | 长耗时用例（如 60s 采样） | - |

### 功能测试 (functional)

- **test_hmd_pose**：HMD 头显位姿采集
- **test_controller_pose**：手柄位姿采集
- **test_hand_tracking**：手部追踪
- **test_hmd_pose_reboot_consistency**：重启后 HMD 位姿一致性
- **test_hmd_pose_screenoff_stability**：息屏后 HMD 位姿稳定性
- **test_trackingservice_restart**：trackingservice 重启
- **test_device_memory / cpu / gpu / fps / battery_change**：设备性能与电量

### 压力测试 (stress)

- **test_trackingservice_reboot_stress**：连续重启后 trackingservice 启动验证
- **test_longrun_tracking_stability**：长时间追踪稳定性
- **test_longrun_hmd_pose / controller_pose / hand_tracking**：长时间位姿/追踪稳定性

### 性能测试 (performance)

- **test_performance_hmd_pose / controller_pose / hand_tracking**：位姿与追踪性能
- **test_performance_metrics_trend**：性能指标趋势

### 冒烟测试 (smoke)

- **test_smoke_acceptance_suite**：17 步冒烟验收（刷机/服务/分辨率/eyebuffer/FPS/刷新率/pose/电量/性能/重启/亮灭屏等）
- 结果写入 `results/smoke/smoke_result.xlsx`（每次运行一个新 sheet，版本号命名）
- 自动生成 `results/smoke/smoke_report.html`
- 自动发送邮件（正文摘要 + 图表，附件含 Excel 与完整 HTML 报告）

---

## 三、运行方式

### 安装依赖

```bash
pip install -e .
```

### 运行全部用例

```bash
pytest
```

### 按标记运行

```bash
pytest -m functional          # 仅功能测试
pytest -m stress              # 仅压力测试
pytest -m smoke               # 仅冒烟测试
pytest -m "functional and not slow"  # 功能测试且排除慢用例
```

### 运行指定用例

```bash
pytest testcase/functional/test_hmd_pose.py
pytest testcase/functional/test_hmd_pose.py -v
```

### 环境变量（可选）

| 变量 | 说明 | 默认 |
|------|------|------|
| `ADB` | ADB 可执行文件路径 | `adb` |
| `HMD_POSE_SAMPLE_SECONDS` | HMD 位姿采样时长(秒) | 60 |
| `STRESS_REBOOT_TIMES` | 压力测试重启次数 | 3 |
| `STRESS_BOOT_TIMEOUT_SECONDS` | 开机等待超时 | 240 |
| `SMOKE_RUN_FLASH` | 强制刷机（1/true） | 空（版本一致则不刷机） |
| `SMOKE_PERF_DROP_FIRST` | 性能统计前丢弃点数 | 10 |
| `SMOKE_SMTP_* / SMOKE_EMAIL_*` | 邮件配置（可覆盖 preset） | 见下文 |

---

## 四、QFIL 烧录自动化

`qfil_automation.py` 用于自动化 Qualcomm QFIL 烧录流程，基于 pywinauto 操作 QFIL 界面。**每步执行后均有验证**，失败会中止并提示。

### 流程步骤

1. 启动 QFIL
2. 点击 Flat Build
3. 点击 Browse：弹窗内输入版本路径，选中 prog_firehose_ddr.elf，按 Enter
4. 点击 Load XML：弹窗内选中 rawprogram.xml，按 Enter（弹窗关闭后自动打开）
5. 新弹窗内选中 patch.xml，按 Enter
6. 若 Download 不可点击：点击 Select Port；若 OK 不可点击：执行 adb reboot edl，等待 OK 可点击后点击 OK
7. 点击 Download
8. 等待后检查设备版本：匹配则刷机成功，不匹配则提示刷机失败
9. 刷机结束后关闭 QFIL

### 运行

```bash
python qfil_automation.py
```

### 可配置参数（脚本顶部）

| 参数 | 说明 |
|------|------|
| `QFIL_PATH` | QFIL 可执行文件路径 |
| `PROGRAMMER_PATH` | Programmer 文件目录 |
| `PROGRAMMER_FILENAME` | Programmer 文件名（如 prog_firehose_ddr） |
| `RAWPROGRAM_FILENAME` | rawprogram 文件名匹配 |
| `PATCH_FILENAME` | patch 文件名匹配 |
| `ADB_REBOOT_EDL_WAIT` | adb reboot edl 后等待秒数 |
| `SKIP_TO_BROWSE` | True 时从 Browse 步骤开始，跳过设备检查与 Flat Build |

### 依赖

```bash
pip install pywinauto
```

---

## 五、配置与结果

### 设备预设 (data/presets/device_presets.json)

```json
{
  "SN": ["设备序列号1", "设备序列号2"],
  "pose_drift_threshold_cm": 1.0,
  "pose_drift_threshold_deg": 1.0,
  "programmer_path": "C:\\workspace\\version\\D3\\D3_DEV_4.5.0.673",
  "smoke_expected_build_id": "D3_DEV_4.5.0.673",
  "smoke_email": {
    "smtp_host": "smtp.exmail.qq.com",
    "smtp_port": 465,
    "smtp_ssl": true,
    "smtp_user": "scm@yvr.cn",
    "smtp_password": "******",
    "from": "scm@yvr.cn",
    "receivers": ["miaowei@yvr.cn"]
  }
}
```

- `SN`：指定设备序列号列表（空则自动选择已连接设备）
- `pose_drift_threshold_cm/deg`：位姿漂移判定阈值
- `programmer_path / smoke_expected_build_id`：冒烟刷机与版本校验目标
- `smoke_email`：邮件配置（也可用环境变量覆盖）

### 版本预设同步（RC/DEV）

```bash
# DEV 最新版本 -> 拷贝/解压 -> 更新 preset
python scripts/prepare_smoke_preset.py --dev-root "\\\\192.168.9.116\\sw\\Img\\D3\\DEV"

# RC 最新版本 -> 拷贝/解压 -> 更新 preset
python scripts/prepare_smoke_preset.py --dev-root "\\\\192.168.9.116\\sw\\Img\\D3\\3.Pre_RC\\ToC"
```

### 日巡检（有新版本才跑）

```bash
python scripts/daily_smoke_watch.py
```

脚本会分别比对 `latest_D3_DEV_version.txt` 和 `latest_D3_RC_version.txt`，检测到新版本才触发一次冒烟。

### 结果输出

- **results/test_result.xlsx**：功能用例结果
- **results/stress_result.xlsx**：压力测试结果
- **results/performance_result.xlsx**：性能测试结果
- **results/showcase_report.html**：展示报告（pytest 结束后自动刷新，中文界面）
- **results/smoke/smoke_result.xlsx**：冒烟结果（按版本分 sheet）
- **results/smoke/smoke_report.html**：冒烟 HTML 报告（中文界面）
- **results/smoke/smoke_perf_record.json**：冒烟本次性能记录
- **results/skip_reasons.log**：跳过用例及原因

报告语言已固定为中文（`html lang="zh-CN"`）。重新生成即可生效：

```bash
python3 scripts/generate_showcase_report.py
python3 scripts/generate_smoke_report.py
```

手机主屏快捷方式（PWA）：用 HTTP 打开报告页（不要用 `file://`），在浏览器菜单选择「添加到主屏幕 / 安装应用」。

---

## 六、依赖

- Python >= 3.10
- pytest >= 8.0
- openpyxl >= 3.1
- pywinauto（仅 QFIL 自动化需要）

---

## 七、快速开始

1. 连接 Android/XR 设备并开启 USB 调试
2. 安装：`pip install -e .`
3. 运行功能测试：`pytest -m functional`
4. 运行冒烟：`pytest -m smoke`
5. 查看报告：打开 `results/showcase_report.html` / `results/smoke/smoke_report.html`
