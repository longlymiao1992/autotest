from __future__ import annotations

import datetime as dt
import html
import sys
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pwa_assets import pwa_head_tags, write_pwa_assets  # noqa: E402

RESULTS_DIR = ROOT / "results"
SMOKE_DIR = RESULTS_DIR / "smoke"
SMOKE_RESULT_FILE = SMOKE_DIR / "smoke_result.xlsx"
SMOKE_PERF_RECORD_FILE = SMOKE_DIR / "smoke_perf_record.json"
OUTPUT_FILE = SMOKE_DIR / "smoke_report.html"


def esc(text: object) -> str:
    return html.escape("" if text is None else str(text))


def read_smoke_rows() -> list[dict]:
    if not SMOKE_RESULT_FILE.exists():
        return []
    wb = load_workbook(SMOKE_RESULT_FILE, data_only=True)
    if not wb.sheetnames:
        return []
    # 最新运行 sheet 在最前（写入时 index=0）
    ws = wb[wb.sheetnames[0]]
    rows: list[dict] = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not any(r):
            continue
        # 兼容两种格式：
        # A: [time, build, title, outcome, data, run_id]
        # B: [time, build, idx, title, outcome, data, run_id]
        has_idx = len(r) >= 7 and isinstance(r[2], (int, float))
        rows.append(
            {
                "time": r[0],
                "build_id": r[1],
                "index": r[2] if has_idx else None,
                "title": r[3] if has_idx else r[2],
                "outcome": r[4] if has_idx else r[3],
                "data": r[5] if has_idx else r[4],
                "run_id": (r[6] if has_idx and len(r) > 6 else (r[5] if len(r) > 5 else "")) or "",
            }
        )
    return rows


def read_smoke_perf_record() -> dict:
    if not SMOKE_PERF_RECORD_FILE.exists():
        return {}
    try:
        import json

        data = json.loads(SMOKE_PERF_RECORD_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def svg_line(values: list[float], width: int = 420, height: int = 140, color: str = "#4f7cff") -> str:
    if not values:
        return (
            f'<svg viewBox="0 0 {width} {height}" class="chart">'
            f'<text x="10" y="24" fill="#9fb0d9">暂无数据</text></svg>'
        )
    vmin, vmax = 0.0, max(values)
    if vmax == vmin:
        vmax = vmin + 1.0
    pts = []
    for i, v in enumerate(values):
        x = 10 + (width - 20) * (i / max(len(values) - 1, 1))
        y = 10 + (height - 20) * (1 - ((v - vmin) / (vmax - vmin)))
        pts.append(f"{x:.2f},{y:.2f}")
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" ry="8" fill="#0f1730" />'
        f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2.5" />'
        f'<text x="10" y="{height - 8}" fill="#9fb0d9" font-size="11">最小={vmin:.2f} 最大={vmax:.2f}</text>'
        "</svg>"
    )


def svg_two_lines(
    v1: list[float],
    v2: list[float],
    *,
    width: int = 420,
    height: int = 140,
    color1: str = "#fbbf24",
    color2: str = "#f472b6",
    label1: str = "CPU",
    label2: str = "GPU",
) -> str:
    if not v1 and not v2:
        return (
            f'<svg viewBox="0 0 {width} {height}" class="chart">'
            f'<text x="10" y="24" fill="#9fb0d9">暂无数据</text></svg>'
        )
    all_vals = [*v1, *v2] if (v1 and v2) else (v1 or v2)
    vmin, vmax = 0.0, max(all_vals)
    if vmax == vmin:
        vmax = vmin + 1.0

    def _pts(vals: list[float]) -> str:
        if not vals:
            return ""
        pts = []
        for i, v in enumerate(vals):
            x = 10 + (width - 20) * (i / max(len(vals) - 1, 1))
            y = 10 + (height - 20) * (1 - ((v - vmin) / (vmax - vmin)))
            pts.append(f"{x:.2f},{y:.2f}")
        return " ".join(pts)

    p1 = _pts(v1)
    p2 = _pts(v2)
    legend = f"{label1}/{label2}"
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" ry="8" fill="#0f1730" />'
        f'<polyline points="{p1}" fill="none" stroke="{color1}" stroke-width="2.5" />'
        f'<polyline points="{p2}" fill="none" stroke="{color2}" stroke-width="2.5" />'
        f'<text x="10" y="18" fill="#cbd5e1" font-size="11">{esc(legend)}</text>'
        f'<text x="10" y="{height - 8}" fill="#9fb0d9" font-size="11">最小={vmin:.2f} 最大={vmax:.2f}</text>'
        "</svg>"
    )


