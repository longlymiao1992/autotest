from __future__ import annotations

import datetime as dt
import html
import os
import sys
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pwa_assets import pwa_head_tags, write_pwa_assets  # noqa: E402

RESULTS_DIR = ROOT / "results"
TEST_RESULT_FILE = RESULTS_DIR / "test_result.xlsx"
PERF_RESULT_FILE = RESULTS_DIR / "performance_result.xlsx"
STRESS_RESULT_FILE = RESULTS_DIR / "stress_result.xlsx"
SMOKE_PERF_RECORD_FILE = RESULTS_DIR / "smoke" / "smoke_perf_record.json"
OUTPUT_FILE = RESULTS_DIR / "showcase_report.html"
AUTO_REFRESH_SECONDS = max(5, int(os.environ.get("SHOWCASE_REPORT_REFRESH_SECONDS", "15")))


def esc(text: object) -> str:
    return html.escape("" if text is None else str(text))


def read_test_results() -> list[dict]:
    if not TEST_RESULT_FILE.exists():
        return []
    wb = load_workbook(TEST_RESULT_FILE, data_only=True)
    rows: list[dict] = []
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        for r in ws.iter_rows(min_row=2, values_only=True):
            if not any(r):
                continue
            rows.append(
                {
                    "sheet": sheet,
                    "date": r[0],
                    "index": r[1],
                    "status": (r[2] or "").upper(),
                    "message": r[3] or "",
                    "run_id": (r[4] if len(r) > 4 else "") or "",
                }
            )
    return rows


def read_stress_results() -> list[dict]:
    if not STRESS_RESULT_FILE.exists():
        return []
    wb = load_workbook(STRESS_RESULT_FILE, data_only=True)
    runs: list[dict] = []
    for sheet in wb.sheetnames[:1]:
        ws = wb[sheet]
        run_time = ws["B1"].value
        details = []
        for r in ws.iter_rows(min_row=4, values_only=True):
            if not any(r):
                continue
            details.append(
                {
                    "attempt": r[0],
                    "status": r[1],
                    "pid": r[2],
                    "message": r[3],
                }
            )
        runs.append({"sheet": sheet, "run_time": run_time, "details": details})
    return runs


def read_perf_results() -> list[dict]:
    if not PERF_RESULT_FILE.exists():
        return []
    wb = load_workbook(PERF_RESULT_FILE, data_only=True)
    runs: list[dict] = []
    for sheet in wb.sheetnames[:1]:
        ws = wb[sheet]
        run_time = ws["B1"].value
        summary = {}
        for row in range(4, 8):
            metric = ws.cell(row=row, column=1).value
            if not metric:
                continue
            summary[str(metric)] = {
                "min": ws.cell(row=row, column=2).value,
                "max": ws.cell(row=row, column=3).value,
                "avg": ws.cell(row=row, column=4).value,
            }
        samples = []
        for r in ws.iter_rows(min_row=10, values_only=True):
            if not any(r):
                continue
            # 仅解析标准 PerfStats 明细行：至少 6 列
            if len(r) < 6:
                continue
            samples.append(
                {
                    "idx": r[0],
                    "time": r[1],
                    "fps": r[2],
                    "free_mem_mb": r[3],
                    "cpu_percent": r[4],
                    "gpu_percent": r[5],
                }
            )
        runs.append({"sheet": sheet, "run_time": run_time, "summary": summary, "samples": samples})
    return runs


