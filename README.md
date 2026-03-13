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
│   └── generate_showcase_report.py  # 生成展示报告
├── results/                    # 测试结果输出目录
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

---

## 四、QFIL 烧录自动化

`qfil_automation.py` 用于自动化 Qualcomm QFIL 烧录流程，基于 pywinauto 操作 QFIL 界面。

### 流程步骤

1. 启动 QFIL（若未运行）
2. 检查 ADB 设备，若有则执行 `adb reboot edl`
3. 选择 Flat Build
4. 点击 Browse，定位到 Programmer 路径并选择 prog_firehose_ddr
5. 点击 Load XML，选择 rawprogram 文件
6. 双击 Patch 列，选择 patch 文件
7. 点击 Download 开始烧录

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
  "pose_drift_threshold_deg": 1.0
}
```

- `SN`：指定设备序列号列表（空则自动选择已连接设备）
- `pose_drift_threshold_cm/deg`：位姿漂移判定阈值

### 结果输出

- **results/test_result.xlsx**：功能用例结果
- **results/stress_result.xlsx**：压力测试结果
- **results/performance_result.xlsx**：性能测试结果
- **results/showcase_report.html**：展示报告（pytest 结束后自动刷新）
- **results/skip_reasons.log**：跳过用例及原因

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
4. 查看报告：打开 `results/showcase_report.html`