def svg_multi_lines(
    series: list[tuple[str, list[float], str]],
    *,
    width: int = 420,
    height: int = 160,
) -> str:
    valid = [(name, vals, color) for name, vals, color in series if vals]
    if not valid:
        return (
            f'<svg viewBox="0 0 {width} {height}" class="chart">'
            f'<text x="10" y="24" fill="#9fb0d9">暂无数据</text></svg>'
        )
    all_vals: list[float] = []
    for _, vals, _ in valid:
        all_vals.extend(vals)
    vmin, vmax = 0.0, max(all_vals)
    if vmax == vmin:
        vmax = vmin + 1.0

    def _pts(vals: list[float]) -> str:
        pts = []
        for i, v in enumerate(vals):
            x = 10 + (width - 20) * (i / max(len(vals) - 1, 1))
            y = 10 + (height - 26) * (1 - ((v - vmin) / (vmax - vmin)))
            pts.append(f"{x:.2f},{y:.2f}")
        return " ".join(pts)

    lines = []
    legend = []
    for idx, (name, vals, color) in enumerate(valid):
        lines.append(
            f'<polyline points="{_pts(vals)}" fill="none" stroke="{color}" stroke-width="2.3" />'
        )
        legend.append(
            f'<text x="{10 + idx * 135}" y="16" fill="{color}" font-size="11">{esc(name)}</text>'
        )

    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" ry="8" fill="#0f1730" />'
        f"{''.join(lines)}"
        f"{''.join(legend)}"
        f'<text x="10" y="{height - 8}" fill="#9fb0d9" font-size="11">最小={vmin:.2f} 最大={vmax:.2f}</text>'
        "</svg>"
    )