def read_smoke_perf_record() -> dict:
    if not SMOKE_PERF_RECORD_FILE.exists():
        return {}
    try:
        import json

        data = json.loads(SMOKE_PERF_RECORD_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


STATUS_ZH = {
    "PASSED": "通过",
    "FAILED": "失败",
    "SKIPPED": "跳过",
    "PASS": "通过",
    "FAIL": "失败",
}


def status_label(status: object) -> str:
    raw = str(status or "").strip()
    return STATUS_ZH.get(raw.upper(), raw or "未知")


def svg_line(values: list[float], width: int = 380, height: int = 120, color: str = "#4f7cff") -> str:
    if not values:
        return '<svg viewBox="0 0 380 120" class="chart"><text x="10" y="24" fill="#9fb0d9">暂无数据</text></svg>'
    vmin, vmax = 0.0, max(values)
    if vmax == vmin:
        vmax = vmin + 1.0
    points = []
    n = len(values)
    for i, v in enumerate(values):
        x = 10 + (width - 20) * (i / max(n - 1, 1))
        y = 10 + (height - 20) * (1 - ((v - vmin) / (vmax - vmin)))
        points.append(f"{x:.2f},{y:.2f}")
    poly = " ".join(points)
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" ry="8" fill="#0f1730" />'
        f'<polyline points="{poly}" fill="none" stroke="{color}" stroke-width="2.5" />'
        f'<text x="10" y="{height - 8}" fill="#9fb0d9" font-size="11">最小={vmin:.2f} 最大={vmax:.2f}</text>'
        "</svg>"
    )


