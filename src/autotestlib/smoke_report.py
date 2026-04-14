from __future__ import annotations

import datetime as _dt
import base64
import json
import os
import re
import smtplib
import subprocess
import sys
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _smoke_xlsx_path() -> Path:
    p = _project_root() / "results" / "smoke_result.xlsx"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _smoke_perf_history_path() -> Path:
    p = _project_root() / "results" / "smoke_perf_history.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


_SMOKE_HEADERS = ["测试时间", "测试版本", "测试标题", "测试结果", "测试数据", "运行ID"]
_DEFAULT_SMOKE_TITLE_MAP: dict[int, str] = {
    1: "QFIL刷机",
    2: "风扇启动",
    3: "Trackingservice启动",
    4: "Spatialhome启动",
    5: "屏幕分辨率",
    6: "eyebuffer",
    7: "VST帧率",
    8: "屏幕刷新率",
    9: "上屏帧率",
    10: "手势开关",
    11: "眼动开关",
    12: "头显pose偏移量",
    13: "电量变化",
    14: "性能数据",
    15: "重启",
    16: "亮灭屏",
    17: "休眠唤醒",
}


def _sanitize_sheet_title(name: str) -> str:
    bad = '[]:*?/\\'
    s = "".join("_" if ch in bad else ch for ch in (name or "Smoke")).strip()
    return (s or "Smoke")[:31]


def _resolve_run_sheet_name(wb, build_id: str) -> str:
    """
    每次测试单独一个 sheet，sheet 名以版本号为基础。
    若同版本重复运行，按 _2/_3 递增。
    """
    base = _sanitize_sheet_title(build_id or "Smoke")
    if base not in wb.sheetnames:
        return base
    i = 2
    while True:
        cand = _sanitize_sheet_title(f"{base}_{i}")
        if cand not in wb.sheetnames:
            return cand
        i += 1


def _infer_template_headers(wb) -> list[object]:
    """
    读取用户当前表格的首行作为模板（保留空列），没有则回退默认格式。
    目标默认列：测试时间, 测试版本, 序号, 测试标题, 测试结果, 备注说明, 运行ID
    """
    if wb.sheetnames:
        ws0 = wb[wb.sheetnames[0]]
        if ws0.max_row >= 1:
            vals = [ws0.cell(1, c).value for c in range(1, ws0.max_column + 1)]
            if any(v is not None for v in vals):
                return vals
    return ["测试时间", "测试版本", "序号", "测试标题", "测试结果", "备注说明", "运行ID"]


def _load_smoke_template_map(wb) -> dict[int, tuple[str, str]]:
    """
    从名为 Smoke 的模板页加载：
    - 序号(第3列)
    - 测试标题(第4列)
    - 备注说明(第6列)
    """
    if "Smoke" not in wb.sheetnames:
        # 模板页丢失时，仍使用约定标题，避免回退到运行时标题。
        return {k: (v, "") for k, v in _DEFAULT_SMOKE_TITLE_MAP.items()}
    ws = wb["Smoke"]
    out: dict[int, tuple[str, str]] = {}
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r or len(r) < 6:
            continue
        idx_raw = r[2]
        title = str(r[3] or "").strip()
        desc = str(r[5] or "").strip()
        try:
            idx = int(idx_raw)
        except (TypeError, ValueError):
            continue
        if not title:
            continue
        out[idx] = (title, desc)
    # 即使 Smoke 模板中缺项，也用默认标题补齐。
    for k, v in _DEFAULT_SMOKE_TITLE_MAP.items():
        out.setdefault(k, (v, ""))
    return out


def _normalize_runtime_title(title: str) -> str:
    """
    回退到运行时标题时，去掉前缀序号（如 `1.xxx` / `12. xxx`）。
    """
    s = str(title or "").strip()
    s = re.sub(r"^\s*\d+\s*\.\s*", "", s)
    return s.strip()


