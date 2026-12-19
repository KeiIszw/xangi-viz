"""xangi-viz の複合対話テンプレート（interactive_surface）と Breakdown 部品。

OpenBot の A2UI 1.0 宣言的 UI に倣い、1 つの画面内に複数の操作コントロール
（スライダー・トグル・選択・ステッパー・数値入力）と、それらに連動する複数の表示パネル
（KPI カード・Breakdown 構成比バー・動的棒グラフ・チェックリスト・動的表・補足）を
宣言的 JSON だけで組み合わせられるようにする。

特徴:
    - 任意の JavaScript を生成させず、安全な数式パーサ（compileExpr）とデータモデル連動だけで
      ブラウザ側の即時再計算を実現する。
    - Breakdown パネルは編集可能な金額・配分項目と色分け構成比バー・合計値を一体で描画し、
      変更をそのまま他パネルの式へ波及できる。
"""

from __future__ import annotations

from typing import Any

from spec_common import TemplateValidationError, _require_number, _require_str


_CONTROL_KINDS = ("slider", "number", "stepper", "toggle", "select")
_PANEL_KINDS = ("kpi", "breakdown", "bars", "checklist", "table", "note")


SURFACE_CATALOG: dict[str, dict[str, Any]] = {
    "interactive_surface": {
        "type": "interactive_surface",
        "label": "複合対話ボード",
        "description": (
            "操作コントロール（slider / number / stepper / toggle / select）と、"
            "連動する表示パネル（kpi / breakdown / bars / checklist / table / note）を"
            "1 画面に組み合わせる。toggle は式内で 1/0 として使える。"
            "条件分岐には if(cond, a, b) や gt/lt/ge/le/eq が使える。"
        ),
        "example": {
            "type": "interactive_surface",
            "title": "京都・東京 10日間旅行プラン",
            "takeaway": "泊数やオプションを切り替えると、予算残高と内訳がその場で再計算される",
            "basis": "illustrative",
            "basisNote": "2名分・1泊あたりの目安単価から算出",
            "controls": [
                {"key": "budget", "kind": "slider", "label": "予算上限", "min": 3000, "max": 9000, "step": 200, "default": 6000, "unit": "USD"},
                {"key": "kyotoNights", "kind": "stepper", "label": "京都の泊数", "min": 1, "max": 6, "step": 1, "default": 3, "unit": "泊"},
                {"key": "ryokan", "kind": "toggle", "label": "旅館泊を追加", "default": True},
                {"key": "omakase", "kind": "toggle", "label": "おまかせディナー", "default": False},
                {"key": "pace", "kind": "select", "label": "旅程ペース", "default": 1, "options": [
                    {"label": "ゆったり", "value": 0.9},
                    {"label": "標準", "value": 1.0},
                    {"label": "充実", "value": 1.15},
                ]},
            ],
            "derived": [
                {"key": "flights", "expr": "2100"},
                {"key": "stays", "expr": "kyotoNights * 280 + (10 - kyotoNights) * 240 + ryokan * 240"},
                {"key": "food", "expr": "round(1200 * pace + omakase * 380)"},
                {"key": "transit", "expr": "440"},
                {"key": "total", "expr": "flights + stays + food + transit"},
                {"key": "diff", "expr": "budget - total"},
                {"key": "perDay", "expr": "round(total / 10)"},
            ],
            "panels": [
                {
                    "kind": "kpi",
                    "title": "サマリー",
                    "span": "full",
                    "items": [
                        {"label": "合計見積", "expr": "total", "unit": "USD", "digits": 0, "primary": True},
                        {"label": "1日あたり", "expr": "perDay", "unit": "USD", "digits": 0},
                        {
                            "label": "予算との差",
                            "expr": "diff",
                            "unit": "USD",
                            "digits": 0,
                            "goodWhen": "higher",
                            "threshold": 0,
                            "positiveLabel": "予算内",
                            "negativeLabel": "超過",
                        },
                    ],
                },
                {
                    "kind": "breakdown",
                    "title": "費用の内訳（直接編集も可）",
                    "unit": "USD",
                    "items": [
                        {"label": "航空券", "expr": "flights"},
                        {"label": "宿泊", "expr": "stays"},
                        {"label": "食事", "expr": "food"},
                        {"label": "移動", "expr": "transit"},
                    ],
                },
                {
                    "kind": "checklist",
                    "title": "出発前チェック",
                    "items": [
                        {"id": "flight", "label": "航空券を予約", "defaultChecked": True},
                        {"id": "jrpass", "label": "JR パスを購入", "note": "7日間パス目安 $440", "defaultChecked": False},
                        {"id": "ryokan_book", "label": "旅館を予約", "defaultChecked": False},
                    ],
                },
            ],
        },
    },
}


