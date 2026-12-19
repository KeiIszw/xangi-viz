"""xangi-viz の追加テンプレート（calculator / timeline / step_explainer / quiz）。

ChatGPT の Intelligent UI や Claude のインライン図で多用される部品のうち、
既存 4 種（数式スライダー・チャート・フロー図・重み付き比較）では表せないものを補う。

- calculator     : 複数入力 → 複数出力の計算機（返済額・油圧・単位換算など）
- timeline       : 日付付きの出来事を年ごとに並べ、分類で絞り込む（研究史・論文の流れ）
- step_explainer : 手順・導出・アルゴリズムを 1 ステップずつ送って読む
- quiz           : 選択式の確認問題（解説付き・採点あり）
- explainer      : 番号付きセクションにカード（画像・大きな数字・一本道の手順・棒比較・
                   カード一覧・縦タイムライン・選択で変わる結果・出典）を積む解説ページ。
                   ChatGPT Intelligent UI の「記事を視覚化」画面にならい、線の入り組んだ図を避ける。
- custom_html    : 上の型で表せない時だけ使う自由 HTML/CSS/JS（3D の回転模型・独自シミュレーション等）。
                   内側の iframe（sandbox="allow-scripts"、別オリジン扱い）に入れ、CSP で外部通信を禁じる。

検証（Python）と描画（JS 文字列）をこのモジュールにまとめ、templates.py の
render_widget_html() が EXTRA_CSS / EXTRA_JS を単一 HTML に埋め込む。
EXTRA_JS は templates.py 側の IIFE 内に挿入されるため、el / app / headActions /
compileExpr / fmtNum / COLORS をそのまま使える。f-string ではないので波括弧は通常どおり書く。
"""

from __future__ import annotations

import base64
import html as html_lib
from pathlib import Path
from typing import Any

from spec_common import TemplateValidationError, _require_number, _require_str
from surface_template import (
    SURFACE_CATALOG,
    SURFACE_CSS,
    SURFACE_JS,
    _validate_breakdown_items,
    assess_surface_value,
    validate_interactive_surface,
)


