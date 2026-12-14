"""xangi-viz の管理画面（/ui）HTML レンダラ。

server/runtime.py から呼ばれ、生成済みインタラクティブ図の一覧・
スコープ別 ON/OFF 状態の確認と切替・ピン留め・削除操作を提供する。
すべての操作リンク・API 呼び出しを /ui 配下の相対パスで完結させることで、
xangi 本体の proxy（/api/extensions/xangi-viz/ui）経由でも単体起動でも
同じコードで動作するようにしている。
"""

from __future__ import annotations

import html
from typing import Any


def render_dashboard_html(widgets: list[dict[str, Any]], modes: list[dict[str, Any]]) -> str:
    """拡張 UI（/ui）のダッシュボード HTML を生成する。

    Args:
        widgets: 保存済みウィジェット一覧（新しい順）。
        modes: 保存済みスコープ別 ON/OFF 状態一覧。

    Returns:
        UTF-8 HTML 文字列。
    """
    mode_rows = []
    for mode in modes:
        scope = html.escape(str(mode.get("scope", "global")))
        enabled = bool(mode.get("enabled", False))
        badge_cls = "badge on" if enabled else "badge off"
        badge_txt = "ON" if enabled else "OFF"
        mode_rows.append(
            f"""<div class="mode-row">
              <span class="scope-name">{scope}</span>
              <span class="mode-right">
                <span class="{badge_cls}">{badge_txt}</span>
                <button type="button" class="btn" data-toggle-scope="{scope}" data-next="{'false' if enabled else 'true'}">
                  {'OFFにする' if enabled else 'ONにする'}
                </button>
              </span>
            </div>"""
        )
    modes_html = "".join(mode_rows) if mode_rows else '<p class="empty">まだスコープ設定はありません（既定: OFF）。チャットで <code>/xs-viz on</code> を実行すると有効になります。</p>'

    widget_cards = []
    for item in widgets:
        wid = html.escape(str(item.get("id", "")))
        title = html.escape(str(item.get("title", "無題")))
        summary = html.escape(str(item.get("summary", "")))
        wtype = html.escape(str(item.get("type", "")))
        created_at = html.escape(str(item.get("createdAt", "")))[:19].replace("T", " ")
        pinned = bool(item.get("pinned", False))
        pin_label = "ピン解除" if pinned else "ピン留め"
        pin_badge = '<span class="badge pin">PIN</span>' if pinned else ""
        widget_cards.append(
            f"""<article class="item">
              <div class="item-main">
                <div class="item-head">
                  <a class="item-title" data-widget-link="{wid}" href="service/ui/v/{wid}">{title}</a>
                  <span class="badge type">{wtype}</span>
                  {pin_badge}
                </div>
                <p class="item-summary">{summary}</p>
                <div class="item-meta">{created_at} UTC · {wid}</div>
              </div>
              <div class="item-actions">
                <a class="btn primary" data-widget-link="{wid}" href="service/ui/v/{wid}">開く</a>
                <button type="button" class="btn" data-pin-id="{wid}" data-next="{'false' if pinned else 'true'}">{pin_label}</button>
                <button type="button" class="btn danger" data-delete-id="{wid}">削除</button>
              </div>
            </article>"""
        )
    widgets_html = "".join(widget_cards) if widget_cards else '<p class="empty">まだ生成された図はありません。</p>'

    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>xangi-viz</title>