def render_report() -> str:
    test_rows = read_test_results()
    stress_runs = read_stress_results()
    perf_runs = read_perf_results()
    smoke_perf_record = read_smoke_perf_record()

    # Only display latest run for functional test_result
    run_ids = [r["run_id"] for r in test_rows if r.get("run_id")]
    latest_run_id = max(run_ids) if run_ids else ""
    if latest_run_id:
        test_rows = [r for r in test_rows if r.get("run_id") == latest_run_id]
    else:
        # Backward compatibility: historical rows without run_id.
        # Keep only the latest record per sheet to approximate "latest run".
        latest_by_sheet: dict[str, dict] = {}
        for r in test_rows:
            sheet = str(r["sheet"])
            prev = latest_by_sheet.get(sheet)
            if prev is None:
                latest_by_sheet[sheet] = r
                continue
            prev_idx = int(prev.get("index") or 0)
            cur_idx = int(r.get("index") or 0)
            if cur_idx >= prev_idx:
                latest_by_sheet[sheet] = r
        test_rows = list(latest_by_sheet.values())

    total = len(test_rows)
    passed = sum(1 for r in test_rows if r["status"] == "PASSED")
    failed = sum(1 for r in test_rows if r["status"] == "FAILED")
    skipped = sum(1 for r in test_rows if r["status"] == "SKIPPED")
    pass_rate = (passed / total * 100.0) if total else 0.0

    test_table_rows = []
    for r in sorted(test_rows, key=lambda x: (str(x["date"]), str(x["sheet"]), int(x["index"] or 0))):
        status_cls = {
            "PASSED": "ok",
            "FAILED": "bad",
            "SKIPPED": "skip",
        }.get(r["status"], "skip")
        test_table_rows.append(
            "<tr>"
            f"<td>{esc(r['sheet'])}</td>"
            f"<td>{esc(r['date'])}</td>"
            f"<td>{esc(r['index'])}</td>"
            f"<td><span class='tag {status_cls}'>{esc(status_label(r['status']))}</span></td>"
            f"<td class='msg'>{esc(r['message'])}</td>"
            "</tr>"
        )

    stress_blocks = []
    for run in stress_runs:
        details_html = []
        for d in run["details"]:
            cls = "ok" if str(d["status"]).upper() == "PASS" else "bad"
            details_html.append(
                "<tr>"
                f"<td>{esc(d['attempt'])}</td>"
                f"<td><span class='tag {cls}'>{esc(status_label(d['status']))}</span></td>"
                f"<td>{esc(d['pid'])}</td>"
                f"<td>{esc(d['message'])}</td>"
                "</tr>"
            )
        total_attempts = len(run["details"])
        pass_count = sum(1 for d in run["details"] if str(d["status"]).upper() == "PASS")
        stress_blocks.append(
            "<div class='panel'>"
            f"<h3>压力测试（本次运行）</h3>"
            f"<p class='muted'>运行时间：{esc(run['run_time'])} | 总次数：{total_attempts} | 通过：{pass_count}</p>"
            "<table><thead><tr><th>次数</th><th>结果</th><th>PID</th><th>说明</th></tr></thead>"
            f"<tbody>{''.join(details_html) if details_html else '<tr><td colspan=4>无数据</td></tr>'}</tbody></table>"
            "</div>"
        )

    perf_blocks = []
    for run in perf_runs:
        samples = run["samples"]
        fps_values = [float(s["fps"]) for s in samples if s["fps"] is not None]
        mem_values = [float(s["free_mem_mb"]) for s in samples if s["free_mem_mb"] is not None]
        cpu_values = [float(s["cpu_percent"]) for s in samples if s["cpu_percent"] is not None]
        gpu_values = [float(s["gpu_percent"]) for s in samples if s["gpu_percent"] is not None]

        # 次数统计
        sample_count = len(samples)
        count_fps = len(fps_values)
        count_mem = len(mem_values)
        count_cpu = len(cpu_values)
        count_gpu = len(gpu_values)

        summary_rows = []
        for metric, key, cnt in [
            ("FPS", "FPS", count_fps),
            ("可用内存(MB)", "FreeMem(MB)", count_mem),
            ("CPU(%)", "CPU(%)", count_cpu),
            ("GPU(%)", "GPU(%)", count_gpu),
        ]:
            s = run["summary"].get(key, {})
            summary_rows.append(
                "<tr>"
                f"<td>{esc(metric)}</td>"
                f"<td>{esc(s.get('min'))}</td>"
                f"<td>{esc(s.get('avg'))}</td>"
                f"<td>{esc(s.get('max'))}</td>"
                f"<td>{cnt}</td>"
                "</tr>"
            )

        perf_blocks.append(
            "<div class='panel'>"
            f"<h3>性能测试（本次运行）</h3>"
            f"<p class='muted'>运行时间：{esc(run['run_time'])} | 采样总次数：{sample_count} | 有效数据点：FPS({count_fps}) 可用内存({count_mem}) CPU({count_cpu}) GPU({count_gpu})</p>"
            "<table><thead><tr><th>指标</th><th>最小值</th><th>平均值</th><th>最大值</th><th>有效次数</th></tr></thead>"
            f"<tbody>{''.join(summary_rows)}</tbody></table>"
            "<div class='charts'>"
            f"<div><h4>FPS 趋势</h4>{svg_line(fps_values, color='#60a5fa')}</div>"
            f"<div><h4>可用内存趋势</h4>{svg_line(mem_values, color='#34d399')}</div>"
            f"<div><h4>CPU 趋势</h4>{svg_line(cpu_values, color='#fbbf24')}</div>"
            f"<div><h4>GPU 趋势</h4>{svg_line(gpu_values, color='#f472b6')}</div>"
            "</div>"
            "</div>"
        )

    smoke_perf_block = ""
    if smoke_perf_record:
        fps_vals = [float(x) for x in smoke_perf_record.get("fps_series", [])]
        cpu_vals = [float(x) for x in smoke_perf_record.get("cpu_series", [])]
        gpu_vals = [float(x) for x in smoke_perf_record.get("gpu_series", [])]
        smoke_perf_block = (
            "<div class='panel'>"
            "<h3>冒烟当前性能结果</h3>"
            f"<p class='muted'>版本：{esc(smoke_perf_record.get('build_id'))} | 保存时间：{esc(smoke_perf_record.get('saved_at'))}</p>"
            "<div class='charts'>"
            f"<div><h4>FPS</h4>{svg_line(fps_vals, color='#60a5fa')}</div>"
            f"<div><h4>CPU</h4>{svg_line(cpu_vals, color='#fbbf24')}</div>"
            f"<div><h4>GPU</h4>{svg_line(gpu_vals, color='#f472b6')}</div>"
            "</div>"
            "</div>"
        )

    generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    write_pwa_assets(
        RESULTS_DIR,
        name="自动化测试展示报告",
        short_name="测试报告",
        start_url="./showcase_report.html",
        description="自动化测试展示报告（中文）",
    )
    pwa_tags = pwa_head_tags(app_title="测试报告")
    html_text = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="content-language" content="zh-CN" />
  <meta http-equiv="refresh" content="{AUTO_REFRESH_SECONDS}" />
  <title>自动化测试展示报告</title>
{pwa_tags}
  <style>
    :root {{
      --bg: #0b1020;
      --panel: #121a2f;
      --text: #e8eefc;
      --muted: #9fb0d9;
      --line: #273659;
      --ok: #16a34a;
      --bad: #dc2626;
      --skip: #ca8a04;
      --accent: #4f7cff;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: linear-gradient(180deg, #0a0f1e, #0f1630); color: var(--text); font-family: "Segoe UI", "PingFang SC", sans-serif; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; }}
    .hero {{ background: radial-gradient(circle at top right, #1f2b4d, #121a2f); border: 1px solid var(--line); border-radius: 16px; padding: 20px; box-shadow: 0 12px 28px rgba(0,0,0,.3); }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    .muted {{ color: var(--muted); margin: 0; }}
    .cards {{ display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 12px; margin-top: 18px; }}
    .card {{ background: #0f1730; border: 1px solid var(--line); border-radius: 12px; padding: 14px; }}
    .card .k {{ color: var(--muted); font-size: 13px; }}
    .card .v {{ margin-top: 8px; font-size: 28px; font-weight: 700; }}
    .section {{ margin-top: 20px; }}
    .panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px; margin-top: 12px; }}
    h2 {{ margin: 0 0 10px; font-size: 21px; }}
    h3 {{ margin: 0 0 6px; font-size: 18px; }}
    h4 {{ margin: 0 0 6px; color: var(--muted); font-size: 14px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
    th, td {{ border-bottom: 1px solid var(--line); padding: 8px 10px; text-align: left; font-size: 13px; vertical-align: top; }}
    th {{ color: #c8d5f7; background: rgba(79,124,255,.08); }}
    td.msg {{ max-width: 560px; word-break: break-word; }}
    .tag {{ border-radius: 999px; font-size: 12px; padding: 3px 8px; }}
    .ok {{ background: rgba(22,163,74,.18); color: #86efac; }}
    .bad {{ background: rgba(220,38,38,.18); color: #fca5a5; }}
    .skip {{ background: rgba(202,138,4,.2); color: #fde68a; }}
    .charts {{ display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; margin-top: 12px; }}
    .chart {{ width: 100%; height: auto; border: 1px solid #202d4d; border-radius: 10px; }}
    @media (max-width: 980px) {{
      .cards {{ grid-template-columns: repeat(2,minmax(0,1fr)); }}
      .charts {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="hero">
      <h1>自动化测试展示报告</h1>
      <p class="muted">生成时间：{esc(generated_at)} | 本次运行ID：{esc(latest_run_id or '无')} | 仅显示本次运行结果 | 页面自动刷新：{AUTO_REFRESH_SECONDS}s</p>
      <div class="cards">
        <div class="card"><div class="k">功能用例总记录</div><div class="v">{total}</div></div>
        <div class="card"><div class="k">通过率</div><div class="v">{pass_rate:.1f}%</div></div>
        <div class="card"><div class="k">失败数</div><div class="v">{failed}</div></div>
        <div class="card"><div class="k">跳过数</div><div class="v">{skipped}</div></div>
      </div>
    </div>

    <div class="section">
      <h2>功能测试结果（本次运行）</h2>
      <div class="panel">
        <table>
          <thead><tr><th>用例Sheet</th><th>日期</th><th>次数</th><th>结果</th><th>测试信息</th></tr></thead>
          <tbody>
            {''.join(test_table_rows) if test_table_rows else '<tr><td colspan="5">暂无数据</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>

    <div class="section">
      <h2>性能测试结果（本次运行）</h2>
      {''.join(perf_blocks) if perf_blocks else '<div class="panel">暂无性能数据</div>'}
      {smoke_perf_block}
    </div>

    <div class="section">
      <h2>压力测试结果（本次运行）</h2>
      {''.join(stress_blocks) if stress_blocks else '<div class="panel">暂无压力测试数据</div>'}
    </div>
  </div>
</body>
</html>
"""
    return html_text


def main() -> None:
    html_text = render_report()
    OUTPUT_FILE.write_text(html_text, encoding="utf-8")
    print(f"Report generated: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()