def _require_list(raw: dict[str, Any], key: str, lo: int, hi: int) -> list[Any]:
    value = raw.get(key)
    if not isinstance(value, list) or not (lo <= len(value) <= hi):
        raise TemplateValidationError(f"'{key}' は {lo}〜{hi} 個の配列で指定してください")
    return value


def _require_obj(item: Any, where: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise TemplateValidationError(f"{where} はオブジェクトで指定してください")
    return item


def _validate_control(raw: Any, index: int, seen_keys: set[str]) -> dict[str, Any]:
    """コントロール定義 1 件を検証・正規化する。"""
    where = f"controls[{index}]"
    item = _require_obj(raw, where)
    key = _require_str(item, "key", required=True)
    if not key.isidentifier() or key in seen_keys:
        raise TemplateValidationError(f"{where}.key '{key}' は重複しない英数字識別子にしてください")
    seen_keys.add(key)

    kind = _require_str(item, "kind", default="slider")
    if kind not in _CONTROL_KINDS:
        raise TemplateValidationError(f"{where}.kind '{kind}' は未対応です。対応: {', '.join(_CONTROL_KINDS)}")

    base: dict[str, Any] = {
        "key": key,
        "kind": kind,
        "label": _require_str(item, "label", default=key),
        "unit": _require_str(item, "unit", default=""),
    }

    if kind == "toggle":
        base["default"] = bool(item.get("default", False))
        return base

    if kind == "select":
        options_raw = _require_list(item, "options", 2, 10)
        options = []
        for oi, opt in enumerate(options_raw):
            opt_obj = _require_obj(opt, f"{where}.options[{oi}]")
            val = _require_number(opt_obj.get("value"), f"{where}.options[{oi}].value")
            options.append({
                "label": _require_str(opt_obj, "label", required=True),
                "value": val,
            })
        raw_default = item.get("default", options[0]["value"])
        default_val = _require_number(raw_default, f"{where}.default")
        if not any(o["value"] == default_val for o in options):
            default_val = options[0]["value"]
        base["options"] = options
        base["default"] = default_val
        return base

    # slider / number / stepper は数値範囲を持つ。
    lo = _require_number(item.get("min", 0), f"{where}.min")
    hi = _require_number(item.get("max", 100), f"{where}.max")
    if lo >= hi:
        raise TemplateValidationError(f"{where} は min < max にしてください")
    step_default = 1 if kind == "stepper" else (hi - lo) / 100
    step = _require_number(item.get("step", step_default), f"{where}.step")
    if step <= 0:
        step = step_default
    default_val = _require_number(item.get("default", lo), f"{where}.default")
    base.update({
        "min": lo,
        "max": hi,
        "step": step,
        "default": min(max(default_val, lo), hi),
    })
    return base


def _validate_breakdown_items(
    raw_items: Any,
    where: str,
    seen_keys: set[str],
    allow_expr: bool,
) -> list[dict[str, Any]]:
    """Breakdown（構成比バー＋任意編集項目）の項目配列を検証する。

    explainer ブロックでは固定値または編集可能数値、interactive_surface では
    式（expr）または編集可能数値（key + default）を受け付ける。
    """
    if not isinstance(raw_items, list) or not (1 <= len(raw_items) <= 12):
        raise TemplateValidationError(f"{where} は 1〜12 項目の配列で指定してください")
    items: list[dict[str, Any]] = []
    for i, raw in enumerate(raw_items):
        obj = _require_obj(raw, f"{where}[{i}]")
        label = _require_str(obj, "label", required=True)
        editable = bool(obj.get("editable", False))
        expr = _require_str(obj, "expr", default="")
        if expr and not allow_expr:
            raise TemplateValidationError(f"{where}[{i}].expr は interactive_surface 内でのみ使用できます")
        if len(expr) > 300:
            raise TemplateValidationError(f"{where}[{i}].expr が長すぎます（最大 300 文字）")

        entry: dict[str, Any] = {"label": label, "editable": editable}
        if expr and not editable:
            entry["expr"] = expr
        else:
            val = _require_number(obj.get("value", obj.get("default", 0)), f"{where}[{i}].value")
            lo = _require_number(obj.get("min", 0), f"{where}[{i}].min")
            hi = _require_number(obj.get("max", max(val * 3, lo + 100)), f"{where}[{i}].max")
            if lo >= hi:
                hi = lo + max(abs(val), 100)
            step = _require_number(obj.get("step", max((hi - lo) / 100, 1)), f"{where}[{i}].step")
            if step <= 0:
                step = 1
            entry.update({
                "value": min(max(val, lo), hi),
                "min": lo,
                "max": hi,
                "step": step,
            })
            if editable:
                key = _require_str(obj, "key", default="")
                if key:
                    if not key.isidentifier() or key in seen_keys:
                        raise TemplateValidationError(
                            f"{where}[{i}].key '{key}' は重複しない英数字識別子にしてください"
                        )
                    seen_keys.add(key)
                    entry["key"] = key
        items.append(entry)
    return items


def _validate_panel(raw: Any, index: int, seen_keys: set[str]) -> dict[str, Any]:
    """表示パネル 1 件を検証・正規化する。"""
    where = f"panels[{index}]"
    item = _require_obj(raw, where)
    kind = _require_str(item, "kind", required=True)
    if kind not in _PANEL_KINDS:
        raise TemplateValidationError(f"{where}.kind '{kind}' は未対応です。対応: {', '.join(_PANEL_KINDS)}")

    span = _require_str(item, "span", default="auto")
    if span not in ("auto", "full"):
        span = "auto"
    panel: dict[str, Any] = {
        "kind": kind,
        "title": _require_str(item, "title", default=""),
        "span": span,
    }

    if kind == "kpi":
        kpi_items = []
        for i, k in enumerate(_require_list(item, "items", 1, 6)):
            k_obj = _require_obj(k, f"{where}.items[{i}]")
            expr = _require_str(k_obj, "expr", required=True)
            if len(expr) > 300:
                raise TemplateValidationError(f"{where}.items[{i}].expr が長すぎます（最大 300 文字）")
            digits = k_obj.get("digits", 0)
            good_when = _require_str(k_obj, "goodWhen", default="")
            if good_when not in ("", "higher", "lower"):
                good_when = ""
            threshold = k_obj.get("threshold")
            kpi_items.append({
                "label": _require_str(k_obj, "label", required=True),
                "expr": expr,
                "unit": _require_str(k_obj, "unit", default=""),
                "digits": int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 0,
                "primary": bool(k_obj.get("primary", False)),
                "goodWhen": good_when,
                "threshold": _require_number(threshold, f"{where}.items[{i}].threshold") if threshold is not None else None,
                "positiveLabel": _require_str(k_obj, "positiveLabel", default=""),
                "negativeLabel": _require_str(k_obj, "negativeLabel", default=""),
            })
        panel["items"] = kpi_items
    elif kind == "breakdown":
        panel["unit"] = _require_str(item, "unit", default="")
        digits = item.get("digits", 0)
        panel["digits"] = int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 0
        panel["items"] = _validate_breakdown_items(item.get("items"), f"{where}.items", seen_keys, allow_expr=True)
    elif kind == "bars":
        bars = []
        for i, b in enumerate(_require_list(item, "items", 1, 12)):
            b_obj = _require_obj(b, f"{where}.items[{i}]")
            expr = _require_str(b_obj, "expr", required=True)
            if len(expr) > 300:
                raise TemplateValidationError(f"{where}.items[{i}].expr が長すぎます（最大 300 文字）")
            bars.append({
                "label": _require_str(b_obj, "label", required=True),
                "expr": expr,
                "highlight": bool(b_obj.get("highlight", False)),
            })
        panel["unit"] = _require_str(item, "unit", default="")
        digits = item.get("digits", 0)
        panel["digits"] = int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 0
        panel["items"] = bars
    elif kind == "checklist":
        checks = []
        for i, c in enumerate(_require_list(item, "items", 1, 20)):
            c_obj = _require_obj(c, f"{where}.items[{i}]")
            cid = _require_str(c_obj, "id", default=f"chk{i}")
            checks.append({
                "id": cid,
                "label": _require_str(c_obj, "label", required=True),
                "note": _require_str(c_obj, "note", default=""),
                "defaultChecked": bool(c_obj.get("defaultChecked", False)),
            })
        panel["items"] = checks
    elif kind == "table":
        columns_raw = _require_list(item, "columns", 1, 8)
        columns = [str(c) for c in columns_raw]
        rows = []
        for ri, row_raw in enumerate(_require_list(item, "rows", 1, 30)):
            if not isinstance(row_raw, list) or len(row_raw) != len(columns):
                raise TemplateValidationError(f"{where}.rows[{ri}] は columns と同じ列数にしてください")
            row = []
            for ci, cell in enumerate(row_raw):
                if isinstance(cell, dict) and "expr" in cell:
                    expr = _require_str(cell, "expr", required=True)
                    digits = cell.get("digits", 0)
                    row.append({
                        "expr": expr,
                        "unit": _require_str(cell, "unit", default=""),
                        "digits": int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 0,
                    })
                elif isinstance(cell, dict):
                    row.append({"text": _require_str(cell, "text", default="")})
                else:
                    row.append({"text": str(cell)})
            rows.append(row)
        panel["columns"] = columns
        panel["rows"] = rows
    elif kind == "note":
        panel["text"] = _require_str(item, "text", required=True)
    return panel


def validate_interactive_surface(
    raw: dict[str, Any],
    title: str,
    subtitle: str,
    summary: str,
) -> dict[str, Any]:
    """interactive_surface 仕様を検証・正規化する。"""
    seen_keys: set[str] = set()
    controls_raw = raw.get("controls", [])
    if not isinstance(controls_raw, list) or len(controls_raw) > 12:
        raise TemplateValidationError("'controls' は 0〜12 個の配列で指定してください")
    controls = [_validate_control(c, i, seen_keys) for i, c in enumerate(controls_raw)]

    panels_raw = _require_list(raw, "panels", 1, 8)
    panels = [_validate_panel(p, i, seen_keys) for i, p in enumerate(panels_raw)]

    derived_raw = raw.get("derived", [])
    if not isinstance(derived_raw, list) or len(derived_raw) > 20:
        raise TemplateValidationError("'derived' は 0〜20 個の配列で指定してください")
    derived = []
    for i, item in enumerate(derived_raw):
        obj = _require_obj(item, f"derived[{i}]")
        key = _require_str(obj, "key", required=True)
        if not key.isidentifier() or key in seen_keys:
            raise TemplateValidationError(f"derived[{i}].key '{key}' は重複しない英数字識別子にしてください")
        seen_keys.add(key)
        expr = _require_str(obj, "expr", required=True)
        if len(expr) > 300:
            raise TemplateValidationError(f"derived[{i}].expr が長すぎます（最大 300 文字）")
        derived.append({"key": key, "expr": expr})

    return {
        "type": "interactive_surface",
        "title": title,
        "subtitle": subtitle,
        "summary": summary,
        "controls": controls,
        "derived": derived,
        "panels": panels,
    }


def assess_surface_value(spec: dict[str, Any]) -> list[str]:
    """interactive_surface の価値判定。操作要素が全く無い静的パネルだけは弾く。"""
    has_controls = len(spec.get("controls", [])) > 0
    has_interactive_panel = any(
        p["kind"] == "checklist"
        or (p["kind"] == "breakdown" and any(it.get("editable") for it in p["items"]))
        for p in spec.get("panels", [])
    )
    if not has_controls and not has_interactive_panel:
        return ["動かせるコントロールや編集可能項目がない（explainer か文章で足りる）"]
    return []


SURFACE_CSS = """
.sf-layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.sf-controls {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px;
  padding: 12px; border-radius: 12px; border: 1px solid var(--border); background: var(--surface-2);
}
.sf-ctrl { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.sf-ctrl-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 13px; }
.sf-ctrl-val { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 700; color: var(--accent); font-variant-numeric: tabular-nums; }
.sf-stepper { display: inline-flex; align-items: center; gap: 6px; }
.sf-stepper button { width: 32px; height: 32px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 16px; cursor: pointer; }
.sf-stepper button:hover { border-color: var(--accent); }
.sf-stepper .sf-step-num { min-width: 56px; text-align: center; font-weight: 700; font-variant-numeric: tabular-nums; }
.sf-toggle { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 10px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); cursor: pointer; min-height: 36px; font-size: 13.5px; }
.sf-toggle input { width: 18px; height: 18px; accent-color: var(--accent); cursor: pointer; }
.sf-seg { display: flex; flex-wrap: wrap; gap: 4px; }
.sf-seg button { flex: 1 1 auto; min-height: 32px; padding: 4px 10px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 12.5px; cursor: pointer; }
.sf-seg button.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 650; }
.sf-panels { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.sf-panel { border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: var(--surface); min-width: 0; }
.sf-panel.full { grid-column: 1 / -1; }
.sf-panel-title { margin: 0 0 10px; font-size: 13.5px; font-weight: 650; color: var(--muted); }
.sf-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
.sf-kpi { border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; background: var(--surface-2); }
.sf-kpi.primary { border-color: var(--accent); background: var(--accent-soft); }
.sf-kpi-label { font-size: 12.5px; color: var(--muted); }
.sf-kpi-val { font-size: 22px; font-weight: 700; line-height: 1.25; margin-top: 2px; font-variant-numeric: tabular-nums; }
.sf-kpi-badge { display: inline-block; margin-top: 4px; font-size: 12px; font-weight: 600; padding: 1px 7px; border-radius: 999px; }
.sf-kpi-badge.good { background: rgba(43, 138, 91, 0.16); color: var(--c2); }
.sf-kpi-badge.bad { background: rgba(199, 62, 90, 0.16); color: var(--c4); }
.bd-bar { display: flex; height: 12px; border-radius: 999px; overflow: hidden; background: var(--surface-2); margin-bottom: 10px; gap: 2px; }
.bd-seg { height: 100%; transition: width .15s ease; }
.bd-list { display: flex; flex-direction: column; gap: 6px; }
.bd-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 13.5px; }
.bd-left { display: flex; align-items: center; gap: 7px; min-width: 0; }
.bd-dot { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
.bd-right { display: flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }
.bd-input { width: 92px; padding: 3px 6px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text); font: inherit; text-align: right; font-variant-numeric: tabular-nums; }
.bd-pct { font-size: 12px; color: var(--muted); min-width: 38px; text-align: right; }
.bd-total { display: flex; justify-content: space-between; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); font-weight: 700; font-size: 14px; font-variant-numeric: tabular-nums; }
.sf-check-head { display: flex; justify-content: space-between; align-items: center; font-size: 12.5px; color: var(--muted); margin-bottom: 8px; }
.sf-check-item { display: flex; align-items: flex-start; gap: 8px; padding: 6px 0; border-bottom: 1px solid var(--border); cursor: pointer; font-size: 13.5px; }
.sf-check-item:last-child { border-bottom: none; }
.sf-check-item input { margin-top: 3px; width: 16px; height: 16px; accent-color: var(--accent); cursor: pointer; }
.sf-check-item.done .sf-check-lbl { text-decoration: line-through; color: var(--muted); }
.sf-check-note { display: block; font-size: 12px; color: var(--muted); }
.sf-table-wrap { overflow-x: auto; }
.sf-table { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
.sf-table th, .sf-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); text-align: left; }
.sf-table th { color: var(--muted); font-weight: 600; background: var(--surface-2); }
.sf-note { margin: 0; font-size: 13.5px; color: var(--muted); white-space: pre-wrap; }
@media (max-width: 640px) { .sf-panels { grid-template-columns: 1fr; } }
"""


SURFACE_JS = """
  // ===== 共通 Breakdown レンダラ（interactive_surface と explainer の両方で使う） =====
  function createBreakdownWidget(cfg, opts) {
    const unit = cfg.unit || '';
    const digits = Number.isFinite(cfg.digits) ? cfg.digits : 0;
    const fmtVal = (v) => Number.isFinite(v)
      ? v.toLocaleString('ja-JP', { maximumFractionDigits: digits, minimumFractionDigits: 0 }) + (unit ? ' ' + unit : '')
      : '—';
    const wrap = el('div');
    const bar = el('div', { className: 'bd-bar' });
    const list = el('div', { className: 'bd-list' });
    const totalVal = el('span');
    const totalRow = el('div', { className: 'bd-total' }, [el('span', { text: '合計' }), totalVal]);
    wrap.append(bar, list, totalRow);

    const localValues = cfg.items.map((it) => (typeof it.value === 'number' ? it.value : 0));
    const segs = [];
    const valEls = [];
    const pctEls = [];

    cfg.items.forEach((it, idx) => {
      const color = COLORS[idx % COLORS.length];
      const seg = el('div', { className: 'bd-seg', style: `width:0%;background:${color}` });
      bar.appendChild(seg);
      segs.push(seg);

      const pct = el('span', { className: 'bd-pct', text: '0%' });
      pctEls.push(pct);
      let valNode;
      if (it.editable) {
        const inp = el('input', {
          className: 'bd-input', type: 'number', min: it.min, max: it.max, step: it.step,
          value: String(localValues[idx]), 'aria-label': it.label,
        });
        inp.addEventListener('input', () => {
          const parsed = Number(inp.value);
          if (!Number.isFinite(parsed)) return;
          const clamped = Math.min(Math.max(parsed, it.min), it.max);
          localValues[idx] = clamped;
          if (opts && opts.onEdit) opts.onEdit(it, idx, clamped);
          else update(localValues);
        });
        valNode = inp;
      } else {
        valNode = el('span', { text: fmtVal(localValues[idx]) });
      }
      valEls.push(valNode);
      list.appendChild(el('div', { className: 'bd-row' }, [
        el('span', { className: 'bd-left' }, [el('span', { className: 'bd-dot', style: `background:${color}` }), el('span', { text: it.label })]),
        el('span', { className: 'bd-right' }, [valNode, pct]),
      ]));
    });

    function update(values) {
      const safe = values.map((v) => (Number.isFinite(v) && v > 0 ? v : 0));
      const sum = safe.reduce((a, b) => a + b, 0);
      safe.forEach((v, idx) => {
        const ratio = sum > 0 ? (v / sum) * 100 : 0;
        segs[idx].style.width = `${ratio}%`;
        pctEls[idx].textContent = `${Math.round(ratio)}%`;
        if (!cfg.items[idx].editable) valEls[idx].textContent = fmtVal(values[idx]);
      });
      totalVal.textContent = fmtVal(values.reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0));
    }

    update(localValues);
    return { node: wrap, update, localValues };
  }

  // ===== interactive_surface: コントロール＋派生式＋複数パネルの即時連動 =====
  function renderInteractiveSurface() {
    const env = {};
    const resetters = [];
    const checkState = {};

    const compileSafe = (expr) => {
      try { return compileExpr(expr); } catch (_e) { return null; }
    };

    const controlsEl = SPEC.controls.length ? el('div', { className: 'sf-controls' }) : null;
    for (const c of SPEC.controls) {
      if (c.kind === 'toggle') {
        env[c.key] = c.default ? 1 : 0;
        const cb = el('input', { type: 'checkbox' });
        cb.checked = !!c.default;
        cb.addEventListener('change', () => { env[c.key] = cb.checked ? 1 : 0; recompute(); });
        resetters.push(() => { cb.checked = !!c.default; env[c.key] = c.default ? 1 : 0; });
        controlsEl.appendChild(el('label', { className: 'sf-toggle' }, [el('span', { text: c.label }), cb]));
      } else if (c.kind === 'select') {
        env[c.key] = c.default;
        const seg = el('div', { className: 'sf-seg', role: 'group', 'aria-label': c.label });
        const btns = c.options.map((o) => {
          const b = el('button', { type: 'button', className: o.value === c.default ? 'active' : '', text: o.label });
          b.addEventListener('click', () => {
            env[c.key] = o.value;
            btns.forEach((x, i) => x.classList.toggle('active', c.options[i].value === o.value));
            recompute();
          });
          return b;
        });
        resetters.push(() => {
          env[c.key] = c.default;
          btns.forEach((x, i) => x.classList.toggle('active', c.options[i].value === c.default));
        });
        seg.append(...btns);
        controlsEl.appendChild(el('div', { className: 'sf-ctrl' }, [
          el('div', { className: 'sf-ctrl-head' }, [el('span', { text: c.label })]),
          seg,
        ]));
      } else if (c.kind === 'stepper') {
        env[c.key] = c.default;
        const valEl = el('span', { className: 'sf-step-num' });
        const setVal = (next) => {
          const clamped = Math.min(Math.max(next, c.min), c.max);
          env[c.key] = clamped;
          valEl.textContent = `${fmtNum(clamped)}${c.unit ? ' ' + c.unit : ''}`;
          recompute();
        };
        const minus = el('button', { type: 'button', text: '−', 'aria-label': c.label + ' を減らす', onClick: () => setVal(env[c.key] - c.step) });
        const plus = el('button', { type: 'button', text: '+', 'aria-label': c.label + ' を増やす', onClick: () => setVal(env[c.key] + c.step) });
        valEl.textContent = `${fmtNum(c.default)}${c.unit ? ' ' + c.unit : ''}`;
        resetters.push(() => { env[c.key] = c.default; valEl.textContent = `${fmtNum(c.default)}${c.unit ? ' ' + c.unit : ''}`; });
        controlsEl.appendChild(el('div', { className: 'sf-ctrl' }, [
          el('div', { className: 'sf-ctrl-head' }, [el('span', { text: c.label })]),
          el('div', { className: 'sf-stepper' }, [minus, valEl, plus]),
        ]));
      } else {
        // slider / number
        env[c.key] = c.default;
        const valSpan = el('span', { className: 'sf-ctrl-val', text: `${fmtNum(c.default)}${c.unit ? ' ' + c.unit : ''}` });
        const inp = el('input', {
          type: c.kind === 'number' ? 'number' : 'range',
          className: c.kind === 'number' ? 'bd-input' : '',
          min: c.min, max: c.max, step: c.step, value: c.default, 'aria-label': c.label,
        });
        inp.addEventListener('input', () => {
          const parsed = Number(inp.value);
          if (!Number.isFinite(parsed)) return;
          const clamped = Math.min(Math.max(parsed, c.min), c.max);
          env[c.key] = clamped;
          valSpan.textContent = `${fmtNum(clamped)}${c.unit ? ' ' + c.unit : ''}`;
          recompute();
        });
        resetters.push(() => {
          env[c.key] = c.default;
          inp.value = String(c.default);
          valSpan.textContent = `${fmtNum(c.default)}${c.unit ? ' ' + c.unit : ''}`;
        });
        controlsEl.appendChild(el('div', { className: 'sf-ctrl' }, [
          el('div', { className: 'sf-ctrl-head' }, [el('span', { text: c.label }), valSpan]),
          inp,
        ]));
      }
    }

    const derivedFns = SPEC.derived.map((d) => ({ key: d.key, fn: compileSafe(d.expr) }));
    const updaters = [];
    const panelsEl = el('div', { className: 'sf-panels' });

    const fmtFixed = (v, digits, unit) => {
      if (!Number.isFinite(v)) return '計算不可';
      return v.toLocaleString('ja-JP', { maximumFractionDigits: digits, minimumFractionDigits: 0 }) + (unit ? ' ' + unit : '');
    };

    for (const p of SPEC.panels) {
      const box = el('section', { className: 'sf-panel' + (p.span === 'full' ? ' full' : '') });
      if (p.title) box.appendChild(el('h3', { className: 'sf-panel-title', text: p.title }));

      if (p.kind === 'kpi') {
        const grid = el('div', { className: 'sf-kpis' });
        const entries = p.items.map((it) => {
          const valEl = el('div', { className: 'sf-kpi-val' });
          const badgeEl = el('span', { className: 'sf-kpi-badge', hidden: '' });
          grid.appendChild(el('div', { className: 'sf-kpi' + (it.primary ? ' primary' : '') }, [
            el('div', { className: 'sf-kpi-label', text: it.label }),
            valEl,
            badgeEl,
          ]));
          return { it, fn: compileSafe(it.expr), valEl, badgeEl };
        });
        box.appendChild(grid);
        updaters.push((scope) => {
          for (const e of entries) {
            let v = NaN;
            if (e.fn) { try { v = e.fn(scope); } catch (_err) { v = NaN; } }
            e.valEl.textContent = fmtFixed(v, e.it.digits, e.it.unit);
            if (e.it.goodWhen && e.it.threshold !== null && Number.isFinite(v)) {
              const ok = e.it.goodWhen === 'higher' ? v >= e.it.threshold : v <= e.it.threshold;
              e.badgeEl.className = 'sf-kpi-badge ' + (ok ? 'good' : 'bad');
              e.badgeEl.textContent = ok ? (e.it.positiveLabel || '良好') : (e.it.negativeLabel || '注意');
              e.badgeEl.hidden = false;
            } else {
              e.badgeEl.hidden = true;
            }
          }
        });
      } else if (p.kind === 'breakdown') {
        p.items.forEach((it) => { if (it.editable && it.key) env[it.key] = it.value; });
        const fns = p.items.map((it) => (it.expr && !it.editable ? compileSafe(it.expr) : null));
        const bd = createBreakdownWidget(p, {
          onEdit: (it, _idx, val) => {
            if (it.key) env[it.key] = val;
            recompute();
          },
        });
        box.appendChild(bd.node);
        updaters.push((scope) => {
          const vals = p.items.map((it, i) => {
            if (it.editable) return it.key ? scope[it.key] : bd.localValues[i];
            if (!fns[i]) return NaN;
            try { return fns[i](scope); } catch (_err) { return NaN; }
          });
          bd.update(vals);
        });
      } else if (p.kind === 'bars') {
        const rows = p.items.map((it) => {
          const valEl = el('span');
          const fill = el('div', { className: 'ex-bar-fill', style: 'width:0%' });
          const row = el('div', { className: 'ex-bar-row' + (it.highlight ? ' hl' : '') }, [
            el('div', { className: 'ex-bar-head' }, [el('span', { text: it.label }), valEl]),
            el('div', { className: 'ex-bar-track' }, [fill]),
          ]);
          box.appendChild(row);
          return { it, fn: compileSafe(it.expr), valEl, fill };
        });
        updaters.push((scope) => {
          const vals = rows.map((r) => {
            if (!r.fn) return 0;
            try { const v = r.fn(scope); return Number.isFinite(v) ? v : 0; } catch (_err) { return 0; }
          });
          const maxV = Math.max(...vals.map((v) => Math.abs(v)), 1e-9);
          rows.forEach((r, i) => {
            r.valEl.textContent = fmtFixed(vals[i], p.digits, p.unit);
            r.fill.style.width = `${Math.max(2, (Math.abs(vals[i]) / maxV) * 100)}%`;
          });
        });
      } else if (p.kind === 'checklist') {
        const progressEl = el('div', { className: 'sf-check-head' });
        box.appendChild(progressEl);
        const listEl = el('div');
        const updateChecks = () => {
          const done = p.items.filter((it) => checkState[it.id]).length;
          progressEl.textContent = `完了 ${done} / ${p.items.length}`;
        };
        for (const it of p.items) {
          checkState[it.id] = !!it.defaultChecked;
          const cb = el('input', { type: 'checkbox' });
          cb.checked = !!it.defaultChecked;
          const row = el('label', { className: 'sf-check-item' + (cb.checked ? ' done' : '') }, [
            cb,
            el('span', {}, [
              el('span', { className: 'sf-check-lbl', text: it.label }),
              it.note ? el('span', { className: 'sf-check-note', text: it.note }) : null,
            ]),
          ]);
          cb.addEventListener('change', () => {
            checkState[it.id] = cb.checked;
            row.classList.toggle('done', cb.checked);
            updateChecks();
          });
          resetters.push(() => {
            cb.checked = !!it.defaultChecked;
            checkState[it.id] = !!it.defaultChecked;
            row.classList.toggle('done', cb.checked);
          });
          listEl.appendChild(row);
        }
        box.appendChild(listEl);
        updateChecks();
      } else if (p.kind === 'table') {
        const thead = el('thead', {}, [el('tr', {}, p.columns.map((col) => el('th', { text: col })))]);
        const tbody = el('tbody');
        const cellUpdaters = [];
        for (const row of p.rows) {
          const tr = el('tr');
          for (const cell of row) {
            const td = el('td');
            if ('expr' in cell) {
              const fn = compileSafe(cell.expr);
              cellUpdaters.push((scope) => {
                let v = NaN;
                if (fn) { try { v = fn(scope); } catch (_err) { v = NaN; } }
                td.textContent = fmtFixed(v, cell.digits, cell.unit);
              });
            } else {
              td.textContent = cell.text;
            }
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        box.appendChild(el('div', { className: 'sf-table-wrap' }, [el('table', { className: 'sf-table' }, [thead, tbody])]));
        updaters.push((scope) => cellUpdaters.forEach((fn) => fn(scope)));
      } else if (p.kind === 'note') {
        const pEl = el('p', { className: 'sf-note' });
        box.appendChild(pEl);
        updaters.push((scope) => {
          pEl.textContent = p.text.replace(/\\{(\\w+)\\}/g, (m, k) => (k in scope ? fmtNum(scope[k]) : m));
        });
      }
      panelsEl.appendChild(box);
    }

    let lastScope = {};
    function recompute() {
      const scope = { ...env };
      for (const d of derivedFns) {
        let v = NaN;
        if (d.fn) { try { v = d.fn(scope); } catch (_err) { v = NaN; } }
        scope[d.key] = v;
      }
      lastScope = scope;
      updaters.forEach((fn) => fn(scope));
    }

    setStateProvider(() => {
      const out = {};
      for (const c of SPEC.controls) {
        if (c.kind === 'toggle') out[c.label] = env[c.key] ? 'ON' : 'OFF';
        else if (c.kind === 'select') {
          const opt = c.options.find((o) => o.value === env[c.key]);
          out[c.label] = opt ? opt.label : String(env[c.key]);
        } else {
          out[c.label] = `${fmtNum(env[c.key])}${c.unit}`;
        }
      }
      for (const d of SPEC.derived) {
        if (Number.isFinite(lastScope[d.key])) out[d.key] = fmtNum(lastScope[d.key]);
      }
      for (const [cid, checked] of Object.entries(checkState)) {
        out['check:' + cid] = checked ? '完了' : '未完了';
      }
      return out;
    });

    if (resetters.length) {
      headActions.appendChild(el('button', {
        className: 'btn', type: 'button', text: '初期値に戻す',
        onClick: () => { resetters.forEach((fn) => fn()); recompute(); },
      }));
    }

    const layout = el('div', { className: 'sf-layout' });
    if (controlsEl) layout.appendChild(controlsEl);
    layout.appendChild(panelsEl);
    app.appendChild(layout);
    recompute();
  }
"""