def render_report() -> str:
    all_rows = read_smoke_rows()
    run_ids = [r["run_id"] for r in all_rows if r.get("run_id")]
    latest_run_id = max(run_ids) if run_ids else ""
    # 新结构下单 sheet 就是本次；旧结构保留 run_id 过滤逻辑
    rows = [r for r in all_rows if r.get("run_id") == latest_run_id] if latest_run_id and len(set(run_ids)) > 1 else all_rows

    total = len(rows)
    passed = sum(1 for r in rows if r["outcome"] == "通过")
    failed = sum(1 for r in rows if r["outcome"] == "不通过")
    skipped = sum(1 for r in rows if r["outcome"] == "跳过")
    recorded = sum(1 for r in rows if r["outcome"] == "记录")

    table_rows = []
    for r in sorted(rows, key=lambda x: int(x.get("index") or 0) if x.get("index") is not None else 9999):
        cls = "ok" if r["outcome"] == "通过" else ("bad" if r["outcome"] == "不通过" else ("rec" if r["outcome"] == "记录" else "skip"))
        table_rows.append(
            "<tr>"
            f"<td>{esc(r.get('index') if r.get('index') is not None else '')}</td>"
            f"<td>{esc(r['title'])}</td>"
            f"<td><span class='tag {cls}'>{esc(r['outcome'])}</span></td>"
            f"<td>{esc(r['data'])}</td>"
            "</tr>"
        )

    perf_rec = read_smoke_perf_record()
    perf_block = ""
    if perf_rec:
        latest_cpu_gpu_img = str(perf_rec.get("cpu_gpu_image") or "")
        latest_fps_img = str(perf_rec.get("fps_image") or "")

        def _img_html(p: str) -> str:
            if not p:
                return ""
            pp = Path(p)
            # smoke_report.html 位于 results/smoke/，图片位于 results/smoke/charts/
            rel = pp.name if pp.parent.name != "charts" else f"charts/{pp.name}"
            return f"<img class='chart-img' src='{esc(rel)}' alt='{esc(pp.name)}' />"
        perf_block = (
            "<div class='panel'>"
            "<h3>本次 1 分钟性能图</h3>"
            f"<p class='muted'>版本：{esc(perf_rec.get('build_id'))} @ {esc(perf_rec.get('saved_at'))}</p>"
            "<div class='charts'>"
            f"<div><h4>CPU&GPU（60s）</h4>{_img_html(latest_cpu_gpu_img) or '暂无图片'}</div>"
            f"<div><h4>FPS（60s）</h4>{_img_html(latest_fps_img) or '暂无图片'}</div>"
            "</div>"
            "</div>"
        )

    generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    write_pwa_assets(
        SMOKE_DIR,
        name="冒烟测试报告",
        short_name="冒烟报告",
        start_url="./smoke_report.html",
        description="冒烟测试报告（中文）",
    )
    pwa_tags = pwa_head_tags(app_title="冒烟报告")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="content-language" content="zh-CN" />
  <title>冒烟测试报告</title>
{pwa_tags}
  <style>
    body {{ margin: 0; background: linear-gradient(180deg,#0b1020,#0f1630); color: #e8eefc; font-family: "Segoe UI","PingFang SC",sans-serif; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; }}
    .panel {{ background: #121a2f; border: 1px solid #273659; border-radius: 14px; padding: 14px; margin-top: 12px; box-shadow: 0 8px 24px rgba(0,0,0,.28); }}
    .cards {{ display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); gap: 12px; margin-top: 12px; }}
    .card {{ background: #0f1730; border: 1px solid #273659; border-radius: 10px; padding: 10px; box-shadow: inset 0 1px 0 rgba(255,255,255,.04); }}
    .k {{ color: #9fb0d9; font-size: 13px; }} .v {{ margin-top: 6px; font-size: 26px; font-weight: 700; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
    th,td {{ border-bottom: 1px solid #273659; padding: 8px; text-align: left; font-size: 13px; vertical-align: top; }}
    th {{ background: rgba(79,124,255,.12); position: sticky; top: 0; }}
    .tag {{ border-radius: 999px; font-size: 12px; padding: 3px 8px; }}
    .ok {{ background: rgba(22,163,74,.18); color: #86efac; }}
    .bad {{ background: rgba(220,38,38,.18); color: #fca5a5; }}
    .skip {{ background: rgba(202,138,4,.2); color: #fde68a; }}
    .rec {{ background: rgba(3,102,214,.2); color: #93c5fd; }}
    .muted {{ color: #9fb0d9; }}
    .charts {{ display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; margin-top: 10px; }}
    .chart {{ width: 100%; height: auto; border: 1px solid #202d4d; border-radius: 10px; }}
    .chart-img {{ width: 100%; height: auto; border: 1px solid #202d4d; border-radius: 10px; background: #fff; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="panel">
      <h1>冒烟测试报告</h1>
      <p class="muted">生成时间：{esc(generated_at)} | 运行ID：{esc(latest_run_id or "无")} | 仅展示冒烟用例结果</p>
      <div class="cards">
        <div class="card"><div class="k">总项数</div><div class="v">{total}</div></div>
        <div class="card"><div class="k">通过</div><div class="v">{passed}</div></div>
        <div class="card"><div class="k">不通过</div><div class="v">{failed}</div></div>
        <div class="card"><div class="k">跳过</div><div class="v">{skipped}</div></div>
        <div class="card"><div class="k">记录</div><div class="v">{recorded}</div></div>
      </div>
    </div>
    <div class="panel">
      <h3>冒烟用例结果（本次）</h3>
      <table>
        <thead><tr><th>序号</th><th>测试标题</th><th>测试结果</th><th>测试数据</th></tr></thead>
        <tbody>{''.join(table_rows) if table_rows else '<tr><td colspan="4">暂无数据</td></tr>'}</tbody>
      </table>
    </div>
    {perf_block}
  </div>
</body>
</html>
"""


def main() -> None:
    OUTPUT_FILE.write_text(render_report(), encoding="utf-8")
    print(f"Smoke report generated: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
