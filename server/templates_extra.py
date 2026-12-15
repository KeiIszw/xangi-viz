"""xangi-viz の追加テンプレート（calculator / timeline / step_explainer / quiz）。

ChatGPT の Intelligent UI や Claude のインライン図で多用される部品のうち、
既存 4 種（数式スライダー・チャート・フロー図・重み付き比較）では表せないものを補う。

- calculator     : 複数入力 → 複数出力の計算機（返済額・油圧・単位換算など）
- timeline       : 日付付きの出来事を年ごとに並べ、分類で絞り込む（研究史・論文の流れ）
- step_explainer : 手順・導出・アルゴリズムを 1 ステップずつ送って読む
- quiz           : 選択式の確認問題（解説付き・採点あり）

検証（Python）と描画（JS 文字列）をこのモジュールにまとめ、templates.py の
render_widget_html() が EXTRA_CSS / EXTRA_JS を単一 HTML に埋め込む。
EXTRA_JS は templates.py 側の IIFE 内に挿入されるため、el / app / headActions /
compileExpr / fmtNum / COLORS をそのまま使える。f-string ではないので波括弧は通常どおり書く。
"""

from __future__ import annotations

from typing import Any

from spec_common import TemplateValidationError, _require_number, _require_str


# ---------------------------------------------------------------------------
# スキーマ例（GET /api/templates/<type>/schema で 1 種ずつ返す）
# ---------------------------------------------------------------------------
EXTRA_CATALOG: dict[str, dict[str, Any]] = {
    "calculator": {
        "type": "calculator",
        "label": "計算機",
        "description": "複数の入力値から結果を即時計算する。出力の expr は入力と前の出力の key を参照できる。",
        "example": {
            "type": "calculator",
            "title": "ローン返済シミュレーター",
            "takeaway": "期間を延ばすと月々は下がるが、利息総額は大きく増える",
            "inputs": [
                {"key": "P", "label": "借入額", "min": 100, "max": 5000, "step": 10, "default": 3000, "unit": "万円"},
                {"key": "r", "label": "年利", "min": 0.1, "max": 5, "step": 0.05, "default": 1.5, "unit": "%"},
                {"key": "n", "label": "期間", "min": 5, "max": 35, "step": 1, "default": 35, "unit": "年"},
            ],
            "outputs": [
                {"key": "m", "label": "月々の返済", "expr": "P*10000*(r/1200)/(1-(1+r/1200)^(-n*12))", "unit": "円", "digits": 0, "primary": True},
                {"key": "total", "label": "総返済額", "expr": "m*n*12/10000", "unit": "万円", "digits": 0},
                {"key": "interest", "label": "利息総額", "expr": "total-P", "unit": "万円", "digits": 0},
            ],
        },
    },
    "timeline": {
        "type": "timeline",
        "label": "タイムライン",
        "description": "日付付きの出来事を時系列に並べ、分類チップで絞り込み、クリックで詳細を開く。",
        "example": {
            "type": "timeline",
            "title": "自律掘削研究の流れ",
            "takeaway": "2023 年以降は強化学習と大規模事前学習が中心になった",
            "events": [
                {"date": "2017-10", "label": "Planning and Control for Autonomous Excavation", "group": "最適化", "detail": "計画と制御の古典的な枠組み"},
                {"date": "2020", "label": "Expert-Emulating Trajectory", "group": "熟練模倣"},
                {"date": "2023", "label": "Offline RL for Rigid Objects", "group": "強化学習"},
                {"date": "2024", "label": "ExACT", "group": "E2E", "detail": "Action Chunking Transformer を掘削に適用"},
                {"date": "2025-09", "label": "ExT", "group": "E2E", "detail": "大規模マルチタスク事前学習"},
            ],
        },
    },
    "step_explainer": {
        "type": "step_explainer",
        "label": "ステップ解説",
        "description": "手順・導出・アルゴリズムを 1 ステップずつ送りながら読む。式とメモを添えられる。",
        "example": {
            "type": "step_explainer",
            "title": "PID 制御の 1 周期",
            "takeaway": "誤差の現在・累積・変化率の 3 つを足して操作量を決める",
            "steps": [
                {"title": "誤差を測る", "body": "目標値とセンサ値の差を取る。", "formula": "e = r - y"},
                {"title": "比例項", "body": "誤差に比例した力で戻す。", "formula": "P = Kp · e"},
                {"title": "積分項", "body": "残り続ける偏差を消す。", "formula": "I = Ki · Σe·dt"},
                {"title": "微分項", "body": "急な変化を抑える。", "formula": "D = Kd · de/dt", "note": "ノイズに弱いのでフィルタを併用する"},
                {"title": "合成して出力", "body": "3 項を足して操作量にする。", "formula": "u = P + I + D"},
            ],
        },
    },
    "quiz": {
        "type": "quiz",
        "label": "確認クイズ",
        "description": "選択式の問題を解いて、正誤と解説を確認する。最後に正答数を表示する。",
        "example": {
            "type": "quiz",
            "title": "オームの法則 確認テスト",
            "takeaway": "式の変形と単位の対応を確認する",
            "questions": [
                {"q": "12 V の電源に 4 Ω の抵抗をつないだ時の電流は？", "choices": ["0.33 A", "3 A", "48 A"], "answer": 1, "explanation": "I = V / R = 12 / 4 = 3 A"},
                {"q": "抵抗を 2 倍にすると消費電力（電圧一定）は？", "choices": ["2 倍", "1/2", "変わらない"], "answer": 1, "explanation": "P = V² / R なので R が 2 倍で 1/2"},
            ],
        },
    },
}


