"""为测试报告 HTML 生成 PWA（可添加到手机主屏）所需资源。"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def make_solid_png(size: int, rgba: tuple[int, int, int, int] = (79, 124, 255, 255)) -> bytes:
    """生成纯色圆角风格的 PNG（无第三方依赖）。"""
    r, g, b, a = rgba
    rows = []
    radius = max(1, size // 8)
    for y in range(size):
        row = bytearray([0])  # filter None
        for x in range(size):
            # 简单圆角遮罩
            dx = 0 if radius <= x < size - radius else min(x, size - 1 - x) - radius
            dy = 0 if radius <= y < size - radius else min(y, size - 1 - y) - radius
            if dx < 0 and dy < 0 and (dx * dx + dy * dy) > radius * radius:
                row.extend((0, 0, 0, 0))
            else:
                # 中心更亮一点，形成简单标识感
                cx, cy = x - size / 2, y - size / 2
                dist = (cx * cx + cy * cy) ** 0.5 / (size / 2)
                boost = int(30 * max(0.0, 1.0 - dist))
                row.extend(
                    (
                        min(255, r + boost),
                        min(255, g + boost),
                        min(255, b + boost),
                        a,
                    )
                )
        rows.append(bytes(row))
    raw = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            _png_chunk(b"IHDR", ihdr),
            _png_chunk(b"IDAT", zlib.compress(raw, 9)),
            _png_chunk(b"IEND", b""),
        ]
    )


def write_pwa_assets(
    out_dir: Path,
    *,
    name: str,
    short_name: str,
    start_url: str,
    description: str,
    theme_color: str = "#0b1020",
    background_color: str = "#0b1020",
) -> None:
    """在 out_dir 写入 manifest / icons / service worker。"""
    out_dir.mkdir(parents=True, exist_ok=True)

    icon_192 = out_dir / "pwa-icon-192.png"
    icon_512 = out_dir / "pwa-icon-512.png"
    icon_192.write_bytes(make_solid_png(192))
    icon_512.write_bytes(make_solid_png(512))

    manifest = {
        "name": name,
        "short_name": short_name,
        "description": description,
        "lang": "zh-CN",
        "dir": "ltr",
        "start_url": start_url,
        "scope": "./",
        "display": "standalone",
        "orientation": "any",
        "background_color": background_color,
        "theme_color": theme_color,
        "icons": [
            {
                "src": "pwa-icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "pwa-icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    (out_dir / "manifest.webmanifest").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 轻量缓存：离线仍可打开最近一次报告页与图标
    sw = f"""/* Autotest PWA service worker */
const CACHE = 'autotest-report-v1';
const PRECACHE = [
  './',
  '{start_url}',
  './manifest.webmanifest',
  './pwa-icon-192.png',
  './pwa-icon-512.png'
];

self.addEventListener('install', (event) => {{
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
}});

self.addEventListener('activate', (event) => {{
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
}});

self.addEventListener('fetch', (event) => {{
  const req = event.request;
  if (req.method !== 'GET') return;
  event.respondWith(
    caches.match(req).then((cached) => {{
      const fetched = fetch(req).then((resp) => {{
        if (resp && resp.ok && (req.url.startsWith(self.location.origin))) {{
          const copy = resp.clone();
          caches.open(CACHE).then((c) => c.put(req, copy));
        }}
        return resp;
      }}).catch(() => cached);
      return cached || fetched;
    }})
  );
}});
"""
    (out_dir / "sw.js").write_text(sw, encoding="utf-8")


def pwa_head_tags(*, app_title: str, theme_color: str = "#0b1020") -> str:
    """返回插入到 HTML <head> 的 PWA meta / link / 注册脚本。"""
    return f"""  <meta name="theme-color" content="{theme_color}" />
  <meta name="application-name" content="{app_title}" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="{app_title}" />
  <meta name="mobile-web-app-capable" content="yes" />
  <link rel="manifest" href="manifest.webmanifest" />
  <link rel="apple-touch-icon" href="pwa-icon-192.png" />
  <link rel="icon" type="image/png" sizes="192x192" href="pwa-icon-192.png" />
  <script>
    if ('serviceWorker' in navigator) {{
      window.addEventListener('load', function () {{
        navigator.serviceWorker.register('sw.js').catch(function () {{}});
      }});
    }}
  </script>"""