def append_smoke_rows(
    build_id: str,
    run_id: str,
    rows: list[tuple[str, str, str]],
) -> tuple[Path, list[tuple[str, str, str]]]:
    """
    追加冒烟步骤到 results/smoke_result.xlsx。
    每行输入: (运行时标题[仅作占位], 测试结果[通过/不通过/跳过/记录], 测试数据)
    写入 Excel 的「测试标题」一律以 Smoke 模板页为准；无模板时回退为运行时标题。
    返回: (xlsx路径, 供报告/邮件用的行列表，标题已为模板值，第三列仍为运行时测试数据)
    """
    path = _smoke_xlsx_path()
    if path.exists():
        wb = load_workbook(path)
        headers = _infer_template_headers(wb)
        template_map = _load_smoke_template_map(wb)
    else:
        wb = Workbook()
        # 移除默认 Sheet，避免污染排序
        if "Sheet" in wb.sheetnames and len(wb.sheetnames) == 1:
            wb.remove(wb["Sheet"])
        headers = _infer_template_headers(wb)
        template_map = {}

    sheet_name = _resolve_run_sheet_name(wb, build_id)
    ws = wb.create_sheet(title=sheet_name, index=0)  # 最新放最前
    ws.append(headers)

    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    idx = 1
    report_rows: list[tuple[str, str, str]] = []
    for title, outcome, data in rows:
        tpl = template_map.get(idx)
        data_s = str(data).strip()
        if tpl:
            title_to_write, desc_from_tpl = tpl
        else:
            title_to_write = _normalize_runtime_title(str(title))
            desc_from_tpl = data_s
            print(f"WARN: smoke template missing for idx={idx}, fallback to generated text")

        # 说明列优先写入本行运行时文案（与各步骤约定展示句式一致），空则回退模板
        desc_to_write = data_s or desc_from_tpl

        # 按你当前格式：时间, 版本, 序号, 标题, 结果, 说明, 运行ID
        ws.append([ts, build_id, idx, title_to_write, outcome, desc_to_write, run_id])
        report_rows.append((title_to_write, outcome, data))
        idx += 1
    wb.save(path)
    return path, report_rows


def load_last_perf_record() -> dict[str, Any] | None:
    path = _smoke_perf_history_path()
    if not path.exists():
        return None
    try:
        arr = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(arr, list) or not arr:
        return None
    last = arr[-1]
    return last if isinstance(last, dict) else None


def append_perf_record(record: dict[str, Any]) -> None:
    path = _smoke_perf_history_path()
    arr: list[Any] = []
    if path.exists():
        try:
            arr = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            arr = []
        if not isinstance(arr, list):
            arr = []
    arr.append(record)
    path.write_text(json.dumps(arr, ensure_ascii=False, indent=2), encoding="utf-8")


def format_perf_diff_summary(current: dict[str, Any], previous: dict[str, Any] | None) -> str:
    if not previous:
        return (
            f"当前: build={current.get('build_id')} fps_avg={current.get('fps_avg')} "
            f"cpu_avg={current.get('cpu_avg')} gpu_avg={current.get('gpu_avg')} "
            f"free_mem_avg_mb={current.get('free_mem_avg_mb')}（无历史记录可比对）"
        )
    def _f(key: str) -> str:
        try:
            c = float(current.get(key, 0) or 0)
            p = float(previous.get(key, 0) or 0)
            d = c - p
            return f"{c:.3f}(上版{p:.3f}, Δ{d:+.3f})"
        except (TypeError, ValueError):
            return f"{current.get(key)} vs {previous.get(key)}"

    return (
        f"fps_avg {_f('fps_avg')}; cpu_avg {_f('cpu_avg')}; gpu_avg {_f('gpu_avg')}; "
        f"free_mem_avg_mb {_f('free_mem_avg_mb')} | 上版build={previous.get('build_id')} @ {previous.get('saved_at')}"
    )