# ---------------------------------------------------------------------------
# スキーマ例（GET /api/templates/<type>/schema で 1 種ずつ返す）
# ---------------------------------------------------------------------------
EXTRA_CATALOG: dict[str, dict[str, Any]] = {
    "custom_html": {
        "type": "custom_html",
        "label": "自由 HTML（最後の手段）",
        "description": (
            "既存テンプレートで表せない時だけ使う。whyCustom に理由を必ず書く。css / html / js は合計 60KB まで。"
            "外部通信・外部ライブラリは使えない（canvas / SVG / DOM のみ）。xangiFollowup(text) で質問文をチャット入力欄へ送れる。"
            "デザイン規約: 面やボタンはニュートラル色（--bg --surface --surface-2 --text --muted --border）で揃え、"
            "色分けはチャート系列（--c0〜--c5）と意味色（--accent --ok --danger）に限定する。幅は 320〜840px で横スクロールさせない。"
        ),
        "example": {
            "type": "custom_html",
            "title": "振り子の位相",
            "takeaway": "長さを変えると周期が √L に比例して変わる",
            "whyCustom": "時間発展のアニメーションは既存テンプレートにない",
            "height": 320,
            "css": "canvas{width:100%;height:240px;display:block}label{font-size:14px}",
            "html": "<canvas id=c width=600 height=240></canvas><label>長さ L <input id=L type=range min=0.2 max=2 step=0.1 value=1></label>",
            "js": "const c=document.getElementById('c'),x=c.getContext('2d'),L=document.getElementById('L');let t=0;function f(){t+=0.016;const l=+L.value,a=0.6*Math.cos(Math.sqrt(9.8/l)*t);x.clearRect(0,0,600,240);x.beginPath();x.moveTo(300,10);const px=300+Math.sin(a)*l*100,py=10+Math.cos(a)*l*100;x.lineTo(px,py);x.strokeStyle=getComputedStyle(document.body).color;x.stroke();x.beginPath();x.arc(px,py,10,0,7);x.fill();requestAnimationFrame(f)}f();",
        },
    },
    "explainer": {
        "type": "explainer",
        "label": "カード解説ページ",
        "description": (
            "記事・製品・論文・概念を、番号付きセクションとカードで縦に並べて解説する。"
            "blocks の kind: hero / image / text / callout / stats / steps / bars / breakdown / cards / timeline / choice / sources。"
            "image にはワークスペースか /tmp の画像ファイルの絶対パスを渡す（PNG/JPEG/WebP/GIF、1 枚 800KB まで、HTML に埋め込まれる）。"
        ),
        "example": {
            "type": "explainer",
            "title": "Meet Skydive",
            "kicker": "OpenAI · 2026-12-14",
            "takeaway": "画面を連続映像で見ることで、従来の computer use より 10 倍以上速く操作する",
            "sections": [
                {"heading": "何が速くなったか", "blocks": [
                    {"kind": "stats", "items": [
                        {"value": "17×", "label": "応答速度", "note": "Default"},
                        {"value": "26×", "label": "応答速度", "note": "Fastest"},
                        {"value": "5.5×", "label": "タスク完了"}]},
                    {"kind": "bars", "title": "OSWorld 2.1 の 1 タスクあたり時間", "unit": "分", "lowerIsBetter": True,
                     "items": [{"label": "従来", "value": 11}, {"label": "Skydive", "value": 2, "highlight": True}]}]},
                {"heading": "仕組みの違い", "blocks": [
                    {"kind": "steps", "label": "従来", "items": ["撮影", "推論", "クリック", "撮影"]},
                    {"kind": "steps", "label": "Skydive", "items": ["映像と音声を連続送信", "GPT-6 が逐次判断", "操作"], "highlight": True}]},
                {"heading": "週あたりの利用目安", "blocks": [
                    {"kind": "choice", "label": "プラン", "options": [
                        {"label": "Pro 100", "value": "5 時間", "bar": 20},
                        {"label": "Pro 200", "value": "10 時間", "bar": 40},
                        {"label": "Pro 500", "value": "25 時間", "bar": 100}]},
                    {"kind": "sources", "items": [{"label": "OpenAI — Meet Skydive", "url": "https://openai.com/index/meet-skydive/"}]}]},
            ],
        },
    },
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


_BLOCK_KINDS = ("hero", "image", "text", "callout", "stats", "steps", "bars", "breakdown", "cards", "timeline", "choice", "sources")


# 値の根拠の種類（Open Intelligent UI の provenance 表示に倣う）。仮の値を本物のデータに見せないために使う。
BASIS_LABELS = {"sourced": "出典の値", "calculated": "計算値", "illustrative": "仮の値（例示）", "user": "入力された値"}


def _validate_basis(value: Any, where: str) -> str:
    if value in (None, ""):
        return ""
    if value not in BASIS_LABELS:
        raise TemplateValidationError(f"{where} は {', '.join(BASIS_LABELS)} のいずれかにしてください")
    return value


def _validate_block(item: Any, where: str) -> dict[str, Any]:
    """explainer の 1 ブロックを検証・正規化する。種類ごとに必要な項目だけを残す。"""
    item = _require_obj(item, where)
    kind = _require_str(item, "kind", required=True)
    if kind not in _BLOCK_KINDS:
        raise TemplateValidationError(f"{where}.kind '{kind}' は未対応です。対応: {', '.join(_BLOCK_KINDS)}")
    block: dict[str, Any] = {"kind": kind, "basis": _validate_basis(item.get("basis"), f"{where}.basis")}
    if kind in ("hero", "image"):
        block["image"] = _require_str(item, "image", required=True)
        block["caption"] = _require_str(item, "caption", default="")
        block["alt"] = _require_str(item, "alt", default=block["caption"])
    elif kind in ("text", "callout"):
        block["text"] = _require_str(item, "text", required=True)
    elif kind == "stats":
        block["items"] = [
            {"value": str(_require_obj(x, f"{where}.items[{i}]").get("value", "")),
             "label": _require_str(x, "label", default=""), "note": _require_str(x, "note", default="")}
            for i, x in enumerate(_require_list(item, "items", 1, 6))
        ]
    elif kind == "steps":
        items = _require_list(item, "items", 2, 8)
        if not all(isinstance(x, str) for x in items):
            raise TemplateValidationError(f"{where}.items は文字列の配列で指定してください")
        block.update({"label": _require_str(item, "label", default=""), "items": items,
                      "note": _require_str(item, "note", default=""), "highlight": bool(item.get("highlight", False))})
    elif kind == "bars":
        bars = []
        for i, x in enumerate(_require_list(item, "items", 1, 12)):
            x = _require_obj(x, f"{where}.items[{i}]")
            bars.append({"label": _require_str(x, "label", default=""),
                         "value": _require_number(x.get("value"), f"{where}.items[{i}].value"),
                         "display": _require_str(x, "display", default=""), "highlight": bool(x.get("highlight", False))})
        block.update({"title": _require_str(item, "title", default=""), "unit": _require_str(item, "unit", default=""),
                      "lowerIsBetter": bool(item.get("lowerIsBetter", False)), "note": _require_str(item, "note", default=""),
                      "items": bars})
    elif kind == "breakdown":
        digits = item.get("digits", 0)
        block.update({
            "title": _require_str(item, "title", default=""),
            "unit": _require_str(item, "unit", default=""),
            "digits": int(digits) if isinstance(digits, (int, float)) and 0 <= digits <= 6 else 0,
            "items": _validate_breakdown_items(item.get("items"), f"{where}.items", set(), allow_expr=False),
        })
    elif kind == "cards":
        block["items"] = []
        for i, x in enumerate(_require_list(item, "items", 1, 8)):
            x = _require_obj(x, f"{where}.items[{i}]")
            block["items"].append({"title": _require_str(x, "title", required=True), "body": _require_str(x, "body", default=""),
                                   "image": _require_str(x, "image", default="")})
    elif kind == "timeline":
        block["items"] = []
        for i, x in enumerate(_require_list(item, "items", 2, 12)):
            x = _require_obj(x, f"{where}.items[{i}]")
            date = x.get("date", "")
            block["items"].append({"date": str(date), "title": _require_str(x, "title", required=True),
                                   "body": _require_str(x, "body", default="")})
    elif kind == "choice":
        options = []
        for i, x in enumerate(_require_list(item, "options", 2, 8)):
            x = _require_obj(x, f"{where}.options[{i}]")
            bar = x.get("bar")
            options.append({"label": _require_str(x, "label", required=True), "value": str(x.get("value", "")),
                            "note": _require_str(x, "note", default=""),
                            "bar": max(0.0, min(100.0, float(bar))) if isinstance(bar, (int, float)) and not isinstance(bar, bool) else None})
        block.update({"label": _require_str(item, "label", default=""), "options": options})
    elif kind == "sources":
        block["items"] = []
        for i, x in enumerate(_require_list(item, "items", 1, 10)):
            x = _require_obj(x, f"{where}.items[{i}]")
            url = _require_str(x, "url", default="")
            if url and not url.startswith(("https://", "http://")):
                raise TemplateValidationError(f"{where}.items[{i}].url は http(s) の URL にしてください")
            block["items"].append({"label": _require_str(x, "label", default=url), "url": url})
    return block


def _validate_explainer(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    sections = []
    for si, sec in enumerate(_require_list(raw, "sections", 1, 12)):
        sec = _require_obj(sec, f"sections[{si}]")
        sections.append({
            "heading": _require_str(sec, "heading", default=""),
            "lead": _require_str(sec, "lead", default=""),
            "blocks": [_validate_block(b, f"sections[{si}].blocks[{bi}]")
                       for bi, b in enumerate(_require_list(sec, "blocks", 1, 10))],
        })
    return {**_base(raw, "explainer", title, subtitle, summary),
            "kicker": _require_str(raw, "kicker", default=""), "sections": sections}


# 画像は HTML へ data URI で埋め込む（生成 HTML を外部通信なしで完結させ、Discord 閲覧 URL でも同じ表示にするため）。
# SVG はスクリプトを含められるので受け付けない。
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_IMAGE_BYTES = 800 * 1024
MAX_TOTAL_IMAGE_BYTES = 4 * 1024 * 1024


def embed_images(spec: dict[str, Any], allowed_roots: list[Path]) -> dict[str, Any]:
    """explainer の image 指定（ローカル絶対パス）を data URI に置き換える。

    URL は受け付けない（拡張は外部通信しない方針。画像は AI 側で取得・切り抜きしてから渡す）。
    パスは allowed_roots（ワークスペースと /tmp）配下の実ファイルに限る。
    """
    if spec.get("type") != "explainer":
        return spec
    roots = [r.resolve() for r in allowed_roots]
    total = 0

    def to_data_uri(value: str, where: str) -> str:
        nonlocal total
        # すでに埋め込み済みの data URI（版更新で既存 spec を引き継ぐ場合）はそのまま通す。
        if value.startswith("data:image/"):
            return value
        if value.startswith(("http://", "https://")):
            raise TemplateValidationError(f"{where}: 画像 URL は使えません。ダウンロードしてワークスペースか /tmp に保存し、その絶対パスを渡してください")
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise TemplateValidationError(f"{where}: 画像は絶対パスで指定してください")
        path = path.resolve()
        if not any(path.is_relative_to(root) for root in roots):
            raise TemplateValidationError(f"{where}: 画像はワークスペースか /tmp 配下に置いてください")
        mime = _IMAGE_TYPES.get(path.suffix.lower())
        if mime is None:
            raise TemplateValidationError(f"{where}: 画像は PNG / JPEG / WebP / GIF にしてください")
        if not path.is_file():
            raise TemplateValidationError(f"{where}: 画像ファイルが見つかりません: {path}")
        data = path.read_bytes()
        if len(data) > MAX_IMAGE_BYTES:
            raise TemplateValidationError(f"{where}: 画像が大きすぎます（{len(data) // 1024}KB、上限 {MAX_IMAGE_BYTES // 1024}KB）。縮小・切り抜きしてください")
        total += len(data)
        if total > MAX_TOTAL_IMAGE_BYTES:
            raise TemplateValidationError(f"画像の合計が上限 {MAX_TOTAL_IMAGE_BYTES // 1024 // 1024}MB を超えました")
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    for si, sec in enumerate(spec["sections"]):
        for bi, block in enumerate(sec["blocks"]):
            where = f"sections[{si}].blocks[{bi}]"
            if block["kind"] in ("hero", "image"):
                block["image"] = to_data_uri(block["image"], where)
            elif block["kind"] == "cards":
                for ci, card in enumerate(block["items"]):
                    if card["image"]:
                        card["image"] = to_data_uri(card["image"], f"{where}.items[{ci}]")
    return spec


MAX_CUSTOM_BYTES = 60 * 1024

# 内側の文書の固定部分。CSP で外部への通信（fetch・画像・フォント・フォーム送信・遷移）を禁じ、
# インラインの style / script と data: 画像だけを許す。親テーマと同じニュートラル面＋チャート系列パレットを渡す。
_CUSTOM_HEAD = """<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<style>:root{--bg:#fff;--surface:#fff;--surface-2:#f1f0ec;--text:#2f2e2a;--muted:#6b6a64;--border:#d8d7d4;--accent:#155f9f;--ok:#2b8a5b;--danger:#c73e5a;--c0:#155f9f;--c1:#d96b27;--c2:#2b8a5b;--c3:#8b46b8;--c4:#c73e5a;--c5:#17869a}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){--bg:#242424;--surface:#242424;--surface-2:#2d2d2d;--text:#efefed;--muted:#a8a7a1;--border:#3f3f3c;--accent:#7ec0f5;--ok:#63c792;--danger:#f07187;--c0:#7ec0f5;--c1:#f4a261;--c2:#63c792;--c3:#c792ea;--c4:#f07187;--c5:#56c2d6}}
:root[data-theme=dark]{--bg:#242424;--surface:#242424;--surface-2:#2d2d2d;--text:#efefed;--muted:#a8a7a1;--border:#3f3f3c;--accent:#7ec0f5;--ok:#63c792;--danger:#f07187;--c0:#7ec0f5;--c1:#f4a261;--c2:#63c792;--c3:#c792ea;--c4:#f07187;--c5:#56c2d6}
*{box-sizing:border-box}body{margin:0;padding:4px;max-width:100%;overflow-x:hidden;background:transparent;color:var(--text);font:15px/1.55 Inter,system-ui,-apple-system,"Noto Sans JP",sans-serif;font-variant-numeric:tabular-nums}
input,button,select{font:inherit}</style>
<script>addEventListener('message',function(e){var m=e.data;if(e.source===parent&&m&&m.type==='xangi.appearance'&&(m.colorScheme==='dark'||m.colorScheme==='light'))document.documentElement.setAttribute('data-theme',m.colorScheme)});
function xangiFollowup(text){parent.postMessage({type:'xangi-viz.followup',schemaVersion:1,text:String(text).slice(0,2000)},'*')}</script>"""


def _validate_custom_html(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    why = _require_str(raw, "whyCustom", required=True)
    css = _require_str(raw, "css", default="")
    body = _require_str(raw, "html", required=True)
    js = _require_str(raw, "js", default="")
    if len((css + body + js).encode("utf-8")) > MAX_CUSTOM_BYTES:
        raise TemplateValidationError(f"css / html / js の合計が {MAX_CUSTOM_BYTES // 1024}KB を超えています")
    height = raw.get("height", 360)
    height = int(height) if isinstance(height, (int, float)) and not isinstance(height, bool) else 360
    # 閉じタグで内側の <style> / <script> を抜け出されないよう "</" を無害化する。
    css_safe = css.replace("</", "<\\/")
    js_safe = js.replace("</", "<\\/")
    srcdoc = (f"<!doctype html><html lang=\"ja\"><head>{_CUSTOM_HEAD}<style>{css_safe}</style></head>"
              f"<body>{body}<script>{js_safe}</script></body></html>")
    return {**_base(raw, "custom_html", title, subtitle, summary), "whyCustom": why,
            "height": min(max(height, 160), 1400), "srcdoc": srcdoc}


EXTRA_CATALOG.update(SURFACE_CATALOG)

EXTRA_VALIDATORS = {
    "interactive_surface": validate_interactive_surface,
    "custom_html": _validate_custom_html,
    "explainer": _validate_explainer,
    "calculator": _validate_calculator,
    "timeline": _validate_timeline,
    "step_explainer": _validate_step_explainer,
    "quiz": _validate_quiz,
}


def assess_extra_value(spec: dict[str, Any]) -> list[str]:
    """追加テンプレートの「図にする価値が低い」理由を返す（基準は templates.assess_value と同じ考え方）。"""
    kind = spec["type"]
    if kind == "interactive_surface":
        return assess_surface_value(spec)
    if kind == "calculator" and len(spec["inputs"]) < 2 and len(spec["outputs"]) < 2:
        return ["入力 1 つ・出力 1 つの計算は式を文章で示せば足りる"]
    if kind == "timeline" and len(spec["events"]) < 5:
        return [f"出来事が {len(spec['events'])} 件しかない（箇条書きで足りる）"]
    if kind == "step_explainer" and len(spec["steps"]) < 3:
        return ["2 ステップ以下の手順は番号付きリストで足りる"]
    if kind == "quiz" and len(spec["questions"]) < 2:
        return ["1 問だけなら本文で問えば足りる"]
    if kind == "explainer":
        blocks = sum(len(sec["blocks"]) for sec in spec["sections"])
        if blocks < 3:
            return [f"ブロックが {blocks} 個しかない（文章で足りる）"]
    return []


# ---------------------------------------------------------------------------
# 描画（CSS / JS）
# ---------------------------------------------------------------------------
EXTRA_CSS = """
.calc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
.stat { border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; background: var(--surface-2); }
.stat.primary { background: var(--accent-soft); border-color: var(--accent); }
.stat-label { font-size: 12.5px; color: var(--muted); }
.stat-value { font-size: 22px; font-weight: 650; font-variant-numeric: tabular-nums; }
.stat.primary .stat-value { color: var(--accent); font-size: 26px; }
.stat-unit { font-size: 12.5px; color: var(--muted); margin-left: 3px; font-weight: 400; }
.num-input { width: 92px; padding: 3px 6px; border: 1px solid var(--border); border-radius: 6px;
  background: var(--surface); color: var(--text); font: inherit; font-size: 13px; text-align: right; }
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
.tl-date { font-size: 12.5px; color: var(--muted); margin-right: 6px; font-variant-numeric: tabular-nums; }
.tl-detail { margin: 4px 0 0; font-size: 13px; color: var(--muted); }
.step-progress { display: flex; gap: 6px; margin-bottom: 12px; flex-wrap: wrap; }
.step-dot { min-width: 26px; height: 26px; border-radius: 13px; border: 1px solid var(--border); background: var(--surface-2);
  color: var(--muted); font: inherit; font-size: 12.5px; cursor: pointer; }
.step-dot.done { background: var(--accent-soft); color: var(--accent); border-color: transparent; }
.step-dot.current { background: var(--accent); color: var(--surface); border-color: var(--accent); font-weight: 650; }
.step-card { border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; min-height: 120px; }
.step-card h2 { margin: 0 0 6px; font-size: 16px; }
.step-card p { margin: 0 0 8px; }
.step-formula { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: var(--surface-2);
  border-radius: 8px; padding: 8px 10px; margin: 6px 0; overflow-x: auto; }
.step-note { font-size: 13px; color: var(--muted); border-left: 3px solid var(--accent); padding-left: 8px; }
.step-nav { display: flex; justify-content: space-between; margin-top: 12px; }
.quiz-q { border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; margin-bottom: 10px; }
.quiz-q h2 { margin: 0 0 8px; font-size: 15px; font-weight: 600; }
.quiz-choices { display: flex; flex-direction: column; gap: 6px; }
.quiz-choice { text-align: left; padding: 7px 10px; border: 1px solid var(--border); border-radius: 9px;
  background: var(--surface); color: var(--text); font: inherit; cursor: pointer; }
.quiz-choice:hover:not(:disabled) { border-color: var(--accent); }
.quiz-choice.correct { border-color: var(--c2); background: color-mix(in srgb, var(--c2) 14%, transparent); }
.quiz-choice.wrong { border-color: var(--c4); background: color-mix(in srgb, var(--c4) 14%, transparent); }
.quiz-choice:disabled { cursor: default; }
.quiz-expl { margin: 8px 0 0; font-size: 13px; color: var(--muted); }
.quiz-score { font-weight: 650; }
.ex-kicker { font-size: 12.5px; color: var(--muted); letter-spacing: .04em; text-transform: uppercase; margin: 0 0 4px; }
.ex-section { margin: 22px 0 0; }
.ex-section:first-of-type { margin-top: 4px; }
.ex-h { margin: 0 0 4px; font-size: 16px; font-weight: 650; }
.ex-num { color: var(--muted); font-variant-numeric: tabular-nums; margin-right: 6px; }
.ex-lead { margin: 0 0 10px; color: var(--muted); font-size: 13.5px; }
.ex-block { border: 1px solid var(--border); border-radius: 14px; padding: 14px; margin-top: 10px; background: var(--surface); }
.ex-block.bare { border: none; padding: 0; background: transparent; }
.ex-img { display: block; width: 100%; height: auto; border-radius: 12px; }
.ex-caption { margin: 6px 2px 0; font-size: 12.5px; color: var(--muted); }
.ex-callout { background: var(--accent-soft); border: none; }
.ex-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 12px; }
.ex-stat-v { font-size: 28px; font-weight: 700; color: var(--accent); line-height: 1.1; font-variant-numeric: tabular-nums; }
.ex-stat-l { font-size: 13px; margin-top: 2px; }
.ex-stat-n { font-size: 12.5px; color: var(--muted); }
.ex-steps-label { font-size: 12.5px; color: var(--muted); font-weight: 600; margin-bottom: 8px; }
.ex-steps { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.ex-chip { border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px; background: var(--surface-2); font-size: 13.5px; }
.ex-steps.hl .ex-chip { border-color: var(--accent); background: var(--accent-soft); font-weight: 600; }
.ex-arrow { color: var(--muted); font-size: 14px; }
.ex-bar-title { font-weight: 600; margin-bottom: 2px; }
.ex-bar-note { font-size: 12.5px; color: var(--muted); margin-bottom: 8px; }
.ex-bar-row { margin-top: 8px; }
.ex-bar-head { display: flex; justify-content: space-between; font-size: 13.5px; }
.ex-bar-track { height: 10px; border-radius: 5px; background: var(--surface-2); margin-top: 4px; overflow: hidden; }
.ex-bar-fill { height: 100%; border-radius: 5px; background: var(--muted); opacity: .55; }
.ex-bar-row.hl .ex-bar-fill { background: var(--accent); opacity: 1; }
.ex-bar-row.hl .ex-bar-head { font-weight: 650; color: var(--accent); }
.ex-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
/* 2 枚・4 枚は 2 列に固定し、3+1 のような半端な折り返しを避ける */
.ex-cards.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
@media (max-width: 480px) { .ex-cards.two { grid-template-columns: 1fr; } }
.ex-card { border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: var(--surface); }
.ex-card img { display: block; width: 100%; aspect-ratio: 16 / 10; object-fit: cover; }
.ex-card-b { padding: 10px 12px; }
.ex-card-t { font-weight: 650; margin: 0 0 2px; }
.ex-card-d { font-size: 13px; color: var(--muted); margin: 0; }
.ex-tl { list-style: none; margin: 0; padding: 0; }
.ex-tl li { position: relative; padding: 0 0 14px 22px; }
.ex-tl li::before { content: ""; position: absolute; left: 4px; top: 7px; width: 9px; height: 9px; border-radius: 50%; background: var(--accent); }
.ex-tl li:not(:last-child)::after { content: ""; position: absolute; left: 8px; top: 18px; bottom: 0; width: 1px; background: var(--border); }
.ex-tl-d { font-size: 12.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.ex-tl-t { font-weight: 600; }
.ex-tl-b { font-size: 13px; color: var(--muted); }
.ex-choice-opts { display: flex; flex-direction: column; gap: 6px; margin: 8px 0 12px; }
.ex-choice-opts label { display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 14px; }
.ex-choice-v { font-size: 26px; font-weight: 700; }
.ex-src { margin: 0; padding-left: 18px; font-size: 13px; }
.ex-src a { color: var(--accent); word-break: break-all; }
.ex-basis-wrap { margin-top: 10px; }
.custom-frame { display: block; width: 100%; border: 0; border-radius: 12px; background: transparent; }
.custom-note { margin: 6px 0 0; font-size: 12.5px; color: var(--muted); }
.ex-basis-wrap > .ex-block, .ex-basis-wrap > .ex-cards { margin-top: 4px; }
""" + SURFACE_CSS

EXTRA_JS = r"""
  // ===== calculator: 入力スライダー＋数値欄 → 出力タイル（出力は前の出力も参照できる） =====
  function renderCalculator() {
    const env = {};
    for (const inp of SPEC.inputs) env[inp.key] = inp.default;
    const outs = SPEC.outputs.map((o) => {
      try { return { ...o, fn: compileExpr(o.expr), err: null }; }
      catch (err) { return { ...o, fn: null, err: String(err.message || err) }; }
    });
    let lastScope = { ...env };
    setStateProvider(() => {
      const out = {};
      for (const inp of SPEC.inputs) out[inp.label] = fmtNum(env[inp.key]) + (inp.unit ? ' ' + inp.unit : '');
      for (const o of outs) out[o.label] = (Number.isFinite(lastScope[o.key]) ? fmt(lastScope[o.key], o.digits) : '—') + (o.unit ? ' ' + o.unit : '');
      return out;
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
    const setters = [];
    headActions.appendChild(el('button', { className: 'btn', type: 'button', text: '初期値に戻す', onClick: () => setters.forEach((f) => f()) }));
    for (const inp of SPEC.inputs) {
      const num = el('input', { className: 'num-input', type: 'number', min: inp.min, max: inp.max, step: inp.step, value: inp.default,
        'aria-label': inp.label });
      const range = el('input', { type: 'range', min: inp.min, max: inp.max, step: inp.step, value: inp.default, 'aria-label': inp.label });
      // 空欄・数値以外は無視して直前の値に戻し、範囲外は min/max に収める（NaN や古い結果を正しい値として見せない）。
      const set = (raw) => {
        const parsed = typeof raw === 'number' ? raw : parseFloat(raw);
        if (!Number.isFinite(parsed)) { num.value = String(env[inp.key]); return; }
        const v = Math.min(Math.max(parsed, inp.min), inp.max);
        env[inp.key] = v; num.value = String(v); range.value = String(v); compute();
      };
      setters.push(() => set(inp.default));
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
        valueEls[o.key].textContent = o.err ? '式エラー' : Number.isFinite(v) ? fmt(v, o.digits) : '計算不可';
      }
      lastScope = scope;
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


  // ===== explainer: 番号付きセクション × カード（Intelligent UI の記事視覚化に倣う） =====
  function renderExplainer() {
    const picked = {};
    setStateProvider(() => ({ ...picked }));
    if (SPEC.kicker) {
      const head = document.querySelector('.head > div');
      if (head) head.prepend(el('p', { className: 'ex-kicker', text: SPEC.kicker }));
    }
    const fmtBar = (b, unit) => b.display || `${fmtNum(b.value)}${unit ? ' ' + unit : ''}`;
    const builders = {
      hero: (b) => el('div', { className: 'ex-block bare' }, [
        el('img', { className: 'ex-img', src: b.image, alt: b.alt || '' }),
        b.caption ? el('p', { className: 'ex-caption', text: b.caption }) : null,
      ]),
      image: (b) => builders.hero(b),
      text: (b) => el('p', { className: 'ex-block bare', text: b.text }),
      callout: (b) => el('div', { className: 'ex-block ex-callout', text: b.text }),
      stats: (b) => el('div', { className: 'ex-block' }, [el('div', { className: 'ex-stats' }, b.items.map((it) => el('div', {}, [
        el('div', { className: 'ex-stat-v', text: it.value }),
        it.label ? el('div', { className: 'ex-stat-l', text: it.label }) : null,
        it.note ? el('div', { className: 'ex-stat-n', text: it.note }) : null,
      ])))]),
      steps: (b) => {
        const row = el('div', { className: 'ex-steps' + (b.highlight ? ' hl' : '') });
        b.items.forEach((t, i) => {
          if (i > 0) row.appendChild(el('span', { className: 'ex-arrow', text: '→', 'aria-hidden': 'true' }));
          row.appendChild(el('span', { className: 'ex-chip', text: t }));
        });
        return el('div', { className: 'ex-block' }, [
          b.label ? el('div', { className: 'ex-steps-label', text: b.label }) : null, row,
          b.note ? el('p', { className: 'ex-caption', text: b.note }) : null,
        ]);
      },
      bars: (b) => {
        const max = Math.max(...b.items.map((x) => Math.abs(x.value)), 1e-9);
        return el('div', { className: 'ex-block' }, [
          b.title ? el('div', { className: 'ex-bar-title', text: b.title }) : null,
          (b.note || b.lowerIsBetter) ? el('div', { className: 'ex-bar-note', text: [b.lowerIsBetter ? '短いほど良い' : '', b.note].filter(Boolean).join(' · ') }) : null,
          ...b.items.map((x) => el('div', { className: 'ex-bar-row' + (x.highlight ? ' hl' : '') }, [
            el('div', { className: 'ex-bar-head' }, [el('span', { text: x.label }), el('span', { text: fmtBar(x, b.unit) })]),
            el('div', { className: 'ex-bar-track' }, [el('div', { className: 'ex-bar-fill', style: `width:${Math.max(2, (Math.abs(x.value) / max) * 100)}%` })]),
          ])),
        ]);
      },
      breakdown: (b) => {
        const bd = createBreakdownWidget(b);
        return el('div', { className: 'ex-block' }, [
          b.title ? el('div', { className: 'ex-bar-title', text: b.title }) : null,
          bd.node,
        ]);
      },
      cards: (b) => el('div', { className: 'ex-cards' + (b.items.length === 2 || b.items.length === 4 ? ' two' : '') }, b.items.map((c) => el('div', { className: 'ex-card' }, [
        c.image ? el('img', { src: c.image, alt: c.title }) : null,
        el('div', { className: 'ex-card-b' }, [
          el('p', { className: 'ex-card-t', text: c.title }),
          c.body ? el('p', { className: 'ex-card-d', text: c.body }) : null,
        ]),
      ]))),
      timeline: (b) => el('div', { className: 'ex-block' }, [el('ol', { className: 'ex-tl' }, b.items.map((t) => el('li', {}, [
        t.date ? el('div', { className: 'ex-tl-d', text: t.date }) : null,
        el('div', { className: 'ex-tl-t', text: t.title }),
        t.body ? el('div', { className: 'ex-tl-b', text: t.body }) : null,
      ])))]),
      choice: (b) => {
        const name = 'ch' + Math.random().toString(36).slice(2, 8);
        const value = el('div', { className: 'ex-choice-v' });
        const note = el('p', { className: 'ex-caption' });
        const fill = el('div', { className: 'ex-bar-fill', style: 'width:0%' });
        const track = el('div', { className: 'ex-bar-track' }, [fill]);
        const show = (o) => {
          value.textContent = o.value;
          note.textContent = o.note;
          note.hidden = !o.note;
          track.hidden = o.bar === null;
          if (o.bar !== null) { fill.style.width = `${o.bar}%`; fill.style.background = 'var(--accent)'; fill.style.opacity = '1'; }
        };
        const opts = el('div', { className: 'ex-choice-opts', role: 'radiogroup', 'aria-label': b.label || '選択' }, b.options.map((o, i) => {
          const input = el('input', { type: 'radio', name, value: String(i) });
          if (i === 0) input.checked = true;
          input.addEventListener('change', () => { show(o); picked[b.label || '選択'] = `${o.label}（${o.value}）`; });
          if (i === 0) picked[b.label || '選択'] = `${o.label}（${o.value}）`;
          return el('label', {}, [input, o.label]);
        }));
        show(b.options[0]);
        return el('div', { className: 'ex-block' }, [b.label ? el('div', { className: 'ex-bar-title', text: b.label }) : null, opts, value, track, note]);
      },
      sources: (b) => el('div', { className: 'ex-block bare' }, [
        el('div', { className: 'ex-steps-label', text: '出典' }),
        el('ol', { className: 'ex-src' }, b.items.map((x) => el('li', {}, [
          x.url ? el('a', { href: x.url, target: '_blank', rel: 'noopener noreferrer', text: x.label || x.url }) : x.label,
        ]))),
      ]),
    };
    SPEC.sections.forEach((sec, i) => {
      const box = el('section', { className: 'ex-section' }, [
        sec.heading ? el('h2', { className: 'ex-h' }, [el('span', { className: 'ex-num', text: String(i + 1).padStart(2, '0') + ' —' }), sec.heading]) : null,
        sec.lead ? el('p', { className: 'ex-lead', text: sec.lead }) : null,
        ...sec.blocks.map((b) => {
          const node = builders[b.kind](b);
          if (!b.basis) return node;
          // 根拠バッジはブロックの直前に小さく出す（カード一覧などのグリッドを崩さないため外側に置く）
          return el('div', { className: 'ex-basis-wrap' }, [el('span', { className: 'basis-badge ' + b.basis, text: BASIS[b.basis] }), node]);
        }),
      ]);
      app.appendChild(box);
    });
  }

  // ===== custom_html: 内側の iframe（別オリジン・CSP で外部通信なし）に自由 HTML を表示 =====
  function renderCustomHtml() {
    const frame = el('iframe', {
      className: 'custom-frame', sandbox: 'allow-scripts', referrerpolicy: 'no-referrer',
      title: SPEC.title, style: `height:${SPEC.height}px`,
    });
    frame.srcdoc = SPEC.srcdoc;
    // 内側の枠にも現在のテーマを伝える（チャットから届いた後に枠が読み込まれた場合のため）
    frame.addEventListener('load', () => {
      const theme = document.documentElement.getAttribute('data-theme');
      if (theme) frame.contentWindow.postMessage({ type: 'xangi.appearance', schemaVersion: 1, colorScheme: theme }, '*');
    });
    app.appendChild(frame);
    app.appendChild(el('p', { className: 'custom-note', text: '自由 HTML の図（テンプレート外）: ' + SPEC.whyCustom }));
  }

  const EXTRA_RENDERERS = {
    interactive_surface: renderInteractiveSurface,
    custom_html: renderCustomHtml,
    explainer: renderExplainer,
    calculator: renderCalculator,
    timeline: renderTimeline,
    step_explainer: renderStepExplainer,
    quiz: renderQuiz,
  };
""" + SURFACE_JS