def _require_list(raw: dict[str, Any], key: str, lo: int, hi: int) -> list[Any]:
    """raw[key] が lo〜hi 個の配列であることを確かめて返す。"""
    value = raw.get(key)
    if not isinstance(value, list) or not (lo <= len(value) <= hi):
        raise TemplateValidationError(f"'{key}' は {lo}〜{hi} 個の配列で指定してください")
    return value


def _require_obj(item: Any, where: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise TemplateValidationError(f"{where} はオブジェクトで指定してください")
    return item


def _base(raw: dict[str, Any], kind: str, title: str, subtitle: str, summary: str) -> dict[str, Any]:
    return {"type": kind, "title": title, "subtitle": subtitle, "summary": summary}


def _validate_calculator(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    inputs = []
    keys: set[str] = set()
    for i, item in enumerate(_require_list(raw, "inputs", 1, 10)):
        item = _require_obj(item, f"inputs[{i}]")
        key = _require_str(item, "key", required=True)
        if not key.isidentifier() or key in keys:
            raise TemplateValidationError(f"inputs[{i}].key '{key}' は重複しない英数字識別子にしてください")
        keys.add(key)
        lo = _require_number(item.get("min", 0), f"inputs[{i}].min")
        hi = _require_number(item.get("max", 100), f"inputs[{i}].max")
        if lo >= hi:
            raise TemplateValidationError(f"inputs[{i}] は min < max にしてください")
        step = _require_number(item.get("step", (hi - lo) / 100), f"inputs[{i}].step")
        default = _require_number(item.get("default", lo), f"inputs[{i}].default")
        inputs.append({
            "key": key, "label": _require_str(item, "label", default=key),
            "min": lo, "max": hi, "step": step if step > 0 else (hi - lo) / 100,
            "default": min(max(default, lo), hi), "unit": _require_str(item, "unit", default=""),
        })

    outputs = []
    for i, item in enumerate(_require_list(raw, "outputs", 1, 10)):
        item = _require_obj(item, f"outputs[{i}]")
        key = _require_str(item, "key", default=f"out{i}")
        if not key.isidentifier() or key in keys:
            raise TemplateValidationError(f"outputs[{i}].key '{key}' は入力と重複しない英数字識別子にしてください")
        keys.add(key)
        expr = _require_str(item, "expr", required=True)
        if len(expr) > 300:
            raise TemplateValidationError(f"outputs[{i}].expr が長すぎます（最大 300 文字）")
        digits = item.get("digits", 2)
        outputs.append({
            "key": key, "label": _require_str(item, "label", default=key), "expr": expr,
            "unit": _require_str(item, "unit", default=""),
            "digits": int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 2,
            "primary": bool(item.get("primary", False)),
        })
    return {**_base(raw, "calculator", title, subtitle, summary), "inputs": inputs, "outputs": outputs}


def _validate_timeline(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    events = []
    for i, item in enumerate(_require_list(raw, "events", 1, 120)):
        item = _require_obj(item, f"events[{i}]")
        date = item.get("date")
        if isinstance(date, (int, float)) and not isinstance(date, bool):
            date = str(int(date))
        if not isinstance(date, str) or not date.strip():
            raise TemplateValidationError(f"events[{i}].date は '2024' や '2024-05' の形式で指定してください")
        events.append({
            "date": date.strip()[:10],
            "label": _require_str(item, "label", required=True),
            "group": _require_str(item, "group", default=""),
            "detail": _require_str(item, "detail", default=""),
        })
    # 文字列の日付は 'YYYY' / 'YYYY-MM' / 'YYYY-MM-DD' を想定し、辞書順＝時系列順で並べる。
    events.sort(key=lambda e: e["date"])
    return {**_base(raw, "timeline", title, subtitle, summary), "events": events}


def _validate_step_explainer(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    steps = []
    for i, item in enumerate(_require_list(raw, "steps", 1, 30)):
        item = _require_obj(item, f"steps[{i}]")
        steps.append({
            "title": _require_str(item, "title", required=True),
            "body": _require_str(item, "body", default=""),
            "formula": _require_str(item, "formula", default=""),
            "note": _require_str(item, "note", default=""),
        })
    return {**_base(raw, "step_explainer", title, subtitle, summary), "steps": steps}


def _validate_quiz(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    questions = []
    for i, item in enumerate(_require_list(raw, "questions", 1, 30)):
        item = _require_obj(item, f"questions[{i}]")
        choices = item.get("choices")
        if not isinstance(choices, list) or not (2 <= len(choices) <= 6) or not all(isinstance(c, str) for c in choices):
            raise TemplateValidationError(f"questions[{i}].choices は 2〜6 個の文字列配列で指定してください")
        answer = item.get("answer")
        if not isinstance(answer, int) or isinstance(answer, bool) or not (0 <= answer < len(choices)):
            raise TemplateValidationError(f"questions[{i}].answer は choices の 0 始まりの添字で指定してください")
        questions.append({
            "q": _require_str(item, "q", required=True),
            "choices": choices,
            "answer": answer,
            "explanation": _require_str(item, "explanation", default=""),
        })
    return {**_base(raw, "quiz", title, subtitle, summary), "questions": questions}


EXTRA_VALIDATORS = {
    "calculator": _validate_calculator,
    "timeline": _validate_timeline,
    "step_explainer": _validate_step_explainer,
    "quiz": _validate_quiz,
}


def assess_extra_value(spec: dict[str, Any]) -> list[str]:
    """追加テンプレートの「図にする価値が低い」理由を返す（基準は templates.assess_value と同じ考え方）。"""
    kind = spec["type"]
    if kind == "calculator" and len(spec["inputs"]) < 2 and len(spec["outputs"]) < 2:
        return ["入力 1 つ・出力 1 つの計算は式を文章で示せば足りる"]
    if kind == "timeline" and len(spec["events"]) < 5:
        return [f"出来事が {len(spec['events'])} 件しかない（箇条書きで足りる）"]
    if kind == "step_explainer" and len(spec["steps"]) < 3:
        return ["2 ステップ以下の手順は番号付きリストで足りる"]
    if kind == "quiz" and len(spec["questions"]) < 2:
        return ["1 問だけなら本文で問えば足りる"]
    return []


# ---------------------------------------------------------------------------
# 描画（CSS / JS）
# ---------------------------------------------------------------------------
EXTRA_CSS = """
.calc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
.stat { border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; background: var(--surface-2); }
.stat.primary { background: var(--accent-soft); border-color: var(--accent); }
.stat-label { font-size: 12px; color: var(--muted); }
.stat-value { font-size: 22px; font-weight: 650; font-variant-numeric: tabular-nums; }
.stat.primary .stat-value { color: var(--accent); font-size: 26px; }
.stat-unit { font-size: 12px; color: var(--muted); margin-left: 3px; font-weight: 400; }
.num-input { width: 92px; padding: 3px 6px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--surface); color: var(--text); font: inherit; font-size: 12.5px; text-align: right; }
.tl-filters { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.tl-year { display: grid; grid-template-columns: 56px 1fr; gap: 10px; padding: 6px 0; border-top: 1px solid var(--grid); }
.tl-year:first-child { border-top: none; }
.tl-year-label { font-weight: 650; font-variant-numeric: tabular-nums; color: var(--muted); padding-top: 4px; }
.tl-events { display: flex; flex-direction: column; gap: 6px; }
.tl-event { display: flex; gap: 8px; align-items: flex-start; text-align: left; width: 100%; padding: 6px 10px;
  border: 1px solid var(--border); border-radius: 10px; background: var(--surface); color: var(--text);
  font: inherit; cursor: pointer; }
.tl-event:hover, .tl-event[aria-expanded="true"] { border-color: var(--accent); }
.tl-dot { width: 9px; height: 9px; border-radius: 50%; margin-top: 6px; flex-shrink: 0; }
.tl-date { font-size: 11.5px; color: var(--muted); margin-right: 6px; font-variant-numeric: tabular-nums; }
.tl-detail { margin: 4px 0 0; font-size: 12.5px; color: var(--muted); }
.step-progress { display: flex; gap: 6px; margin-bottom: 12px; flex-wrap: wrap; }
.step-dot { min-width: 26px; height: 26px; border-radius: 13px; border: 1px solid var(--border); background: var(--surface-2);
  color: var(--muted); font: inherit; font-size: 12px; cursor: pointer; }
.step-dot.done { background: var(--accent-soft); color: var(--accent); border-color: transparent; }
.step-dot.current { background: var(--accent); color: var(--surface); border-color: var(--accent); font-weight: 650; }
.step-card { border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; min-height: 120px; }
.step-card h2 { margin: 0 0 6px; font-size: 15px; }
.step-card p { margin: 0 0 8px; }
.step-formula { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: var(--surface-2);
  border-radius: 8px; padding: 8px 10px; margin: 6px 0; overflow-x: auto; }
.step-note { font-size: 12.5px; color: var(--muted); border-left: 3px solid var(--accent); padding-left: 8px; }
.step-nav { display: flex; justify-content: space-between; margin-top: 12px; }
.quiz-q { border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; margin-bottom: 10px; }
.quiz-q h2 { margin: 0 0 8px; font-size: 14px; font-weight: 600; }
.quiz-choices { display: flex; flex-direction: column; gap: 6px; }
.quiz-choice { text-align: left; padding: 7px 10px; border: 1px solid var(--border); border-radius: 9px;
  background: var(--surface); color: var(--text); font: inherit; cursor: pointer; }
.quiz-choice:hover:not(:disabled) { border-color: var(--accent); }
.quiz-choice.correct { border-color: var(--c2); background: color-mix(in srgb, var(--c2) 14%, transparent); }
.quiz-choice.wrong { border-color: var(--c4); background: color-mix(in srgb, var(--c4) 14%, transparent); }
.quiz-choice:disabled { cursor: default; }
.quiz-expl { margin: 8px 0 0; font-size: 12.5px; color: var(--muted); }
.quiz-score { font-weight: 650; }
"""

EXTRA_JS = r"""
  // ===== calculator: 入力スライダー＋数値欄 → 出力タイル（出力は前の出力も参照できる） =====
  function renderCalculator() {
    const env = {};
    for (const inp of SPEC.inputs) env[inp.key] = inp.default;
    const outs = SPEC.outputs.map((o) => {
      try { return { ...o, fn: compileExpr(o.expr), err: null }; }
      catch (err) { return { ...o, fn: null, err: String(err.message || err) }; }
    });
    const tiles = el('div', { className: 'calc-grid' });
    const valueEls = {};
    for (const o of outs) {
      const v = el('span', { text: '…' });
      valueEls[o.key] = v;
      tiles.appendChild(el('div', { className: 'stat' + (o.primary ? ' primary' : '') }, [
        el('div', { className: 'stat-label', text: o.label }),
        el('div', { className: 'stat-value' }, [v, o.unit ? el('span', { className: 'stat-unit', text: o.unit }) : null]),
      ]));
    }
    const controls = el('div', { className: 'controls' });
    for (const inp of SPEC.inputs) {
      const num = el('input', { className: 'num-input', type: 'number', min: inp.min, max: inp.max, step: inp.step, value: inp.default,
        'aria-label': inp.label });
      const range = el('input', { type: 'range', min: inp.min, max: inp.max, step: inp.step, value: inp.default, 'aria-label': inp.label });
      const set = (raw) => {
        const v = parseFloat(raw);
        if (!Number.isFinite(v)) return;
        env[inp.key] = v; num.value = String(v); range.value = String(v); compute();
      };
      range.addEventListener('input', (ev) => set(ev.target.value));
      num.addEventListener('change', (ev) => set(ev.target.value));
      controls.appendChild(el('div', { className: 'slider-row' }, [
        el('div', { className: 'slider-head' }, [
          el('span', { text: inp.label + (inp.unit ? `（${inp.unit}）` : '') }), num,
        ]),
        range,
      ]));
    }
    function fmt(v, digits) {
      if (!Number.isFinite(v)) return '—';
      return v.toLocaleString('ja-JP', { maximumFractionDigits: digits, minimumFractionDigits: 0 });
    }
    function compute() {
      const scope = { ...env };
      for (const o of outs) {
        let v = NaN;
        if (o.fn) { try { v = o.fn(scope); } catch (_e) { v = NaN; } }
        scope[o.key] = v;
        valueEls[o.key].textContent = o.err ? '式エラー' : fmt(v, o.digits);
      }
    }
    app.append(tiles, controls);
    compute();
  }

  // ===== timeline: 年ごとにまとめた出来事リスト＋分類フィルタ＋クリックで詳細 =====
  function renderTimeline() {
    const groups = [...new Set(SPEC.events.map((e) => e.group).filter(Boolean))];
    const colorOf = (g) => COLORS[Math.max(0, groups.indexOf(g)) % COLORS.length];
    const active = new Set(groups);
    const filters = el('div', { className: 'tl-filters' });
    const list = el('div');
    for (const g of groups) {
      const count = SPEC.events.filter((e) => e.group === g).length;
      const btn = el('button', { className: 'btn active', type: 'button', 'aria-pressed': 'true' }, [
        el('span', { className: 'tl-dot', style: `display:inline-block;margin:0 5px 0 0;background:${colorOf(g)}` }),
        `${g} ${count}`,
      ]);
      btn.addEventListener('click', () => {
        if (active.has(g)) active.delete(g); else active.add(g);
        btn.classList.toggle('active', active.has(g));
        btn.setAttribute('aria-pressed', String(active.has(g)));
        draw();
      });
      filters.appendChild(btn);
    }
    if (groups.length > 1) app.appendChild(filters);
    app.appendChild(list);
    function draw() {
      list.innerHTML = '';
      const shown = SPEC.events.filter((e) => !e.group || active.has(e.group));
      const byYear = new Map();
      for (const e of shown) {
        const y = e.date.slice(0, 4);
        if (!byYear.has(y)) byYear.set(y, []);
        byYear.get(y).push(e);
      }
      for (const [year, evs] of byYear) {
        const col = el('div', { className: 'tl-events' });
        for (const e of evs) {
          const detail = e.detail ? el('p', { className: 'tl-detail', text: e.detail, hidden: '' }) : null;
          const btn = el('button', { className: 'tl-event', type: 'button', 'aria-expanded': 'false' }, [
            el('span', { className: 'tl-dot', style: `background:${e.group ? colorOf(e.group) : 'var(--muted)'}` }),
            el('span', {}, [
              e.date.length > 4 ? el('span', { className: 'tl-date', text: e.date }) : null,
              el('span', { text: e.label }),
              detail,
            ]),
          ]);
          if (detail) btn.addEventListener('click', () => {
            const open = btn.getAttribute('aria-expanded') !== 'true';
            btn.setAttribute('aria-expanded', String(open));
            detail.hidden = !open;
          });
          col.appendChild(btn);
        }
        list.appendChild(el('div', { className: 'tl-year' }, [el('div', { className: 'tl-year-label', text: year }), col]));
      }
      if (!shown.length) list.appendChild(el('p', { className: 'tl-detail', text: '表示する出来事がありません' }));
    }
    draw();
  }

  // ===== step_explainer: 1 ステップずつ送る（← → キー対応） =====
  function renderStepExplainer() {
    let cur = 0;
    const progress = el('div', { className: 'step-progress' });
    const card = el('div', { className: 'step-card', 'aria-live': 'polite' });
    const prev = el('button', { className: 'btn', type: 'button', text: '← 前へ' });
    const next = el('button', { className: 'btn', type: 'button', text: '次へ →' });
    const all = el('button', { className: 'btn', type: 'button', text: 'すべて表示' });
    let showAll = false;
    prev.addEventListener('click', () => go(cur - 1));
    next.addEventListener('click', () => go(cur + 1));
    all.addEventListener('click', () => { showAll = !showAll; all.classList.toggle('active', showAll); draw(); });
    headActions.appendChild(all);
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'ArrowRight') go(cur + 1);
      if (ev.key === 'ArrowLeft') go(cur - 1);
    });
    SPEC.steps.forEach((s, i) => {
      const dot = el('button', { className: 'step-dot', type: 'button', text: String(i + 1), title: s.title, 'aria-label': `ステップ ${i + 1}: ${s.title}` });
      dot.addEventListener('click', () => go(i));
      progress.appendChild(dot);
    });
    const nav = el('div', { className: 'step-nav' }, [prev, next]);
    app.append(progress, card, nav);
    function go(i) { cur = Math.min(Math.max(i, 0), SPEC.steps.length - 1); showAll = false; all.classList.remove('active'); draw(); }
    function stepBody(s, i) {
      return [
        el('h2', { text: `${i + 1}. ${s.title}` }),
        s.body ? el('p', { text: s.body }) : null,
        s.formula ? el('div', { className: 'step-formula', text: s.formula }) : null,
        s.note ? el('p', { className: 'step-note', text: s.note }) : null,
      ];
    }
    function draw() {
      [...progress.children].forEach((d, i) => { d.className = 'step-dot' + (i === cur && !showAll ? ' current' : i < cur || showAll ? ' done' : ''); });
      card.innerHTML = '';
      if (showAll) SPEC.steps.forEach((s, i) => card.append(...stepBody(s, i).filter(Boolean)));
      else card.append(...stepBody(SPEC.steps[cur], cur).filter(Boolean));
      nav.hidden = showAll;
      prev.disabled = cur === 0;
      next.disabled = cur === SPEC.steps.length - 1;
    }
    draw();
  }

  // ===== quiz: 選んだ時点で正誤と解説を出し、正答数を集計する =====
  function renderQuiz() {
    const results = new Array(SPEC.questions.length).fill(null);
    const score = el('span', { className: 'quiz-score' });
    const reset = el('button', { className: 'btn', type: 'button', text: 'やり直す' });
    headActions.appendChild(reset);
    const list = el('div');
    app.append(list, el('p', {}, [score]));
    function build() {
      list.innerHTML = '';
      results.fill(null);
      SPEC.questions.forEach((q, qi) => {
        const expl = el('p', { className: 'quiz-expl', hidden: '' });
        const buttons = q.choices.map((c, ci) => el('button', { className: 'quiz-choice', type: 'button', text: `${String.fromCharCode(65 + ci)}. ${c}` }));
        buttons.forEach((b, ci) => b.addEventListener('click', () => {
          results[qi] = ci === q.answer;
          buttons.forEach((bb, i) => {
            bb.disabled = true;
            if (i === q.answer) bb.classList.add('correct');
            else if (i === ci) bb.classList.add('wrong');
          });
          expl.textContent = (results[qi] ? '正解。' : `不正解（正解: ${String.fromCharCode(65 + q.answer)}）。`) + (q.explanation ? ' ' + q.explanation : '');
          expl.hidden = false;
          updateScore();
        }));
        list.appendChild(el('div', { className: 'quiz-q' }, [
          el('h2', { text: `Q${qi + 1}. ${q.q}` }),
          el('div', { className: 'quiz-choices' }, buttons),
          expl,
        ]));
      });
      updateScore();
    }
    function updateScore() {
      const done = results.filter((r) => r !== null).length;
      const ok = results.filter((r) => r === true).length;
      score.textContent = done === results.length ? `結果: ${ok} / ${results.length} 問正解` : `回答 ${done} / ${results.length}`;
    }
    reset.addEventListener('click', build);
    build();
  }

  const EXTRA_RENDERERS = {
    calculator: renderCalculator,
    timeline: renderTimeline,
    step_explainer: renderStepExplainer,
    quiz: renderQuiz,
  };
"""