def _preset_email_flat() -> dict[str, str | int | bool]:
    """从 data/presets/device_presets.json 读取 smoke_email（或 smoke_smtp）。"""
    path = _project_root() / "data" / "presets" / "device_presets.json"
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(obj, dict):
        return {}
    m = obj.get("smoke_email") or obj.get("smoke_smtp")
    if not isinstance(m, dict):
        return {}
    host = str(
        m.get("smtp_host") or m.get("mail_host") or m.get("host") or ""
    ).strip()
    user = str(
        m.get("smtp_user") or m.get("mail_user") or m.get("user") or ""
    ).strip()
    password = str(
        m.get("smtp_password") or m.get("mail_pass") or m.get("password") or ""
    ).strip()
    from_addr = str(m.get("from") or m.get("sender") or user or "").strip()
    to_v = m.get("to") or m.get("receivers") or m.get("mail_to")
    if isinstance(to_v, list):
        to_raw = ",".join(str(x).strip() for x in to_v if str(x).strip())
    else:
        to_raw = str(to_v or "").strip()
    port_raw = m.get("smtp_port") or m.get("port") or 465
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 465
    ssl_v = m.get("smtp_ssl")
    if isinstance(ssl_v, bool):
        use_ssl = ssl_v
    elif isinstance(ssl_v, str):
        use_ssl = ssl_v.strip().lower() in ("1", "true", "yes")
    else:
        use_ssl = port == 465
    return {
        "host": host,
        "user": user,
        "password": password,
        "to": to_raw,
        "from": from_addr or user,
        "port": port,
        "use_ssl": use_ssl,
    }


def _smtp_config() -> dict[str, str | int | bool] | None:
    """
    邮件配置：环境变量优先，其次 data/presets/device_presets.json 内 smoke_email，
    最后为腾讯企业邮常用默认值。
    """
    p = _preset_email_flat()
    host = (os.environ.get("SMOKE_SMTP_HOST") or "").strip() or str(p.get("host") or "smtp.exmail.qq.com")
    port_s = (os.environ.get("SMOKE_SMTP_PORT") or "").strip() or str(p.get("port") or "465")
    user = (os.environ.get("SMOKE_SMTP_USER") or "").strip() or str(p.get("user") or "scm@yvr.cn")
    password = (os.environ.get("SMOKE_SMTP_PASSWORD") or "").strip() or str(p.get("password") or "")
    to_raw = (os.environ.get("SMOKE_EMAIL_TO") or "").strip() or str(p.get("to") or "miaowei@yvr.cn")
    from_addr = (os.environ.get("SMOKE_EMAIL_FROM") or "").strip() or str(p.get("from") or user)
    if not host or not to_raw:
        return None
    try:
        port = int(port_s)
    except ValueError:
        port = 465
    use_ssl_env = (os.environ.get("SMOKE_SMTP_SSL") or "").strip().lower()
    if use_ssl_env in ("1", "true", "yes"):
        use_ssl = True
    elif use_ssl_env in ("0", "false", "no"):
        use_ssl = False
    elif isinstance(p.get("use_ssl"), bool):
        use_ssl = bool(p["use_ssl"])
    else:
        use_ssl = port == 465
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "to": to_raw,
        "from": from_addr,
        "use_ssl": use_ssl,
    }


def refresh_smoke_html_report() -> Path:
    """根据当前 smoke_result.xlsx 生成 results/smoke_report.html。"""
    root = _project_root()
    script = root / "scripts" / "generate_smoke_report.py"
    subprocess.run(
        [sys.executable, str(script)],
        cwd=str(root),
        check=False,
        timeout=180,
    )
    return root / "results" / "smoke_report.html"


_IMG_SRC_RE = re.compile(r"""src=(["'])([^"']+)\1""", re.IGNORECASE)


def _guess_mime_by_suffix(p: Path) -> str:
    ext = p.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".gif":
        return "image/gif"
    if ext == ".webp":
        return "image/webp"
    return "application/octet-stream"


def build_embedded_smoke_html(html_path: Path) -> tuple[str, Path]:
    """
    把 smoke_report.html 中本地图片改为 data URI，生成可独立打开的完整 HTML。
    返回 (内联后的 html 文本, 新文件路径)。
    """
    raw = html_path.read_text(encoding="utf-8", errors="ignore")
    base_dir = html_path.parent

    def _replace(m: re.Match[str]) -> str:
        quote = m.group(1)
        src = m.group(2).strip()
        if src.startswith(("http://", "https://", "data:", "cid:")):
            return m.group(0)
        img_path = (base_dir / src).resolve()
        if not img_path.exists() or not img_path.is_file():
            return m.group(0)
        try:
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        except Exception:
            return m.group(0)
        mime = _guess_mime_by_suffix(img_path)
        return f"src={quote}data:{mime};base64,{b64}{quote}"

    embedded = _IMG_SRC_RE.sub(_replace, raw)
    out = html_path.with_name("smoke_report_embedded.html")
    out.write_text(embedded, encoding="utf-8")
    return embedded, out