<style>
:root {{
  --bg: #f7f6f3;
  --surface: #ffffff;
  --surface-2: #f1f0ec;
  --text: #2f2e2a;
  --muted: #6b6a64;
  --border: #d8d7d4;
  --accent: #155f9f;
  --accent-soft: rgba(21, 95, 159, 0.12);
  --ok: #2b8a5b;
  --danger: #b83245;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg: #202020;
    --surface: #191919;
    --surface-2: #262626;
    --text: #efefed;
    --muted: #a8a7a1;
    --border: #40403d;
    --accent: #8dc6f3;
    --accent-soft: rgba(141, 198, 243, 0.16);
    --ok: #63c792;
    --danger: #f07187;
  }}
}}
:root[data-theme="dark"] {{
  --bg: #202020;
  --surface: #191919;
  --surface-2: #262626;
  --text: #efefed;
  --muted: #a8a7a1;
  --border: #40403d;
  --accent: #8dc6f3;
  --accent-soft: rgba(141, 198, 243, 0.16);
  --ok: #63c792;
  --danger: #f07187;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  padding: 20px 16px;
  background: var(--bg);
  color: var(--text);
  font-family: Inter, system-ui, -apple-system, "Noto Sans JP", sans-serif;
  font-size: 13px;
  line-height: 1.5;
}}
.wrap {{
  max-width: 920px;
  margin: 0 auto;
}}
h1 {{
  margin: 0 0 4px;
  font-size: 18px;
}}
.lead {{
  margin: 0 0 18px;
  color: var(--muted);
  font-size: 12px;
}}
h2 {{
  margin: 20px 0 8px;
  font-size: 15px;
}}
.panel {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}}
.mode-row {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}}
.mode-row:last-child {{ border-bottom: none; }}
.scope-name {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12.5px;
}}
.mode-right {{
  display: flex;
  align-items: center;
  gap: 8px;
}}
.item {{
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
}}
.item:last-child {{ border-bottom: none; }}
.item-head {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}}
.item-title {{
  color: var(--text);
  font-weight: 700;
  font-size: 14px;
  text-decoration: none;
}}
.item-title:hover {{ color: var(--accent); text-decoration: underline; }}
.item-summary {{
  margin: 4px 0 4px;
  color: var(--muted);
  font-size: 12.5px;
}}
.item-meta {{
  font-size: 11px;
  color: var(--muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}}
.item-actions {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  flex-shrink: 0;
}}
.badge {{
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  border: 1px solid var(--border);
}}
.badge.on {{ border-color: var(--ok); color: var(--ok); }}
.badge.off {{ color: var(--muted); }}
.badge.type {{ background: var(--surface-2); color: var(--muted); }}
.badge.pin {{ border-color: var(--accent); color: var(--accent); }}
.btn {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12px;
  text-decoration: none;
  cursor: pointer;
  min-height: 32px;
}}
.btn:hover {{ border-color: var(--accent); }}
.btn.primary {{ background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }}
.btn.danger {{ color: var(--danger); }}
.empty {{ color: var(--muted); margin: 4px 0; }}
@media (max-width: 600px) {{
  .item {{ flex-direction: column; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <h1>xangi-viz</h1>
  <p class="lead">会話中のインタラクティブ図（JSON 駆動・低トークン生成）の一覧と ON/OFF 状態</p>

  <h2>ON / OFF モード状態</h2>
  <section class="panel">{modes_html}</section>

  <h2>生成済みの図（最大 30 件表示）</h2>
  <section class="panel">{widgets_html}</section>
</div>
<script>
(() => {{
  try {{
    const t = localStorage.getItem('xangi-theme');
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  }} catch (_e) {{}}

  // xangi proxy 経由（/api/extensions/xangi-viz/ui や /service/ui）と単体起動の両方で
  // リンクと API パスが正しく解決されるようにベースパスを決定する。
  const p = location.pathname;
  let apiBase = 'ui/api';
  let viewPrefix = 'ui/v/';
  if (p.includes('/api/extensions/')) {{
    const idx = p.indexOf('/service/');
    if (idx >= 0) {{
      const root = p.slice(0, idx) + '/service';
      apiBase = root + '/api';
      viewPrefix = root + '/ui/v/';
    }} else {{
      const root = p.replace(/\\/ui\\/?$/, '') + '/service';
      apiBase = root + '/api';
      viewPrefix = root + '/ui/v/';
    }}
  }} else if (p.endsWith('/ui/')) {{
    apiBase = 'api';
    viewPrefix = 'v/';
  }}
  document.querySelectorAll('[data-widget-link]').forEach((a) => {{
    a.setAttribute('href', viewPrefix + encodeURIComponent(a.dataset.widgetLink));
  }});

  document.addEventListener('click', async (ev) => {{
    const target = ev.target.closest('button');
    if (!target) return;

    if (target.dataset.toggleScope) {{
      const scope = target.dataset.toggleScope;
      const enabled = target.dataset.next === 'true';
      await fetch(`${{apiBase}}/mode`, {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ scope, enabled }}),
      }});
      location.reload();
      return;
    }}

    if (target.dataset.pinId) {{
      const id = target.dataset.pinId;
      const pinned = target.dataset.next === 'true';
      await fetch(`${{apiBase}}/widgets/${{encodeURIComponent(id)}}/pin`, {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ pinned }}),
      }});
      location.reload();
      return;
    }}

    if (target.dataset.deleteId) {{
      const id = target.dataset.deleteId;
      if (!confirm('この図を削除しますか？')) return;
      await fetch(`${{apiBase}}/widgets/${{encodeURIComponent(id)}}/delete`, {{
        method: 'POST',
      }});
      location.reload();
    }}
  }});
}})();
</script>
</body>
</html>
"""
