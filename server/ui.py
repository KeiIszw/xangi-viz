"""xangi-viz の管理画面（/ui）HTML レンダラ。

server/runtime.py から呼ばれ、生成済みインタラクティブ図の一覧・
スコープ別 ON/OFF 状態の確認と切替・ピン留め・削除操作を提供する。
すべての操作リンク・API 呼び出しを /ui 配下の相対パスで完結させることで、
xangi 本体の proxy（/api/extensions/xangi-viz/ui）経由でも単体起動でも
同じコードで動作するようにしている。
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any


# Discord のチャンネル/スレッド ID は 17〜20 桁の数字（snowflake）。名前が未登録の時の推定表示に使う。
_SNOWFLAKE_RE = re.compile(r"^[0-9]{17,20}$")


# 一覧のバッジに出すテンプレート名（内部名のままだと何の図か分かりにくいため）。
_TYPE_LABELS = {
    "function_slider": "数式スライダー",
    "chart_interactive": "グラフ",
    "flow_explorer": "フロー図",
    "comparison_matrix": "比較表",
    "calculator": "計算機",
    "timeline": "タイムライン",
    "step_explainer": "ステップ解説",
    "quiz": "クイズ",
}


def describe_scope(scope: str, label: str) -> tuple[str, str]:
    """スコープ ID から、画面に出す (名前, 種類) を返す。

    ON/OFF を切り替えた AI が label（例: "Discord #general"）を渡していればそれを使う。
    無い場合は ID の形から種類だけ推定し、数字の羅列をそのまま主表示にしない。
    """
    if scope == "global":
        return (label or "全体の既定値", "すべての会話")
    if _SNOWFLAKE_RE.match(scope):
        return (label or "名前未登録の Discord チャンネル", "Discord")
    return (label or "名前未登録の会話", "Web Chat などのセッション")


def _format_jst(value: Any) -> str:
    """'2026-12-15T14:16:47Z' 形式を日本時間 'MM/DD HH:MM' にする（不正値は空文字）。"""
    try:
        moment = datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    return moment.astimezone(timezone(timedelta(hours=9))).strftime("%m/%d %H:%M")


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
        raw_scope = str(mode.get("scope", "global"))
        scope = html.escape(raw_scope)
        name, kind = describe_scope(raw_scope, str(mode.get("label", "")))
        enabled = bool(mode.get("enabled", False))
        state_txt = "ON（必要な時に図を自動で出す）" if enabled else "OFF（頼んだ時だけ図を出す）"
        updated = _format_jst(mode.get("updatedAt"))
        mode_rows.append(
            f"""<div class="mode-row">
              <div class="mode-left">
                <span class="scope-name">{html.escape(name)}</span>
                <span class="scope-meta">{html.escape(kind)} · ID {scope}{f" · {updated} 更新" if updated else ""}</span>
              </div>
              <span class="mode-right">
                <span class="badge {'on' if enabled else 'off'}">{state_txt}</span>
                <button type="button" class="btn" data-toggle-scope="{scope}" data-next="{'false' if enabled else 'true'}">
                  {'OFFにする' if enabled else 'ONにする'}
                </button>
                <button type="button" class="btn danger" data-delete-scope="{scope}" data-scope-name="{html.escape(name)}">削除</button>
              </span>
            </div>"""
        )
    modes_html = "".join(mode_rows) if mode_rows else '<p class="empty">設定済みの会話はありません。チャットで <code>/xs-viz on</code> を実行すると、その会話が ON になってここに表示されます。</p>'

    widget_cards = []
    for item in widgets:
        wid = html.escape(str(item.get("id", "")))
        title = html.escape(str(item.get("title", "無題")))
        summary = html.escape(str(item.get("summary", "")))
        wtype = html.escape(_TYPE_LABELS.get(str(item.get("type", "")), str(item.get("type", ""))))
        created_at = html.escape(_format_jst(item.get("createdAt")))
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
                <div class="item-meta">{created_at} 作成 · {wid}</div>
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
  font-size: 14px;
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
.mode-left {{ display: flex; flex-direction: column; gap: 2px; min-width: 0; }}
.scope-meta {{ font-size: 12.5px; color: var(--muted); }}
.section-note {{ margin: -4px 0 10px; color: var(--muted); font-size: 13px; }}
.scope-name {{
  font-size: 14.5px;
  font-weight: 600;
}}
.mode-right {{
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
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
  font-size: 12.5px;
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
  font-size: 12.5px;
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
  font-size: 12.5px;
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
  <p class="lead">会話の内容を、触って理解できる図（スライダー付きのグラフ・フロー図・比較表・計算機など）にする拡張です。ここでは会話ごとの自動表示の設定と、これまでに作った図を管理できます。</p>

  <h2>会話ごとの自動表示</h2>
  <p class="section-note">ON の会話では、文章より図のほうが分かりやすい時だけ AI が自動で図を添えます。OFF でも「図にして」と頼めば作ります。削除すると OFF と同じ扱いに戻ります。</p>
  <section class="panel">{modes_html}</section>

  <h2>作成した図</h2>
  <p class="section-note">新しい順に最大 30 件。ピン留めしていない図は 30 日後に自動で削除されます。</p>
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

    if (target.dataset.deleteScope) {{
      const scope = target.dataset.deleteScope;
      if (!confirm(`「${{target.dataset.scopeName}}」の設定を削除しますか？（OFF と同じ扱いに戻ります）`)) return;
      await fetch(`${{apiBase}}/mode/delete`, {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ scope }}),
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