def build_smoke_email_brief_html(
    *,
    build_id: str,
    run_id: str,
    rows: list[tuple[str, str, str]],
) -> str:
    """邮件正文：美化摘要（统计卡片 + 关键结果 + 不通过项）。"""
    def esc(s: object) -> str:
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    total = len(rows)
    passed = sum(1 for _, o, _ in rows if o == "通过")
    failed = sum(1 for _, o, _ in rows if o == "不通过")
    skipped = sum(1 for _, o, _ in rows if o == "跳过")
    recorded = sum(1 for _, o, _ in rows if o == "记录")
    bad_rows = [(t, d) for t, o, d in rows if o == "不通过"]
    overall = "通过" if failed == 0 else "存在不通过项"
    overall_cls = "ok" if failed == 0 else "bad"
    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # 使用之前摘要样式，但正文展示完整结果表。
    key_rows = rows
    key_html = "".join(
        f"<tr><td>{esc(t)}</td><td><span class='tag {'ok' if o == '通过' else ('bad' if o == '不通过' else 'skip')}'>" 
        f"{esc(o)}</span></td><td>{esc(d)}</td></tr>"
        for t, o, d in key_rows
    ) or "<tr><td colspan='3'>暂无结果</td></tr>"

    failed_html = "".join(
        f"<li><b>{esc(t)}</b><br/><span class='muted'>{esc(d)}</span></li>"
        for t, d in bad_rows
    ) or "<li>无</li>"

    def _img_data_uri(path_str: str) -> str:
        if not path_str:
            return ""
        p = Path(path_str)
        if not p.is_absolute():
            p = (_project_root() / path_str).resolve()
        if not p.exists() or not p.is_file():
            return ""
        try:
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        except Exception:
            return ""
        return f"data:{_guess_mime_by_suffix(p)};base64,{b64}"

    cpu_gpu_uri = ""
    fps_uri = ""
    try:
        arr = json.loads(_smoke_perf_history_path().read_text(encoding="utf-8"))
        if isinstance(arr, list) and arr:
            last = arr[-1] if isinstance(arr[-1], dict) else {}
            cpu_gpu_uri = _img_data_uri(str(last.get("cpu_gpu_image") or ""))
            fps_uri = _img_data_uri(str(last.get("fps_image") or ""))
    except Exception:
        pass

    perf_html = (
        "<div class='card'>"
        "<p><b>性能数据图</b></p>"
        "<div class='charts'>"
        f"<div><p class='muted'>CPU&GPU</p>{('<img class=\"chart-img\" src=\"' + esc(cpu_gpu_uri) + '\" />') if cpu_gpu_uri else '<p class=\"muted\">暂无图</p>'}</div>"
        f"<div><p class='muted'>FPS</p>{('<img class=\"chart-img\" src=\"' + esc(fps_uri) + '\" />') if fps_uri else '<p class=\"muted\">暂无图</p>'}</div>"
        "</div>"
        "</div>"
    )

    return f"""<!doctype html>
<html><head><meta charset="utf-8"/>
<style>
  body{{font-family:Segoe UI,PingFang SC,sans-serif;background:#f5f7fb;color:#1f2937;padding:14px}}
  .card{{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px;margin-bottom:12px}}
  .title{{font-size:20px;font-weight:700;margin:0 0 8px 0}}
  .muted{{color:#6b7280;font-size:12px}}
  .grid{{display:grid;grid-template-columns:repeat(5,minmax(80px,1fr));gap:8px;margin-top:8px}}
  .kpi{{background:#f8fafc;border:1px solid #e5e7eb;border-radius:10px;padding:8px}}
  .kpi .k{{font-size:12px;color:#64748b}} .kpi .v{{font-size:18px;font-weight:700;margin-top:4px}}
  .tag{{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px}}
  .ok{{background:#dcfce7;color:#166534}} .bad{{background:#fee2e2;color:#991b1b}} .skip{{background:#fef3c7;color:#92400e}}
  table{{width:100%;border-collapse:collapse}} th,td{{border-bottom:1px solid #e5e7eb;padding:8px;text-align:left;font-size:12px;vertical-align:top}}
  th{{background:#f8fafc}}
  .charts{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
  .chart-img{{width:100%;height:auto;border:1px solid #e5e7eb;border-radius:8px;background:#fff}}
</style></head>
<body>
  <div class="card">
    <p class="title">冒烟测试摘要</p>
    <p>测试版本：<b>{esc(build_id)}</b>　|　结论：<span class="tag {overall_cls}">{esc(overall)}</span></p>
    <p class="muted">发送时间：{esc(ts)}</p>
    <div class="grid">
      <div class="kpi"><div class="k">总项数</div><div class="v">{total}</div></div>
      <div class="kpi"><div class="k">通过</div><div class="v">{passed}</div></div>
      <div class="kpi"><div class="k">不通过</div><div class="v">{failed}</div></div>
      <div class="kpi"><div class="k">跳过</div><div class="v">{skipped}</div></div>
      <div class="kpi"><div class="k">记录</div><div class="v">{recorded}</div></div>
    </div>
  </div>
  <div class="card">
    <p><b>测试结果（完整）</b></p>
    <table>
      <thead><tr><th>测试项</th><th>结果</th><th>数据</th></tr></thead>
      <tbody>{key_html}</tbody>
    </table>
  </div>
  {perf_html}
  <div class="card">
    <p><b>不通过项（若有）</b></p>
    <ul>{failed_html}</ul>
    <p class="muted">完整明细请查看附件：smoke_result.xlsx 与 smoke_report.html</p>
  </div>
</body></html>"""


def send_smoke_report_email(
    *,
    xlsx_path: Path,
    html_body: str,
    subject: str | None = None,
    extra_attachments: list[Path] | None = None,
) -> None:
    cfg = _smtp_config()
    if not cfg:
        print("INFO: skip smoke email (无收件人或 SMTP 主机)")
        return
    if not (cfg.get("password") or "").strip():
        print(
            "INFO: skip smoke email（未配置密码：请在 device_presets.json 的 smoke_email 或环境变量 SMOKE_SMTP_PASSWORD 中设置）"
        )
        return

    to_addrs = [a.strip() for a in str(cfg["to"]).split(",") if a.strip()]
    subj = subject or "冒烟测试报告"

    msg = MIMEMultipart()
    msg["Subject"] = subj
    msg["From"] = str(cfg["from"])
    msg["To"] = ", ".join(to_addrs)
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    def _attach_file(p: Path) -> None:
        if not p.exists():
            return
        with p.open("rb") as f:
            part = MIMEApplication(f.read(), Name=p.name)
            part.add_header(
                "Content-Disposition", "attachment", filename=p.name
            )
            msg.attach(part)

    _attach_file(xlsx_path)
    for ap in extra_attachments or []:
        _attach_file(ap)

    use_ssl = bool(cfg.get("use_ssl"))
    if use_ssl:
        with smtplib.SMTP_SSL(str(cfg["host"]), int(cfg["port"]), timeout=60) as s:
            if cfg["user"] and cfg["password"]:
                s.login(str(cfg["user"]), str(cfg["password"]))
            s.sendmail(str(cfg["from"]), to_addrs, msg.as_string())
    else:
        with smtplib.SMTP(str(cfg["host"]), int(cfg["port"]), timeout=60) as s:
            s.ehlo()
            s.starttls()
            s.ehlo()
            if cfg["user"] and cfg["password"]:
                s.login(str(cfg["user"]), str(cfg["password"]))
            s.sendmail(str(cfg["from"]), to_addrs, msg.as_string())
    print(f"INFO: smoke report email sent to {to_addrs}")


def build_html_summary_table(rows: list[tuple[str, str, str]]) -> str:
    def esc(s: object) -> str:
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    trs = []
    for title, outcome, data in rows:
        if outcome == "通过":
            cls = "ok"
        elif outcome == "跳过":
            cls = "skip"
        elif outcome == "记录":
            cls = "rec"
        else:
            cls = "bad"
        trs.append(
            f"<tr class='{cls}'><td>{esc(title)}</td><td>{esc(outcome)}</td>"
            f"<td>{esc(data)}</td></tr>"
        )
    body = (
        "<style>table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px}"
        ".ok{color:green}.bad{color:red}.skip{color:#666}.rec{color:#0366d6}</style>"
        "<table><thead><tr><th>测试标题</th><th>测试结果</th><th>测试数据</th></tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table>"
    )
    return body
