"""xangi-viz の宣言的 JSON DSL 検証と単一完結 HTML レンダリング。

LLM からは 100〜500 トークン程度の軽量 JSON 仕様だけを受け取り、
外部 CDN・外部通信に一切依存しない単一 HTML ファイルへ変換する。
Web Chat の `<iframe sandbox="allow-scripts allow-forms">` および
拡張の単独閲覧画面（/ui/v/<id>）の両方でそのまま動作する。

対応テンプレート（8 種）:
    1. function_slider   : 数式とスライダーでパラメータ変化をリアルタイム描画
    2. chart_interactive : 折れ線・棒・散布図（系列切替・正規化・ホバー詳細）
    3. flow_explorer     : ノード＆エッジの構造・状態遷移図（クリック詳細・ハイライト）
    4. comparison_matrix : 重み付けスライダー付き比較・トレードオフ可視化
    5〜8. calculator / timeline / step_explainer / quiz は templates_extra.py に分離している。
"""

from __future__ import annotations

import html
import json
from typing import Any

from spec_common import (  # 共有のエラー型・入力ヘルパー
    LowValueError,
    TemplateValidationError,
    _require_number,
    _require_str,
)
from templates_extra import (  # calculator / timeline / step_explainer / quiz / explainer
    BASIS_LABELS,
    EXTRA_CATALOG,
    EXTRA_CSS,
    EXTRA_JS,
    EXTRA_VALIDATORS,
    _validate_basis,
    assess_extra_value,
)


# オンデマンド取得用スキーマ定義。
# 毎ターンのシステムプロンプトへ全スキーマを載せるとトークンを浪費するため、
# API（GET /api/templates/:type/schema）で必要な種類だけ引けるように分離している。
TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "function_slider": {
        "type": "function_slider",
        "label": "数式・パラメータスライダー",
        "description": "数式とスライダーで、パラメータを変えたときの曲線変化をリアルタイム確認する。",
        "example": {
            "type": "function_slider",
            "title": "減衰振動とダンピング係数",
            "takeaway": "ζ を 1 に近づけると振動せず最速で収束する（臨界減衰）",
            "subtitle": "減衰比 ζ と角周波数 ω を動かして収束の違いを確認",
            "xLabel": "時間 t",
            "yLabel": "変位 y(t)",
            "xRange": [0, 10],
            "yRange": [-1.2, 1.2],
            "params": [
                {"key": "zeta", "label": "減衰比 ζ", "min": 0, "max": 2, "step": 0.05, "default": 0.2},
                {"key": "omega", "label": "角周波数 ω", "min": 1, "max": 10, "step": 0.5, "default": 4},
            ],
            "series": [
                {"label": "応答 y(t)", "expr": "exp(-zeta * omega * x) * cos(omega * x)"},
                {"label": "包絡線 +", "expr": "exp(-zeta * omega * x)", "dashed": True},
            ],
        },
        "allowedMathFunctions": [
            "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh",
            "exp", "log", "log10", "sqrt", "abs", "floor", "ceil", "round",
            "min", "max", "pow", "sigmoid", "clamp", "pi", "e",
        ],
    },
    "chart_interactive": {
        "type": "chart_interactive",
        "label": "インタラクティブチャート",
        "description": "折れ線・棒・散布図。系列の ON/OFF、正規化切替、ホバー詳細に対応。",
        "example": {
            "type": "chart_interactive",
            "chartKind": "line",
            "title": "学習エポックごとの精度推移",
            "takeaway": "検証精度は途中で頭打ちになり、以降は過学習の兆候が出る",
            "xLabel": "Epoch",
            "yLabel": "Score (%)",
            "labels": ["1", "2", "4", "8", "16"],
            "series": [
                {"name": "Train", "values": [58, 72, 84, 92, 96]},
                {"name": "Valid", "values": [56, 70, 81, 86, 84]},
            ],
        },
    },
    "flow_explorer": {
        "type": "flow_explorer",
        "label": "フロー・構成エクスプローラ",
        "description": "処理フローやシステム構成をノードクリックで詳細確認・前後ハイライトする。",
        "example": {
            "type": "flow_explorer",
            "title": "xangi-viz の処理フロー",
            "takeaway": "同じ JSON から Web Chat と Discord の両方へ出し分ける",
            "nodes": [
                {"id": "llm", "label": "LLM", "layer": 0, "summary": "軽量な宣言的 JSON を生成"},
                {"id": "api", "label": "xangi-viz API", "layer": 1, "summary": "JSON 検証と単一 HTML 描画"},
                {"id": "web", "label": "Web Chat", "layer": 2, "summary": "MEDIA: で iframe インライン表示"},
                {"id": "discord", "label": "Discord", "layer": 2, "summary": "ワンタップ閲覧 URL を表示"},
            ],
            "edges": [
                {"from": "llm", "to": "api", "label": "JSON DSL"},
                {"from": "api", "to": "web", "label": "MEDIA: html"},
                {"from": "api", "to": "discord", "label": "viewUrl"},
            ],
        },
    },
    "comparison_matrix": {
        "type": "comparison_matrix",
        "label": "重み付け比較マトリクス",
        "description": "評価軸ごとの重要度スライダーを動かし、複数案の総合スコアと順位を比較する。",
        "example": {
            "type": "comparison_matrix",
            "title": "可視化方式のトレードオフ比較",
            "takeaway": "コスト重視ならテンプレート方式、自由度重視ならフル生成が勝つ",
            "criteria": [
                {"key": "token", "label": "トークン効率", "weight": 5},
                {"key": "flex", "label": "表現の自由度", "weight": 3},
                {"key": "stable", "label": "描画の安定性", "weight": 4},
            ],
            "options": [
                {"name": "JSON + テンプレート", "scores": {"token": 95, "flex": 65, "stable": 95}, "note": "低コスト・崩れにくい"},
                {"name": "ハイブリッド", "scores": {"token": 80, "flex": 85, "stable": 85}, "note": "定番と即興を両立"},
                {"name": "毎回フル HTML 生成", "scores": {"token": 25, "flex": 95, "stable": 55}, "note": "高コストだが自由"},
            ],
        },
    },
}

TEMPLATE_CATALOG.update(EXTRA_CATALOG)


def list_template_summaries() -> list[dict[str, str]]:
    """トークン節約のため、テンプレートの型・ラベル・短い説明だけを返す。"""
    return [
        {
            "type": item["type"],
            "label": item["label"],
            "description": item["description"],
        }
        for item in TEMPLATE_CATALOG.values()
    ]


def get_template_schema(template_type: str) -> dict[str, Any] | None:
    """指定テンプレートの詳細例・スキーマを返す。未知の型は None。"""
    return TEMPLATE_CATALOG.get(template_type)


def validate_spec(raw_spec: Any) -> dict[str, Any]:
    """宣言的 JSON 仕様を検証し、正規化した dict を返す。

    Args:
        raw_spec: API に渡された JSON オブジェクト。

    Returns:
        正規化済み spec dict。

    Raises:
        TemplateValidationError: 必須項目不足や型不正がある場合。
    """
    if not isinstance(raw_spec, dict):
        raise TemplateValidationError("仕様は JSON オブジェクトで指定してください")

    widget_type = _require_str(raw_spec, "type", required=True)
    if widget_type not in TEMPLATE_CATALOG:
        allowed = ", ".join(TEMPLATE_CATALOG.keys())
        raise TemplateValidationError(f"未対応の type '{widget_type}' です。対応: {allowed}")

    title = _require_str(raw_spec, "title", default="インタラクティブ図")
    subtitle = _require_str(raw_spec, "subtitle", default="")
    summary = _require_str(raw_spec, "summary", default=subtitle or title)

    # takeaway: 「触ると何がわかるか」を 1 文で。図の冒頭に要点として出し、価値判定にも使う。
    takeaway = _require_str(raw_spec, "takeaway", default="")[:160]

    validators = {
        "function_slider": _validate_function_slider,
        "chart_interactive": _validate_chart_interactive,
        "flow_explorer": _validate_flow_explorer,
        "comparison_matrix": _validate_comparison_matrix,
        **EXTRA_VALIDATORS,
    }
    spec = validators[widget_type](raw_spec, title, subtitle, summary)
    spec["takeaway"] = takeaway
    spec["followups"] = _validate_followups(raw_spec.get("followups"))
    # 図全体の値の根拠（出典 / 計算 / 仮の値 / 入力値）。見出しにバッジで出す。
    spec["basis"] = _validate_basis(raw_spec.get("basis"), "basis")
    spec["basisNote"] = _require_str(raw_spec, "basisNote", default="")[:120]
    return spec


def _validate_followups(raw: Any) -> list[dict[str, str]]:
    """図の下に出す「この条件で質問する」ボタン（最大 4 個）を検証する。

    prompt 内の {key} は押した時点の図の値（スライダー・入力・選択）に、{state} は値の一覧に置き換わる。
    ボタンは押された時だけチャット入力欄へ文を入れ、自動送信はしない（xangi 本体側で送信はユーザーが行う）。
    """
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 4:
        raise TemplateValidationError("'followups' は 0〜4 個の配列で指定してください")
    result = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"followups[{index}] はオブジェクトで指定してください")
        label = _require_str(item, "label", required=True)[:40]
        prompt = _require_str(item, "prompt", required=True)
        if len(prompt) > 600:
            raise TemplateValidationError(f"followups[{index}].prompt が長すぎます（最大 600 文字）")
        result.append({"label": label, "prompt": prompt})
    return result


def assess_value(spec: dict[str, Any]) -> list[str]:
    """検証済み spec が「図にする価値が低い」理由を返す（空なら生成してよい）。

    閾値は「テキスト・箇条書き・Markdown 表で同じ理解が得られるか」を基準にしている。
    操作できる変数がない数式、数点しかないデータ、3 ノード以下の一本道フロー、
    選択肢や評価軸が少なすぎる比較は、図にしても読む手間が増えるだけなので弾く。
    """
    reasons: list[str] = []
    if not spec.get("takeaway"):
        reasons.append("takeaway（操作すると何がわかるか）が空")

    kind = spec["type"]
    if kind == "function_slider":
        if not spec["params"]:
            reasons.append("動かせるパラメータがない（静的な式は文章で足りる）")
    elif kind == "chart_interactive":
        if spec["chartKind"] == "scatter":
            points = sum(len(s["points"]) for s in spec["series"])
        else:
            points = sum(sum(1 for v in s["values"] if v is not None) for s in spec["series"])
        if points < 5:
            reasons.append(f"データ点が {points} 個しかない（表か文章で足りる）")
    elif kind == "flow_explorer":
        nodes, edges = spec["nodes"], spec["edges"]
        indegree: dict[str, int] = {}
        outdegree: dict[str, int] = {}
        for edge in edges:
            outdegree[edge["from"]] = outdegree.get(edge["from"], 0) + 1
            indegree[edge["to"]] = indegree.get(edge["to"], 0) + 1
        branching = any(v > 1 for v in indegree.values()) or any(v > 1 for v in outdegree.values())
        if len(nodes) < 4:
            reasons.append(f"ノードが {len(nodes)} 個しかない（箇条書きで足りる）")
        elif not branching and len(nodes) < 6:
            reasons.append("分岐・合流・ループのない短い一本道（番号付きリストで足りる）")
    elif kind == "comparison_matrix":
        if len(spec["options"]) < 2 or len(spec["criteria"]) < 3:
            reasons.append("選択肢 2 件以上かつ評価軸 3 つ以上でないと重み付けの意味が薄い（表で足りる）")
    else:
        reasons.extend(assess_extra_value(spec))
    return reasons


def _validate_function_slider(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    x_range_raw = raw.get("xRange", [0, 10])
    if not isinstance(x_range_raw, list) or len(x_range_raw) != 2:
        raise TemplateValidationError("'xRange' は [min, max] の配列で指定してください")
    x_min = _require_number(x_range_raw[0], "xRange[0]")
    x_max = _require_number(x_range_raw[1], "xRange[1]")
    if x_min >= x_max:
        raise TemplateValidationError("'xRange' は min < max にしてください")

    y_range = None
    if raw.get("yRange") is not None:
        y_raw = raw["yRange"]
        if not isinstance(y_raw, list) or len(y_raw) != 2:
            raise TemplateValidationError("'yRange' は [min, max] の配列で指定してください")
        y_min = _require_number(y_raw[0], "yRange[0]")
        y_max = _require_number(y_raw[1], "yRange[1]")
        if y_min >= y_max:
            raise TemplateValidationError("'yRange' は min < max にしてください")
        y_range = [y_min, y_max]

    params_raw = raw.get("params", [])
    if not isinstance(params_raw, list) or len(params_raw) > 12:
        raise TemplateValidationError("'params' は 0〜12 個の配列で指定してください")
    params: list[dict[str, Any]] = []
    for index, item in enumerate(params_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"params[{index}] はオブジェクトで指定してください")
        key = _require_str(item, "key", required=True)
        if not key.isidentifier() or key == "x":
            raise TemplateValidationError(f"params[{index}].key '{key}' は 'x' 以外の英数字識別子にしてください")
        p_min = _require_number(item.get("min", 0), f"params[{index}].min")
        p_max = _require_number(item.get("max", 10), f"params[{index}].max")
        if p_min >= p_max:
            raise TemplateValidationError(f"params[{index}] は min < max にしてください")
        p_default = _require_number(item.get("default", (p_min + p_max) / 2), f"params[{index}].default")
        p_step = _require_number(item.get("step", (p_max - p_min) / 100), f"params[{index}].step")
        if p_step <= 0:
            p_step = (p_max - p_min) / 100
        params.append(
            {
                "key": key,
                "label": _require_str(item, "label", default=key),
                "min": p_min,
                "max": p_max,
                "step": p_step,
                "default": min(max(p_default, p_min), p_max),
                "unit": _require_str(item, "unit", default=""),
            }
        )

    # 単一数式 expr の省略記法と、複数系列 series の両方を許可する（トークン節約のため）。
    series_raw = raw.get("series")
    if series_raw is None and isinstance(raw.get("expr"), str):
        series_raw = [{"label": _require_str(raw, "yLabel", default="y(x)"), "expr": raw["expr"]}]
    if not isinstance(series_raw, list) or not series_raw or len(series_raw) > 8:
        raise TemplateValidationError("'series'（または 'expr'）は 1〜8 系列で指定してください")
    series: list[dict[str, Any]] = []
    for index, item in enumerate(series_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"series[{index}] はオブジェクトで指定してください")
        expr = _require_str(item, "expr", required=True)
        if len(expr) > 300:
            raise TemplateValidationError(f"series[{index}].expr が長すぎます（最大 300 文字）")
        series.append(
            {
                "label": _require_str(item, "label", default=f"系列 {index + 1}"),
                "expr": expr,
                "dashed": bool(item.get("dashed", False)),
            }
        )

    return {
        "type": "function_slider",
        "title": title,
        "subtitle": subtitle,
        "summary": summary,
        "xLabel": _require_str(raw, "xLabel", default="x"),
        "yLabel": _require_str(raw, "yLabel", default="y"),
        "xRange": [x_min, x_max],
        "yRange": y_range,
        "params": params,
        "series": series,
    }


def _validate_chart_interactive(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    chart_kind = _require_str(raw, "chartKind", default="line")
    if chart_kind not in ("line", "bar", "scatter"):
        raise TemplateValidationError("'chartKind' は line / bar / scatter のいずれかです")

    labels_raw = raw.get("labels", [])
    if not isinstance(labels_raw, list):
        raise TemplateValidationError("'labels' は配列で指定してください")
    labels = [str(item) for item in labels_raw[:100]]

    series_raw = raw.get("series")
    if not isinstance(series_raw, list) or not series_raw or len(series_raw) > 10:
        raise TemplateValidationError("'series' は 1〜10 系列の配列で指定してください")

    series: list[dict[str, Any]] = []
    for index, item in enumerate(series_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"series[{index}] はオブジェクトで指定してください")
        name = _require_str(item, "name", default=f"系列 {index + 1}")
        if chart_kind == "scatter":
            points_raw = item.get("points")
            if not isinstance(points_raw, list) or not points_raw:
                raise TemplateValidationError(f"scatter の series[{index}].points は 1 点以上必要です")
            points = []
            for p_idx, point in enumerate(points_raw[:300]):
                if not isinstance(point, dict):
                    raise TemplateValidationError(f"series[{index}].points[{p_idx}] は {{x, y}} で指定してください")
                points.append(
                    {
                        "x": _require_number(point.get("x"), f"points[{p_idx}].x"),
                        "y": _require_number(point.get("y"), f"points[{p_idx}].y"),
                        "label": _require_str(point, "label", default=""),
                    }
                )
            series.append({"name": name, "points": points})
        else:
            values_raw = item.get("values")
            if not isinstance(values_raw, list) or not values_raw:
                raise TemplateValidationError(f"series[{index}].values は 1 個以上の数値配列が必要です")
            values = [
                None if v is None else _require_number(v, f"series[{index}].values[{v_idx}]")
                for v_idx, v in enumerate(values_raw[:100])
            ]
            series.append({"name": name, "values": values})

    if chart_kind != "scatter" and not labels:
        max_len = max(len(s["values"]) for s in series)
        labels = [str(i + 1) for i in range(max_len)]

    return {
        "type": "chart_interactive",
        "chartKind": chart_kind,
        "title": title,
        "subtitle": subtitle,
        "summary": summary,
        "xLabel": _require_str(raw, "xLabel", default=""),
        "yLabel": _require_str(raw, "yLabel", default=""),
        "labels": labels,
        "series": series,
    }


def _validate_flow_explorer(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    nodes_raw = raw.get("nodes")
    if not isinstance(nodes_raw, list) or not nodes_raw or len(nodes_raw) > 40:
        raise TemplateValidationError("'nodes' は 1〜40 個の配列で指定してください")
    nodes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(nodes_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"nodes[{index}] はオブジェクトで指定してください")
        node_id = _require_str(item, "id", required=True)
        if node_id in seen_ids:
            raise TemplateValidationError(f"ノード id '{node_id}' が重複しています")
        seen_ids.add(node_id)
        layer_raw = item.get("layer")
        layer = int(layer_raw) if isinstance(layer_raw, int) and not isinstance(layer_raw, bool) else None
        nodes.append(
            {
                "id": node_id,
                "label": _require_str(item, "label", default=node_id),
                "group": _require_str(item, "group", default=""),
                "layer": layer,
                "summary": _require_str(item, "summary", default=""),
                "detail": _require_str(item, "detail", default=""),
            }
        )

    edges_raw = raw.get("edges", [])
    if not isinstance(edges_raw, list) or len(edges_raw) > 100:
        raise TemplateValidationError("'edges' は 0〜100 本の配列で指定してください")
    edges: list[dict[str, Any]] = []
    for index, item in enumerate(edges_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"edges[{index}] はオブジェクトで指定してください")
        src = _require_str(item, "from", required=True)
        dst = _require_str(item, "to", required=True)
        if src not in seen_ids or dst not in seen_ids:
            raise TemplateValidationError(f"edges[{index}] が未定義ノード（{src} -> {dst}）を参照しています")
        edges.append(
            {
                "from": src,
                "to": dst,
                "label": _require_str(item, "label", default=""),
            }
        )

    return {
        "type": "flow_explorer",
        "title": title,
        "subtitle": subtitle,
        "summary": summary,
        "nodes": nodes,
        "edges": edges,
    }


def _validate_comparison_matrix(raw: dict[str, Any], title: str, subtitle: str, summary: str) -> dict[str, Any]:
    criteria_raw = raw.get("criteria")
    if not isinstance(criteria_raw, list) or not criteria_raw or len(criteria_raw) > 12:
        raise TemplateValidationError("'criteria' は 1〜12 項目の配列で指定してください")
    criteria: list[dict[str, Any]] = []
    criteria_keys: set[str] = set()
    for index, item in enumerate(criteria_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"criteria[{index}] はオブジェクトで指定してください")
        key = _require_str(item, "key", required=True)
        if key in criteria_keys:
            raise TemplateValidationError(f"criteria key '{key}' が重複しています")
        criteria_keys.add(key)
        weight = _require_number(item.get("weight", 5), f"criteria[{index}].weight")
        criteria.append(
            {
                "key": key,
                "label": _require_str(item, "label", default=key),
                "weight": min(max(weight, 0.0), 10.0),
            }
        )

    options_raw = raw.get("options")
    if not isinstance(options_raw, list) or not options_raw or len(options_raw) > 12:
        raise TemplateValidationError("'options' は 1〜12 件の配列で指定してください")
    options: list[dict[str, Any]] = []
    for index, item in enumerate(options_raw):
        if not isinstance(item, dict):
            raise TemplateValidationError(f"options[{index}] はオブジェクトで指定してください")
        name = _require_str(item, "name", required=True)
        scores_raw = item.get("scores", {})
        if not isinstance(scores_raw, dict):
            raise TemplateValidationError(f"options[{index}].scores はオブジェクトで指定してください")
        scores: dict[str, float] = {}
        for key in criteria_keys:
            raw_val = scores_raw.get(key, 0)
            scores[key] = _require_number(raw_val, f"options[{index}].scores.{key}")
        options.append(
            {
                "name": name,
                "note": _require_str(item, "note", default=""),
                "scores": scores,
            }
        )

    return {
        "type": "comparison_matrix",
        "title": title,
        "subtitle": subtitle,
        "summary": summary,
        "criteria": criteria,
        "options": options,
    }


def _safe_json_for_script(payload: Any) -> str:
    """HTML の <script> 内に安全に埋め込める JSON 文字列を返す（</script> 閉じタグ等をエスケープ）。"""
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def render_widget_html(spec: dict[str, Any]) -> str:
    """検証済みの spec から単一完結 HTML 文字列を生成する。

    生成 HTML は外部 CDN・親画面 DOM・localStorage に依存せず（テーマ参照のみ try/catch 付き）、
    `sandbox="allow-scripts allow-forms"` の iframe 内でそのまま動作する。
    """
    escaped_title = html.escape(spec.get("title", "xangi-viz"))
    escaped_subtitle = html.escape(spec.get("subtitle", ""))
    escaped_takeaway = html.escape(spec.get("takeaway", ""))
    spec_json = _safe_json_for_script(spec)

    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{escaped_title}</title>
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
  --grid: rgba(47, 46, 42, 0.10);
  --shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
  --c0: #155f9f;
  --c1: #d96b27;
  --c2: #2b8a5b;
  --c3: #8b46b8;
  --c4: #c73e5a;
  --c5: #17869a;
  --c6: #a87b16;
  --c7: #5d6d7e;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg: #1c1c1c;
    --surface: #242424;
    --surface-2: #2d2d2d;
    --text: #efefed;
    --muted: #a8a7a1;
    --border: #3f3f3c;
    --accent: #7ec0f5;
    --accent-soft: rgba(126, 192, 245, 0.16);
    --grid: rgba(239, 239, 237, 0.11);
    --shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
    --c0: #7ec0f5;
    --c1: #f4a261;
    --c2: #63c792;
    --c3: #c792ea;
    --c4: #f07187;
    --c5: #56c2d6;
    --c6: #e6c267;
    --c7: #9fb1c4;
  }}
}}
:root[data-theme="dark"] {{
  --bg: #1c1c1c;
  --surface: #242424;
  --surface-2: #2d2d2d;
  --text: #efefed;
  --muted: #a8a7a1;
  --border: #3f3f3c;
  --accent: #7ec0f5;
  --accent-soft: rgba(126, 192, 245, 0.16);
  --grid: rgba(239, 239, 237, 0.11);
  --shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
  --c0: #7ec0f5;
  --c1: #f4a261;
  --c2: #63c792;
  --c3: #c792ea;
  --c4: #f07187;
  --c5: #56c2d6;
  --c6: #e6c267;
  --c7: #9fb1c4;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  /* チャット本文に溶け込むよう、外枠の余白と背景色を持たない（ChatGPT のインライン表示に寄せる） */
  padding: 2px;
  /* 背景は不透明にする。Web Chat の枠は既定で白なので、透明だとダークテーマでも白く見える。
     --page-bg は xangi 本体から届くチャット画面の背景色、無ければテーマ既定の --bg。 */
  background: var(--page-bg, var(--bg));
  color: var(--text);
  font-family: Inter, system-ui, -apple-system, "Noto Sans JP", sans-serif;
  font-size: 15px;
  line-height: 1.55;
}}
.card {{
  max-width: 880px;
  margin: 0 auto;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 16px 18px;
}}
.head {{
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 8px;
}}
.title {{
  margin: 0;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.35;
}}
.subtitle {{
  margin: 2px 0 0;
  font-size: 13px;
  color: var(--muted);
}}
.takeaway {{
  margin: 0 0 12px;
  padding: 8px 12px;
  border-radius: 10px;
  background: var(--accent-soft);
  font-size: 14px;
}}
.head-actions {{
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}}
button.btn {{
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  border-radius: 7px;
  padding: 5px 10px;
  font-size: 12.5px;
  cursor: pointer;
  min-height: 30px;
}}
button.btn:hover {{
  border-color: var(--accent);
}}
button.btn.active {{
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}}
.viz-wrap {{
  position: relative;
  width: 100%;
  overflow-x: auto;
}}
svg.plot {{
  width: 100%;
  height: auto;
  display: block;
  user-select: none;
}}
.controls {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 10px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}}
.slider-row {{
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
}}
.slider-head {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
  margin-bottom: 4px;
}}
.slider-val {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-weight: 700;
  color: var(--accent);
}}
input[type="range"] {{
  width: 100%;
  accent-color: var(--accent);
  cursor: pointer;
}}
.legend {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 8px 0 10px;
}}
.legend-item {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12.5px;
  cursor: pointer;
  color: var(--text);
}}
.legend-item.off {{
  opacity: 0.42;
}}
.swatch {{
  width: 10px;
  height: 10px;
  border-radius: 50%;
  display: inline-block;
}}
.readout {{
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  font-size: 13px;
  color: var(--muted);
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}}
.readout strong {{
  color: var(--text);
}}
.detail-box {{
  margin-top: 12px;
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-2);
}}
.detail-box h3 {{
  margin: 0 0 4px;
  font-size: 15.5px;
}}
.detail-box p {{
  margin: 4px 0 0;
  font-size: 14px;
  color: var(--muted);
}}
.rank-list {{
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 10px;
}}
.rank-item {{
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  background: var(--surface-2);
}}
.rank-top {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 6px;
}}
.rank-bar-bg {{
  height: 10px;
  border-radius: 999px;
  background: var(--border);
  overflow: hidden;
}}
.rank-bar-fill {{
  height: 100%;
  border-radius: 999px;
  transition: width 120ms ease;
}}
.rank-note {{
  margin-top: 6px;
  font-size: 12.5px;
  color: var(--muted);
}}
.chips {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}}
.chip {{
  font-size: 12.5px;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--surface);
  border: 1px solid var(--border);
  color: var(--muted);
}}
.followups {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--border); }}
button.btn.followup {{ border-color: var(--accent); color: var(--accent); background: var(--accent-soft); font-weight: 600; }}
.followup-status {{ margin: 6px 0 0; font-size: 12.5px; color: var(--muted); }}
.followup-status:empty {{ display: none; }}
.basis-line {{ margin: -4px 0 12px; font-size: 12.5px; color: var(--muted); display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
.basis-badge {{ display: inline-block; font-size: 12px; font-weight: 600; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--border); color: var(--muted); }}
.basis-badge.sourced {{ border-color: var(--c2); color: var(--c2); }}
.basis-badge.calculated {{ border-color: var(--accent); color: var(--accent); }}
.basis-badge.illustrative {{ border-color: var(--c1); color: var(--c1); }}
{EXTRA_CSS}
@media (max-width: 560px) {{
  body {{ padding: 0; }}
  .card {{ padding: 12px; border-radius: 12px; }}
  .head {{ flex-direction: column; }}
}}
</style>
</head>
<body>
<div class="card">
  <div class="head">
    <div>
      <h1 class="title">{escaped_title}</h1>
      {f'<p class="subtitle">{escaped_subtitle}</p>' if escaped_subtitle else ''}
    </div>
    <div class="head-actions" id="head-actions"></div>
  </div>
  {f'<p class="takeaway">{escaped_takeaway}</p>' if escaped_takeaway else ''}
  {f'<p class="basis-line"><span class="basis-badge {spec["basis"]}">{BASIS_LABELS[spec["basis"]]}</span>{html.escape(spec.get("basisNote", ""))}</p>' if spec.get("basis") else ''}
  <div id="app"></div>
</div>
<script>
(() => {{
  const SPEC = {spec_json};
  const COLORS = [
    'var(--c0)', 'var(--c1)', 'var(--c2)', 'var(--c3)',
    'var(--c4)', 'var(--c5)', 'var(--c6)', 'var(--c7)'
  ];

  // 同一 origin の xangi テーマ設定があれば読み取る（sandbox で拒否されても無視する）。
  try {{
    const saved = window.localStorage && window.localStorage.getItem('xangi-theme');
    if (saved === 'light' || saved === 'dark') {{
      document.documentElement.setAttribute('data-theme', saved);
    }}
  }} catch (_err) {{}}

  // Web Chat の iframe（別オリジン）では上の localStorage が読めず、OS の配色しか分からない。
  // xangi 本体が送る xangi.appearance（テーマと背景色）に合わせ、チャット画面と同じ配色・背景にする。
  function applyAppearance(m) {{
    if (m.colorScheme === 'dark' || m.colorScheme === 'light') document.documentElement.setAttribute('data-theme', m.colorScheme);
    if (typeof m.background === 'string' && m.background.length < 64 && window.CSS && CSS.supports('color', m.background)) {{
      document.documentElement.style.setProperty('--page-bg', m.background);
    }}
    const inner = document.querySelector('iframe.custom-frame');
    if (inner && inner.contentWindow) inner.contentWindow.postMessage(m, '*');
  }}
  window.addEventListener('message', (ev) => {{
    const m = ev.data;
    if (ev.source === window.parent && m && m.type === 'xangi.appearance' && m.schemaVersion === 1) applyAppearance(m);
  }});
  if (window.parent && window.parent !== window) {{
    window.parent.postMessage({{ type: 'xangi.appearance.request', schemaVersion: 1 }}, '*');
  }}

  const app = document.getElementById('app');
  const headActions = document.getElementById('head-actions');

  function el(tag, attrs = {{}}, children = []) {{
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {{
      if (k === 'className') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
      else if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }}
    for (const child of children) {{
      if (typeof child === 'string') node.appendChild(document.createTextNode(child));
      else if (child) node.appendChild(child);
    }}
    return node;
  }}

  function svgEl(tag, attrs = {{}}, children = []) {{
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) {{
      if (k === 'text') node.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
      else if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }}
    for (const child of children) {{
      if (child) node.appendChild(child);
    }}
    return node;
  }}

  function fmtNum(n) {{
    if (!Number.isFinite(n)) return 'NaN';
    const abs = Math.abs(n);
    if (abs !== 0 && (abs >= 1e5 || abs < 1e-3)) return n.toExponential(2);
    return Number(n.toFixed(3)).toString();
  }}

  // 図中文字の最小サイズ（画面に実際に出る px）。SVG は viewBox ごと縮小されるため、
  // 指定 px のままでは小さく潰れる。グラフは描画幅を枠の実幅に合わせて縮小率 1 を保ち、
  // 横長のフロー図は縮小率の下限を設けて、足りない分は横スクロールに逃がす。
  const MIN_FONT_PX = 12;
  function plotWidth() {{
    return Math.round(Math.min(960, Math.max(360, app.clientWidth || 720)));
  }}
  function plotHeight(W) {{
    return Math.round(Math.min(360, Math.max(260, W * 0.45)));
  }}
  // smallestFont（viewBox 座標での最小文字サイズ）が実表示で MIN_FONT_PX を下回らない最小幅を指定する。
  function lockMinScale(svg, W, smallestFont) {{
    svg.style.minWidth = Math.ceil((W * MIN_FONT_PX) / smallestFont) + 'px';
  }}
  // 枠の幅が変わった時だけ描き直す（グラフの描画幅を実幅へ追従させるため）。
  function redrawOnResize(draw) {{
    let lastW = app.clientWidth;
    let timer = 0;
    window.addEventListener('resize', () => {{
      clearTimeout(timer);
      timer = setTimeout(() => {{
        if (Math.abs(app.clientWidth - lastW) < 8) return;
        lastW = app.clientWidth;
        draw();
      }}, 120);
    }});
  }}

  // =========================================================================
  // 安全な数式パーサ（eval / new Function 不使用）
  // 対応: + - * / ^ % ( ) 関数呼び出し, 定数 pi/e, 変数 x とパラメータ
  // =========================================================================
  const MATH_FUNCS = {{
    sin: Math.sin, cos: Math.cos, tan: Math.tan,
    asin: Math.asin, acos: Math.acos, atan: Math.atan,
    sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh,
    exp: Math.exp, log: Math.log, log10: Math.log10,
    sqrt: Math.sqrt, abs: Math.abs, floor: Math.floor,
    ceil: Math.ceil, round: Math.round, min: Math.min,
    max: Math.max, pow: Math.pow,
    sigmoid: (v) => 1 / (1 + Math.exp(-v)),
    clamp: (v, lo, hi) => Math.min(Math.max(v, lo), hi),
    if: (c, a, b) => (c ? a : b),
    gt: (a, b) => (a > b ? 1 : 0),
    lt: (a, b) => (a < b ? 1 : 0),
    ge: (a, b) => (a >= b ? 1 : 0),
    le: (a, b) => (a <= b ? 1 : 0),
    eq: (a, b) => (a === b ? 1 : 0),
    ne: (a, b) => (a !== b ? 1 : 0),
  }};

  function tokenizeExpr(src) {{
    const tokens = [];
    let i = 0;
    while (i < src.length) {{
      const ch = src[i];
      if (/\\s/.test(ch)) {{ i++; continue; }}
      if (/[0-9.]/.test(ch)) {{
        let start = i;
        while (i < src.length && /[0-9.eE+-]/.test(src[i])) {{
          if ((src[i] === '+' || src[i] === '-') && src[i - 1] !== 'e' && src[i - 1] !== 'E') break;
          i++;
        }}
        tokens.push({{ t: 'num', v: parseFloat(src.slice(start, i)) }});
        continue;
      }}
      if (/[A-Za-z_]/.test(ch)) {{
        let start = i;
        while (i < src.length && /[A-Za-z0-9_.]/.test(src[i])) i++;
        const raw = src.slice(start, i);
        // Math.sin のような記述も自動で sin として受け入れる。
        const name = raw.startsWith('Math.') ? raw.slice(5) : raw;
        tokens.push({{ t: 'id', v: name }});
        continue;
      }}
      if (ch === '*' && src[i + 1] === '*') {{
        tokens.push({{ t: 'op', v: '^' }});
        i += 2;
        continue;
      }}
      if ('+-*/^%(),'.includes(ch)) {{
        tokens.push({{ t: ch === '(' || ch === ')' || ch === ',' ? ch : 'op', v: ch }});
        i++;
        continue;
      }}
      throw new Error('Unsupported token: ' + ch);
    }}
    return tokens;
  }}

  function compileExpr(src) {{
    const tokens = tokenizeExpr(src);
    let pos = 0;
    const peek = () => tokens[pos];
    const consume = () => tokens[pos++];

    function parseAdd() {{
      let left = parseMul();
      while (peek() && peek().t === 'op' && (peek().v === '+' || peek().v === '-')) {{
        const op = consume().v;
        const right = parseMul();
        const l = left, r = right;
        left = op === '+' ? (env) => l(env) + r(env) : (env) => l(env) - r(env);
      }}
      return left;
    }}
    function parseMul() {{
      let left = parsePow();
      while (peek() && peek().t === 'op' && (peek().v === '*' || peek().v === '/' || peek().v === '%')) {{
        const op = consume().v;
        const right = parsePow();
        const l = left, r = right;
        if (op === '*') left = (env) => l(env) * r(env);
        else if (op === '/') left = (env) => l(env) / r(env);
        else left = (env) => l(env) % r(env);
      }}
      return left;
    }}
    function parsePow() {{
      const base = parseUnary();
      if (peek() && peek().t === 'op' && peek().v === '^') {{
        consume();
        const expFn = parsePow();
        return (env) => Math.pow(base(env), expFn(env));
      }}
      return base;
    }}
    function parseUnary() {{
      if (peek() && peek().t === 'op' && (peek().v === '+' || peek().v === '-')) {{
        const op = consume().v;
        const inner = parseUnary();
        return op === '-' ? (env) => -inner(env) : inner;
      }}
      return parsePrimary();
    }}
    function parsePrimary() {{
      const tok = peek();
      if (!tok) throw new Error('Unexpected end of expression');
      if (tok.t === 'num') {{ consume(); return () => tok.v; }}
      if (tok.t === '(') {{
        consume();
        const inner = parseAdd();
        if (!peek() || peek().t !== ')') throw new Error('Missing )');
        consume();
        return inner;
      }}
      if (tok.t === 'id') {{
        consume();
        const name = tok.v;
        if (peek() && peek().t === '(') {{
          consume();
          const args = [];
          if (peek() && peek().t !== ')') {{
            args.push(parseAdd());
            while (peek() && peek().t === ',') {{
              consume();
              args.push(parseAdd());
            }}
          }}
          if (!peek() || peek().t !== ')') throw new Error('Missing )');
          consume();
          const fn = MATH_FUNCS[name.toLowerCase()] || MATH_FUNCS[name];
          if (!fn) throw new Error('Unknown function: ' + name);
          return (env) => fn(...args.map((a) => a(env)));
        }}
        if (name === 'pi' || name === 'PI') return () => Math.PI;
        if (name === 'e' || name === 'E') return () => Math.E;
        return (env) => (name in env ? env[name] : NaN);
      }}
      throw new Error('Unexpected token: ' + tok.v);
    }}

    const fn = parseAdd();
    if (pos < tokens.length) throw new Error('Trailing token: ' + tokens[pos].v);
    return fn;
  }}

  // =========================================================================
  // 1. function_slider
  // =========================================================================
  function renderFunctionSlider() {{
    const state = {{}};
    for (const p of SPEC.params) state[p.key] = p.default;
    setStateProvider(() => Object.fromEntries(SPEC.params.map((p) => [p.label || p.key, fmtNum(state[p.key]) + (p.unit ? ' ' + p.unit : '')])));
    const hidden = new Set();
    let hoverX = null;

    const compiled = SPEC.series.map((s) => {{
      try {{ return {{ ...s, fn: compileExpr(s.expr), err: null }}; }}
      catch (err) {{ return {{ ...s, fn: () => NaN, err: String(err) }}; }}
    }});

    const legend = el('div', {{ className: 'legend' }});
    const plotWrap = el('div', {{ className: 'viz-wrap' }});
    const readout = el('div', {{ className: 'readout' }});
    const controls = el('div', {{ className: 'controls' }});

    const resetBtn = el('button', {{
      className: 'btn',
      type: 'button',
      text: '初期値に戻す',
      onClick: () => {{
        for (const p of SPEC.params) {{
          state[p.key] = p.default;
          const inp = controls.querySelector(`[data-key="${{p.key}}"]`);
          const valEl = controls.querySelector(`[data-val="${{p.key}}"]`);
          if (inp) inp.value = String(p.default);
          if (valEl) valEl.textContent = fmtNum(p.default) + (p.unit ? ' ' + p.unit : '');
        }}
        draw();
      }},
    }});
    if (SPEC.params.length > 0) headActions.appendChild(resetBtn);

    compiled.forEach((s, idx) => {{
      const item = el('button', {{
        type: 'button',
        className: 'legend-item',
        onClick: () => {{
          if (hidden.has(idx)) hidden.delete(idx); else hidden.add(idx);
          item.classList.toggle('off', hidden.has(idx));
          draw();
        }},
      }}, [
        el('span', {{ className: 'swatch', style: `background:${{COLORS[idx % COLORS.length]}}` }}),
        el('span', {{ text: s.label }}),
      ]);
      legend.appendChild(item);
    }});

    for (const p of SPEC.params) {{
      const valSpan = el('span', {{
        className: 'slider-val',
        'data-val': p.key,
        text: fmtNum(state[p.key]) + (p.unit ? ' ' + p.unit : ''),
      }});
      const slider = el('input', {{
        type: 'range',
        min: p.min,
        max: p.max,
        step: p.step,
        value: state[p.key],
        'data-key': p.key,
        onInput: (ev) => {{
          state[p.key] = parseFloat(ev.target.value);
          valSpan.textContent = fmtNum(state[p.key]) + (p.unit ? ' ' + p.unit : '');
          draw();
        }},
      }});
      controls.appendChild(el('div', {{ className: 'slider-row' }}, [
        el('div', {{ className: 'slider-head' }}, [el('span', {{ text: p.label }}), valSpan]),
        slider,
      ]));
    }}

    app.append(legend, plotWrap, readout);
    if (SPEC.params.length > 0) app.appendChild(controls);

    function draw() {{
      const W = plotWidth(), H = plotHeight(W);
      const pad = {{ l: 56, r: 20, t: 18, b: 40 }};
      const pw = W - pad.l - pad.r;
      const ph = H - pad.t - pad.b;
      const [xMin, xMax] = SPEC.xRange;
      const samples = 240;

      const evaluated = compiled.map((s, idx) => {{
        if (hidden.has(idx)) return [];
        const pts = [];
        for (let i = 0; i <= samples; i++) {{
          const x = xMin + (xMax - xMin) * (i / samples);
          const y = s.fn({{ ...state, x }});
          pts.push({{ x, y }});
        }}
        return pts;
      }});

      let yMin, yMax;
      if (SPEC.yRange) {{
        [yMin, yMax] = SPEC.yRange;
      }} else {{
        yMin = Infinity; yMax = -Infinity;
        for (const pts of evaluated) {{
          for (const pt of pts) {{
            if (Number.isFinite(pt.y)) {{
              if (pt.y < yMin) yMin = pt.y;
              if (pt.y > yMax) yMax = pt.y;
            }}
          }}
        }}
        if (!Number.isFinite(yMin) || !Number.isFinite(yMax)) {{ yMin = -1; yMax = 1; }}
        if (Math.abs(yMax - yMin) < 1e-6) {{ yMin -= 1; yMax += 1; }}
        const margin = (yMax - yMin) * 0.1;
        yMin -= margin; yMax += margin;
      }}

      const sx = (x) => pad.l + ((x - xMin) / (xMax - xMin)) * pw;
      const sy = (y) => pad.t + ph - ((y - yMin) / (yMax - yMin)) * ph;

      const svg = svgEl('svg', {{ class: 'plot', viewBox: `0 0 ${{W}} ${{H}}` }});

      // グリッドと目盛り
      for (let i = 0; i <= 5; i++) {{
        const gy = pad.t + (ph * i) / 5;
        const yVal = yMax - ((yMax - yMin) * i) / 5;
        svg.appendChild(svgEl('line', {{ x1: pad.l, y1: gy, x2: W - pad.r, y2: gy, stroke: 'var(--grid)' }}));
        svg.appendChild(svgEl('text', {{
          x: pad.l - 8, y: gy + 4, 'text-anchor': 'end', fill: 'var(--muted)', 'font-size': 12, text: fmtNum(yVal),
        }}));
      }}
      for (let i = 0; i <= 5; i++) {{
        const gx = pad.l + (pw * i) / 5;
        const xVal = xMin + ((xMax - xMin) * i) / 5;
        svg.appendChild(svgEl('line', {{ x1: gx, y1: pad.t, x2: gx, y2: H - pad.b, stroke: 'var(--grid)' }}));
        svg.appendChild(svgEl('text', {{
          x: gx, y: H - pad.b + 16, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 12, text: fmtNum(xVal),
        }}));
      }}

      // 原点軸（範囲内なら強調）
      if (yMin < 0 && yMax > 0) {{
        svg.appendChild(svgEl('line', {{ x1: pad.l, y1: sy(0), x2: W - pad.r, y2: sy(0), stroke: 'var(--border)', 'stroke-width': 1.5 }}));
      }}
      if (xMin < 0 && xMax > 0) {{
        svg.appendChild(svgEl('line', {{ x1: sx(0), y1: pad.t, x2: sx(0), y2: H - pad.b, stroke: 'var(--border)', 'stroke-width': 1.5 }}));
      }}

      // 軸ラベル
      svg.appendChild(svgEl('text', {{
        x: pad.l + pw / 2, y: H - 6, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 13, text: SPEC.xLabel,
      }}));
      svg.appendChild(svgEl('text', {{
        x: 14, y: pad.t + ph / 2, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 13,
        transform: `rotate(-90 14 ${{pad.t + ph / 2}})`, text: SPEC.yLabel,
      }}));

      // 曲線描画
      evaluated.forEach((pts, idx) => {{
        if (!pts.length) return;
        let d = '';
        let penDown = false;
        for (const pt of pts) {{
          if (!Number.isFinite(pt.y) || pt.y < yMin - (yMax - yMin) * 4 || pt.y > yMax + (yMax - yMin) * 4) {{
            penDown = false;
            continue;
          }}
          const px = sx(pt.x).toFixed(2);
          const py = Math.min(Math.max(sy(pt.y), pad.t - 40), H - pad.b + 40).toFixed(2);
          d += (penDown ? ' L ' : ' M ') + px + ' ' + py;
          penDown = true;
        }}
        if (d) {{
          svg.appendChild(svgEl('path', {{
            d,
            fill: 'none',
            stroke: COLORS[idx % COLORS.length],
            'stroke-width': 2.4,
            'stroke-dasharray': compiled[idx].dashed ? '6 4' : undefined,
          }}));
        }}
      }});

      // ホバー線と読み取り値
      const inspectX = hoverX !== null ? hoverX : (xMin + xMax) / 2;
      const hx = sx(inspectX);
      svg.appendChild(svgEl('line', {{
        x1: hx, y1: pad.t, x2: hx, y2: H - pad.b,
        stroke: 'var(--accent)', 'stroke-dasharray': '3 3', opacity: hoverX !== null ? 0.85 : 0.3,
      }}));

      readout.innerHTML = '';
      readout.appendChild(el('span', {{}}, [el('strong', {{ text: `${{SPEC.xLabel}} = ${{fmtNum(inspectX)}}` }})]));
      compiled.forEach((s, idx) => {{
        if (hidden.has(idx)) return;
        const yv = s.fn({{ ...state, x: inspectX }});
        if (Number.isFinite(yv) && yv >= yMin && yv <= yMax) {{
          svg.appendChild(svgEl('circle', {{
            cx: hx, cy: sy(yv), r: 4, fill: COLORS[idx % COLORS.length], stroke: 'var(--surface)', 'stroke-width': 1.5,
          }}));
        }}
        readout.appendChild(el('span', {{}}, [
          el('span', {{ className: 'swatch', style: `background:${{COLORS[idx % COLORS.length]}};margin-right:4px;` }}),
          `${{s.label}}: `,
          el('strong', {{ text: fmtNum(yv) }}),
        ]));
      }});

      // ポインタ操作用オーバーレイ
      const overlay = svgEl('rect', {{
        x: pad.l, y: pad.t, width: pw, height: ph, fill: 'transparent', style: 'cursor:crosshair',
      }});
      const onPointer = (ev) => {{
        const rect = svg.getBoundingClientRect();
        const rx = ((ev.clientX - rect.left) / rect.width) * W;
        const clamped = Math.min(Math.max(rx, pad.l), W - pad.r);
        hoverX = xMin + ((clamped - pad.l) / pw) * (xMax - xMin);
        draw();
      }};
      overlay.addEventListener('pointermove', onPointer);
      overlay.addEventListener('pointerdown', onPointer);
      overlay.addEventListener('pointerleave', () => {{ hoverX = null; draw(); }});
      svg.appendChild(overlay);

      plotWrap.innerHTML = '';
      plotWrap.appendChild(svg);
    }}

    draw();
    redrawOnResize(draw);
  }}

  // =========================================================================
  // 2. chart_interactive
  // =========================================================================
  function renderChartInteractive() {{
    const hidden = new Set();
    let normalized = false;
    let activeIdx = null;

    const legend = el('div', {{ className: 'legend' }});
    const plotWrap = el('div', {{ className: 'viz-wrap' }});
    const readout = el('div', {{ className: 'readout' }});

    if (SPEC.chartKind !== 'scatter') {{
      const normBtn = el('button', {{
        className: 'btn',
        type: 'button',
        text: '正規化 (0-100%)',
        onClick: () => {{
          normalized = !normalized;
          normBtn.classList.toggle('active', normalized);
          draw();
        }},
      }});
      headActions.appendChild(normBtn);
    }}

    SPEC.series.forEach((s, idx) => {{
      const item = el('button', {{
        type: 'button',
        className: 'legend-item',
        onClick: () => {{
          if (hidden.has(idx)) hidden.delete(idx); else hidden.add(idx);
          item.classList.toggle('off', hidden.has(idx));
          draw();
        }},
      }}, [
        el('span', {{ className: 'swatch', style: `background:${{COLORS[idx % COLORS.length]}}` }}),
        el('span', {{ text: s.name }}),
      ]);
      legend.appendChild(item);
    }});

    app.append(legend, plotWrap, readout);

    function draw() {{
      const W = plotWidth(), H = plotHeight(W);
      const pad = {{ l: 56, r: 20, t: 18, b: 46 }};
      const pw = W - pad.l - pad.r;
      const ph = H - pad.t - pad.b;
      const svg = svgEl('svg', {{ class: 'plot', viewBox: `0 0 ${{W}} ${{H}}` }});

      if (SPEC.chartKind === 'scatter') {{
        const allPts = [];
        SPEC.series.forEach((s, idx) => {{
          if (hidden.has(idx)) return;
          s.points.forEach((p) => allPts.push({{ ...p, sIdx: idx, sName: s.name }}));
        }});
        let xMin = Infinity, xMax = -Infinity, yMin = Infinity, yMax = -Infinity;
        for (const p of allPts) {{
          if (p.x < xMin) xMin = p.x; if (p.x > xMax) xMax = p.x;
          if (p.y < yMin) yMin = p.y; if (p.y > yMax) yMax = p.y;
        }}
        if (!Number.isFinite(xMin)) {{ xMin = 0; xMax = 1; yMin = 0; yMax = 1; }}
        const xPad = (xMax - xMin || 1) * 0.1;
        const yPad = (yMax - yMin || 1) * 0.1;
        xMin -= xPad; xMax += xPad; yMin -= yPad; yMax += yPad;
        const sx = (x) => pad.l + ((x - xMin) / (xMax - xMin)) * pw;
        const sy = (y) => pad.t + ph - ((y - yMin) / (yMax - yMin)) * ph;

        for (let i = 0; i <= 4; i++) {{
          const gy = pad.t + (ph * i) / 4;
          svg.appendChild(svgEl('line', {{ x1: pad.l, y1: gy, x2: W - pad.r, y2: gy, stroke: 'var(--grid)' }}));
          svg.appendChild(svgEl('text', {{ x: pad.l - 8, y: gy + 4, 'text-anchor': 'end', fill: 'var(--muted)', 'font-size': 12, text: fmtNum(yMax - ((yMax - yMin) * i) / 4) }}));
          const gx = pad.l + (pw * i) / 4;
          svg.appendChild(svgEl('line', {{ x1: gx, y1: pad.t, x2: gx, y2: H - pad.b, stroke: 'var(--grid)' }}));
          svg.appendChild(svgEl('text', {{ x: gx, y: H - pad.b + 16, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 12, text: fmtNum(xMin + ((xMax - xMin) * i) / 4) }}));
        }}

        allPts.forEach((p, idx) => {{
          const c = svgEl('circle', {{
            cx: sx(p.x), cy: sy(p.y), r: activeIdx === idx ? 7 : 5,
            fill: COLORS[p.sIdx % COLORS.length], opacity: 0.88, style: 'cursor:pointer',
            onPointerenter: () => {{ activeIdx = idx; draw(); }},
            onClick: () => {{ activeIdx = idx; draw(); }},
          }});
          svg.appendChild(c);
        }});

        readout.innerHTML = '';
        if (activeIdx !== null && allPts[activeIdx]) {{
          const p = allPts[activeIdx];
          readout.appendChild(el('span', {{ text: `${{p.sName}}${{p.label ? ' / ' + p.label : ''}}: ` }}));
          readout.appendChild(el('strong', {{ text: `(${{fmtNum(p.x)}}, ${{fmtNum(p.y)}})` }}));
        }} else {{
          readout.textContent = '点にホバーまたはタップすると座標を表示します。';
        }}
        plotWrap.innerHTML = '';
        plotWrap.appendChild(svg);
        return;
      }}

      // line / bar 共通計算
      const labels = SPEC.labels;
      const count = labels.length;
      const visibleSeries = SPEC.series
        .map((s, idx) => ({{ ...s, idx }}))
        .filter((s) => !hidden.has(s.idx))
        .map((s) => {{
          if (!normalized) return {{ ...s, plotValues: s.values }};
          const nums = s.values.filter((v) => v !== null);
          const lo = Math.min(...nums);
          const hi = Math.max(...nums);
          const span = hi - lo || 1;
          return {{ ...s, plotValues: s.values.map((v) => (v === null ? null : ((v - lo) / span) * 100)) }};
        }});

      let yMin = Infinity, yMax = -Infinity;
      for (const s of visibleSeries) {{
        for (const v of s.plotValues) {{
          if (v !== null) {{
            if (v < yMin) yMin = v;
            if (v > yMax) yMax = v;
          }}
        }}
      }}
      if (!Number.isFinite(yMin)) {{ yMin = 0; yMax = 100; }}
      if (SPEC.chartKind === 'bar') yMin = Math.min(0, yMin);
      if (Math.abs(yMax - yMin) < 1e-6) {{ yMin -= 1; yMax += 1; }}
      const yPad = (yMax - yMin) * 0.1;
      yMax += yPad;
      if (SPEC.chartKind !== 'bar' || yMin < 0) yMin -= yPad;

      const sy = (v) => pad.t + ph - ((v - yMin) / (yMax - yMin)) * ph;

      for (let i = 0; i <= 4; i++) {{
        const gy = pad.t + (ph * i) / 4;
        const val = yMax - ((yMax - yMin) * i) / 4;
        svg.appendChild(svgEl('line', {{ x1: pad.l, y1: gy, x2: W - pad.r, y2: gy, stroke: 'var(--grid)' }}));
        svg.appendChild(svgEl('text', {{
          x: pad.l - 8, y: gy + 4, 'text-anchor': 'end', fill: 'var(--muted)', 'font-size': 13,
          text: normalized ? `${{Math.round(val)}}%` : fmtNum(val),
        }}));
      }}

      const slotW = pw / Math.max(count, 1);
      const labelStep = Math.max(1, Math.ceil(count / 10));
      labels.forEach((lbl, i) => {{
        const cx = SPEC.chartKind === 'bar'
          ? pad.l + slotW * i + slotW / 2
          : pad.l + (count > 1 ? (pw * i) / (count - 1) : pw / 2);
        if (i % labelStep === 0 || i === count - 1) {{
          svg.appendChild(svgEl('text', {{
            x: cx, y: H - pad.b + 16, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 13,
            text: lbl.length > 10 ? lbl.slice(0, 9) + '…' : lbl,
          }}));
        }}
      }});

      if (SPEC.chartKind === 'bar') {{
        const groupPad = Math.min(10, slotW * 0.18);
        const barW = Math.max(4, (slotW - groupPad * 2) / Math.max(visibleSeries.length, 1));
        const baseY = sy(0);
        visibleSeries.forEach((s, sPos) => {{
          s.plotValues.forEach((v, i) => {{
            if (v === null) return;
            const x = pad.l + slotW * i + groupPad + barW * sPos;
            const y = sy(v);
            const h = Math.max(1, Math.abs(baseY - y));
            svg.appendChild(svgEl('rect', {{
              x, y: Math.min(y, baseY), width: Math.max(2, barW - 2), height: h, rx: 3,
              fill: COLORS[s.idx % COLORS.length], opacity: activeIdx === i ? 1 : 0.82,
              style: 'cursor:pointer',
              onPointerenter: () => {{ activeIdx = i; draw(); }},
              onClick: () => {{ activeIdx = i; draw(); }},
            }}));
          }});
        }});
      }} else {{
        visibleSeries.forEach((s) => {{
          let d = '';
          let pen = false;
          s.plotValues.forEach((v, i) => {{
            if (v === null) {{ pen = false; return; }}
            const x = pad.l + (count > 1 ? (pw * i) / (count - 1) : pw / 2);
            const y = sy(v);
            d += (pen ? ' L ' : ' M ') + x.toFixed(2) + ' ' + y.toFixed(2);
            pen = true;
          }});
          if (d) {{
            svg.appendChild(svgEl('path', {{
              d, fill: 'none', stroke: COLORS[s.idx % COLORS.length], 'stroke-width': 2.5,
            }}));
          }}
          s.plotValues.forEach((v, i) => {{
            if (v === null) return;
            const x = pad.l + (count > 1 ? (pw * i) / (count - 1) : pw / 2);
            const y = sy(v);
            svg.appendChild(svgEl('circle', {{
              cx: x, cy: y, r: activeIdx === i ? 5.5 : 3.5,
              fill: COLORS[s.idx % COLORS.length], stroke: 'var(--surface)', 'stroke-width': 1.5,
              style: 'cursor:pointer',
              onPointerenter: () => {{ activeIdx = i; draw(); }},
              onClick: () => {{ activeIdx = i; draw(); }},
            }}));
          }});
        }});
      }}

      readout.innerHTML = '';
      const targetIdx = activeIdx !== null ? activeIdx : count - 1;
      readout.appendChild(el('strong', {{ text: labels[targetIdx] || '' }}));
      visibleSeries.forEach((s) => {{
        const rawV = s.values[targetIdx];
        readout.appendChild(el('span', {{}}, [
          el('span', {{ className: 'swatch', style: `background:${{COLORS[s.idx % COLORS.length]}};margin-right:4px;` }}),
          `${{s.name}}: `,
          el('strong', {{ text: rawV === null || rawV === undefined ? '—' : fmtNum(rawV) }}),
        ]));
      }});

      plotWrap.innerHTML = '';
      plotWrap.appendChild(svg);
    }}

    draw();
    redrawOnResize(draw);
  }}

  // =========================================================================
  // 3. flow_explorer
  // =========================================================================
  function renderFlowExplorer() {{
    const nodes = SPEC.nodes;
    const edges = SPEC.edges;
    let selectedId = nodes[0] ? nodes[0].id : null;

    // layer 未指定ノードは入力エッジから深さを自動推定する。
    const indeg = new Map(nodes.map((n) => [n.id, 0]));
    const outMap = new Map(nodes.map((n) => [n.id, []]));
    for (const e of edges) {{
      indeg.set(e.to, (indeg.get(e.to) || 0) + 1);
      outMap.get(e.from).push(e.to);
    }}
    const autoLayer = new Map();
    const queue = nodes.filter((n) => (indeg.get(n.id) || 0) === 0).map((n) => n.id);
    for (const id of queue) autoLayer.set(id, 0);
    let head = 0;
    while (head < queue.length && head < 500) {{
      const cur = queue[head++];
      const curL = autoLayer.get(cur) || 0;
      for (const nxt of outMap.get(cur) || []) {{
        if (!autoLayer.has(nxt) || autoLayer.get(nxt) < curL + 1) {{
          autoLayer.set(nxt, Math.min(curL + 1, 12));
          queue.push(nxt);
        }}
      }}
    }}

    const layers = new Map();
    for (const n of nodes) {{
      const l = typeof n.layer === 'number' ? n.layer : (autoLayer.get(n.id) ?? 0);
      if (!layers.has(l)) layers.set(l, []);
      layers.get(l).push(n);
    }}
    const sortedLayerKeys = [...layers.keys()].sort((a, b) => a - b);

    const prevBtn = el('button', {{
      className: 'btn', type: 'button', text: '← 前へ',
      onClick: () => {{
        const idx = nodes.findIndex((n) => n.id === selectedId);
        selectedId = nodes[(idx - 1 + nodes.length) % nodes.length].id;
        draw();
      }},
    }});
    const nextBtn = el('button', {{
      className: 'btn', type: 'button', text: '次へ →',
      onClick: () => {{
        const idx = nodes.findIndex((n) => n.id === selectedId);
        selectedId = nodes[(idx + 1) % nodes.length].id;
        draw();
      }},
    }});
    headActions.append(prevBtn, nextBtn);

    const plotWrap = el('div', {{ className: 'viz-wrap' }});
    const detailBox = el('div', {{ className: 'detail-box' }});
    app.append(plotWrap, detailBox);

    function estimateTextW(str, fontSize) {{
      let w = 0;
      for (const ch of String(str || '')) {{
        w += ch.charCodeAt(0) <= 0x7f ? fontSize * 0.58 : fontSize * 1.02;
      }}
      return w;
    }}

    // ノード幅に合わせて最大2行へ折り返し、枠外はみ出しを防ぐ。
    function wrapLabel(str, maxW, fontSize) {{
      const text = String(str || '');
      if (estimateTextW(text, fontSize) <= maxW) return [text];
      const lines = [];
      let cur = '';
      for (const ch of text) {{
        if (estimateTextW(cur + ch, fontSize) > maxW && cur.length > 0) {{
          lines.push(cur);
          cur = ch;
          if (lines.length === 1) {{
            // 2行目は収まる範囲＋省略記号にする
            let rest = cur;
            const remainIdx = lines[0].length + 1;
            const tail = text.slice(remainIdx);
            for (const c2 of tail) {{
              if (estimateTextW(rest + c2 + '…', fontSize) > maxW) {{
                lines.push(rest + '…');
                return lines;
              }}
              rest += c2;
            }}
            lines.push(rest);
            return lines;
          }}
        }} else {{
          cur += ch;
        }}
      }}
      if (cur) lines.push(cur);
      return lines.slice(0, 2);
    }}

    function draw() {{
      // エッジラベル幅に応じて列間ギャップを動的確保し、ノード矩形とラベルの重なりを防ぐ。
      const nodeW = 176, nodeH = 58, rowGap = 58;
      const maxEdgeLabelW = edges.reduce((m, e) => Math.max(m, estimateTextW(e.label || '', 12)), 0);
      const colGap = Math.max(96, Math.min(168, Math.ceil(maxEdgeLabelW) + 34));
      const colW = nodeW + colGap;
      const rowH = nodeH + rowGap;

      const colIndex = new Map();
      const rowInfo = new Map();
      sortedLayerKeys.forEach((lk, ci) => {{
        const colNodes = layers.get(lk);
        colNodes.forEach((n, ri) => {{
          colIndex.set(n.id, ci);
          rowInfo.set(n.id, {{ ri, count: colNodes.length }});
        }});
      }});

      // 逆向きエッジ（フィードバック等）と中間列を跨ぐスキップエッジの本数を先に数え、上下に専用迂回レーンを確保する。
      const backLaneEdgeIdx = [];
      const topSkipEdgeIdx = [];
      edges.forEach((e, idx) => {{
        if (e.from === e.to) {{
          topSkipEdgeIdx.push(idx);
          return;
        }}
        const ciA = colIndex.get(e.from);
        const ciB = colIndex.get(e.to);
        const rA = rowInfo.get(e.from);
        const rB = rowInfo.get(e.to);
        if (ciA > ciB) {{
          // すぐ左列かつ明確に下側のノードへ下りるケース（例: 出力 -> センサ）は下レーン不要で直接 L 字接続する。
          const directDownLeft = (ciA - ciB === 1) && (rA.ri < rB.ri || (rA.count < rB.count && rB.ri === rB.count - 1)) && (rA.ri === rA.count - 1);
          if (!directDownLeft) backLaneEdgeIdx.push(idx);
        }} else if (ciB - ciA > 1) {{
          topSkipEdgeIdx.push(idx);
        }}
      }});

      const laneStep = 40;
      const padX = 40;
      const padTop = 36 + topSkipEdgeIdx.length * laneStep;
      const padBottom = 36 + backLaneEdgeIdx.length * laneStep;
      const maxRows = Math.max(...sortedLayerKeys.map((k) => layers.get(k).length), 1);
      const contentH = maxRows * rowH - rowGap;
      const W = Math.max(560, sortedLayerKeys.length * colW - colGap + padX * 2);
      const H = Math.max(220, padTop + contentH + padBottom);

      const pos = new Map();
      sortedLayerKeys.forEach((lk, ci) => {{
        const colNodes = layers.get(lk);
        const colContentH = colNodes.length * rowH - rowGap;
        const startY = padTop + (contentH - colContentH) / 2 + nodeH / 2;
        colNodes.forEach((n, ri) => {{
          pos.set(n.id, {{ x: padX + ci * colW + nodeW / 2, y: startY + ri * rowH }});
        }});
      }});

      const connectedEdges = new Set();
      const connectedNodes = new Set([selectedId]);
      edges.forEach((e, idx) => {{
        if (e.from === selectedId || e.to === selectedId) {{
          connectedEdges.add(idx);
          connectedNodes.add(e.from);
          connectedNodes.add(e.to);
        }}
      }});

      const svg = svgEl('svg', {{ class: 'plot', viewBox: `0 0 ${{W}} ${{H}}` }});
      const defs = svgEl('defs', {{}}, [
        svgEl('marker', {{ id: 'arrow', viewBox: '0 0 10 10', refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto-start-reverse' }}, [
          svgEl('path', {{ d: 'M 0 1 L 10 5 L 0 9 z', fill: 'var(--muted)' }}),
        ]),
        svgEl('marker', {{ id: 'arrow-hi', viewBox: '0 0 10 10', refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: 'auto-start-reverse' }}, [
          svgEl('path', {{ d: 'M 0 1 L 10 5 L 0 9 z', fill: 'var(--accent)' }}),
        ]),
      ]);
      svg.appendChild(defs);

      const edgeLayer = svgEl('g');
      const nodeLayer = svgEl('g');
      const labelLayer = svgEl('g');
      svg.append(edgeLayer, nodeLayer, labelLayer);

      const backLaneMap = new Map(backLaneEdgeIdx.map((edgeIdx, i) => [edgeIdx, i]));
      const topLaneMap = new Map(topSkipEdgeIdx.map((edgeIdx, i) => [edgeIdx, i]));
      const baseBottomY = padTop + contentH + 34;
      const baseTopY = padTop - 34;
      const placedLabels = [];

      // 角丸折れ線パスを生成する（戻り矢印や迂回レーンがノードを横切らないようにするため）。
      function roundedOrthPath(pts, radius = 12) {{
        if (pts.length < 2) return '';
        let d = `M ${{pts[0].x.toFixed(1)}} ${{pts[0].y.toFixed(1)}}`;
        for (let i = 1; i < pts.length - 1; i++) {{
          const p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1];
          const v1x = p0.x - p1.x, v1y = p0.y - p1.y;
          const v2x = p2.x - p1.x, v2y = p2.y - p1.y;
          const l1 = Math.hypot(v1x, v1y) || 1;
          const l2 = Math.hypot(v2x, v2y) || 1;
          const r = Math.min(radius, l1 / 2, l2 / 2);
          const ax = p1.x + (v1x / l1) * r, ay = p1.y + (v1y / l1) * r;
          const bx = p1.x + (v2x / l2) * r, by = p1.y + (v2y / l2) * r;
          d += ` L ${{ax.toFixed(1)}} ${{ay.toFixed(1)}} Q ${{p1.x.toFixed(1)}} ${{p1.y.toFixed(1)}}, ${{bx.toFixed(1)}} ${{by.toFixed(1)}}`;
        }}
        const last = pts[pts.length - 1];
        d += ` L ${{last.x.toFixed(1)}} ${{last.y.toFixed(1)}}`;
        return d;
      }}

      // エッジ描画（線のみ先に描き、ラベルは背景ピル付きで最前面へ配置する）
      edges.forEach((e, idx) => {{
        const a = pos.get(e.from);
        const b = pos.get(e.to);
        if (!a || !b) return;
        const hi = connectedEdges.has(idx);
        const ciA = colIndex.get(e.from);
        const ciB = colIndex.get(e.to);
        const rA = rowInfo.get(e.from);
        const rB = rowInfo.get(e.to);

        let d = '';
        let lx = (a.x + b.x) / 2;
        let ly = (a.y + b.y) / 2;

        if (e.from === e.to) {{
          // 自己ループ: 上側へ弧を描く
          const laneY = baseTopY - (topLaneMap.get(idx) || 0) * laneStep;
          const x1 = a.x - 18, y1 = a.y - nodeH / 2;
          const x2 = a.x + 18, y2 = a.y - nodeH / 2 - 4;
          d = roundedOrthPath([{{ x: x1, y: y1 }}, {{ x: x1, y: laneY }}, {{ x: x2, y: laneY }}, {{ x: x2, y: y2 }}], 10);
          lx = a.x;
          ly = laneY;
        }} else if (ciA === ciB) {{
          // 同一列の上下接続
          if (Math.abs(rA.ri - rB.ri) === 1) {{
            const down = b.y > a.y;
            const y1 = a.y + (down ? nodeH / 2 : -nodeH / 2);
            const y2 = b.y + (down ? -nodeH / 2 - 4 : nodeH / 2 + 4);
            d = `M ${{a.x}} ${{y1}} L ${{b.x}} ${{y2}}`;
            lx = a.x;
            ly = (y1 + y2) / 2;
          }} else {{
            const sideX = a.x + nodeW / 2 + 26;
            d = roundedOrthPath([
              {{ x: a.x + nodeW / 2, y: a.y }},
              {{ x: sideX, y: a.y }},
              {{ x: sideX, y: b.y }},
              {{ x: b.x + nodeW / 2 + 4, y: b.y }},
            ], 12);
            lx = sideX;
            ly = (a.y + b.y) / 2;
          }}
        }} else if (ciA > ciB) {{
          // 逆向きエッジ（フィードバック等）
          if (!backLaneMap.has(idx)) {{
            // すぐ左列かつ下側のノードへ直接 L 字接続（例: 出力 -> センサ）
            const x1 = a.x, y1 = a.y + nodeH / 2;
            const x2 = b.x + nodeW / 2 + 4, y2 = b.y;
            d = roundedOrthPath([{{ x: x1, y: y1 }}, {{ x: x1, y: y2 }}, {{ x: x2, y: y2 }}], 14);
            lx = (x1 + x2) / 2;
            ly = y2;
          }} else {{
            // 下側の専用レーンを迂回してノード横断を回避
            const laneY = baseBottomY + backLaneMap.get(idx) * laneStep;
            const pts = [];
            const hasNodeBelowA = rA.ri < rA.count - 1;
            const hasNodeBelowB = rB.ri < rB.count - 1;
            if (hasNodeBelowA) {{
              const escX = a.x + nodeW / 2 + 18;
              pts.push({{ x: a.x + nodeW / 2, y: a.y + 8 }}, {{ x: escX, y: a.y + 8 }}, {{ x: escX, y: laneY }});
            }} else {{
              pts.push({{ x: a.x, y: a.y + nodeH / 2 }}, {{ x: a.x, y: laneY }});
            }}
            if (hasNodeBelowB) {{
              const entX = b.x - nodeW / 2 - 18;
              pts.push({{ x: entX, y: laneY }}, {{ x: entX, y: b.y + 8 }}, {{ x: b.x - nodeW / 2 - 4, y: b.y + 8 }});
            }} else {{
              pts.push({{ x: b.x, y: laneY }}, {{ x: b.x, y: b.y + nodeH / 2 + 4 }});
            }}
            d = roundedOrthPath(pts, 14);
            lx = (a.x + b.x) / 2;
            ly = laneY;
          }}
        }} else if (topLaneMap.has(idx)) {{
          // 順方向スキップエッジ（複数列跨ぎ）: 上側専用レーンを迂回して中間ノードとの重なりを回避
          const laneY = baseTopY - topLaneMap.get(idx) * laneStep;
          const pts = [];
          const hasNodeAboveA = rA.ri > 0;
          const hasNodeAboveB = rB.ri > 0;
          if (hasNodeAboveA) {{
            const escX = a.x + nodeW / 2 + 18;
            pts.push({{ x: a.x + nodeW / 2, y: a.y - 8 }}, {{ x: escX, y: a.y - 8 }}, {{ x: escX, y: laneY }});
          }} else {{
            pts.push({{ x: a.x, y: a.y - nodeH / 2 }}, {{ x: a.x, y: laneY }});
          }}
          if (hasNodeAboveB) {{
            const entX = b.x - nodeW / 2 - 18;
            pts.push({{ x: entX, y: laneY }}, {{ x: entX, y: b.y - 8 }}, {{ x: b.x - nodeW / 2 - 4, y: b.y - 8 }});
          }} else {{
            pts.push({{ x: b.x, y: laneY }}, {{ x: b.x, y: b.y - nodeH / 2 - 4 }});
          }}
          d = roundedOrthPath(pts, 14);
          lx = (a.x + b.x) / 2;
          ly = laneY;
        }} else {{
          // 通常の隣接列順方向エッジ
          const x1 = a.x + nodeW / 2;
          const y1 = a.y;
          const x2 = b.x - nodeW / 2 - 4;
          const y2 = b.y;
          const mx = (x1 + x2) / 2;
          d = `M ${{x1}} ${{y1}} C ${{mx}} ${{y1}}, ${{mx}} ${{y2}}, ${{x2}} ${{y2}}`;
          lx = mx;
          ly = (y1 + y2) / 2;
        }}

        edgeLayer.appendChild(svgEl('path', {{
          d,
          fill: 'none',
          stroke: hi ? 'var(--accent)' : 'var(--muted)',
          'stroke-width': hi ? 2.4 : 1.5,
          opacity: hi ? 1 : 0.65,
          'marker-end': hi ? 'url(#arrow-hi)' : 'url(#arrow)',
        }}));

        if (e.label) {{
          const fontSize = 12;
          const textW = Math.ceil(estimateTextW(e.label, fontSize));
          const pillW = textW + 12;
          const pillH = 20;
          // 既存ラベルと重なる場合は上下にずらして衝突を回避する。
          let finalY = ly;
          for (let attempt = 0; attempt < 6; attempt++) {{
            const overlap = placedLabels.some((r) =>
              Math.abs(lx - r.x) < (pillW + r.w) / 2 + 4 &&
              Math.abs(finalY - r.y) < (pillH + r.h) / 2 + 3
            );
            if (!overlap) break;
            const step = Math.ceil((attempt + 1) / 2) * (pillH + 4);
            finalY = ly + (attempt % 2 === 0 ? -step : step);
          }}
          placedLabels.push({{ x: lx, y: finalY, w: pillW, h: pillH }});

          const lg = svgEl('g');
          lg.appendChild(svgEl('rect', {{
            x: lx - pillW / 2, y: finalY - pillH / 2, width: pillW, height: pillH, rx: 5,
            fill: 'var(--surface)',
            stroke: hi ? 'var(--accent)' : 'var(--border)',
            'stroke-width': hi ? 1.2 : 0.9,
            opacity: 0.95,
          }}));
          lg.appendChild(svgEl('text', {{
            x: lx, y: finalY + 4, 'text-anchor': 'middle',
            fill: hi ? 'var(--accent)' : 'var(--text)',
            'font-size': fontSize,
            'font-weight': hi ? '600' : '400',
            text: e.label,
          }}));
          labelLayer.appendChild(lg);
        }}
      }});

      // ノード描画（表示幅ベースで最大2行折り返し）
      nodes.forEach((n) => {{
        const p = pos.get(n.id);
        const isSel = n.id === selectedId;
        const isConn = connectedNodes.has(n.id);
        const g = svgEl('g', {{
          style: 'cursor:pointer',
          opacity: isConn ? 1 : 0.45,
          onClick: () => {{ selectedId = n.id; draw(); }},
        }});
        g.appendChild(svgEl('rect', {{
          x: p.x - nodeW / 2, y: p.y - nodeH / 2, width: nodeW, height: nodeH, rx: 9,
          fill: isSel ? 'var(--accent-soft)' : 'var(--surface-2)',
          stroke: isSel ? 'var(--accent)' : 'var(--border)',
          'stroke-width': isSel ? 2.2 : 1.3,
        }}));
        const lines = wrapLabel(n.label, nodeW - 20, 14);
        if (lines.length === 1) {{
          g.appendChild(svgEl('text', {{
            x: p.x, y: p.y + 4, 'text-anchor': 'middle',
            fill: 'var(--text)', 'font-size': 14, 'font-weight': isSel ? '700' : '500',
            text: lines[0],
          }}));
        }} else {{
          const t = svgEl('text', {{
            x: p.x, y: p.y - 4, 'text-anchor': 'middle',
            fill: 'var(--text)', 'font-size': 13.5, 'font-weight': isSel ? '700' : '500',
          }});
          t.appendChild(svgEl('tspan', {{ x: p.x, dy: 0, text: lines[0] }}));
          t.appendChild(svgEl('tspan', {{ x: p.x, dy: 17, text: lines[1] }}));
          g.appendChild(t);
        }}
        nodeLayer.appendChild(g);
      }});

      plotWrap.innerHTML = '';
      // フロー図は横に長くなりやすい。最小文字（エッジラベル 12px）が実表示で潰れないよう縮小を止め、横スクロールに任せる。
      lockMinScale(svg, W, 12);
      plotWrap.appendChild(svg);

      const sel = nodes.find((n) => n.id === selectedId);
      detailBox.innerHTML = '';
      if (sel) {{
        const incoming = edges.filter((e) => e.to === sel.id).map((e) => e.from);
        const outgoing = edges.filter((e) => e.from === sel.id).map((e) => e.to);
        detailBox.appendChild(el('h3', {{ text: sel.label + (sel.group ? ` [${{sel.group}}]` : '') }}));
        if (sel.summary) detailBox.appendChild(el('p', {{ text: sel.summary }}));
        if (sel.detail) detailBox.appendChild(el('p', {{ text: sel.detail }}));
        const chips = el('div', {{ className: 'chips' }});
        if (incoming.length) chips.appendChild(el('span', {{ className: 'chip', text: '入力: ' + incoming.join(', ') }}));
        if (outgoing.length) chips.appendChild(el('span', {{ className: 'chip', text: '出力: ' + outgoing.join(', ') }}));
        if (chips.childNodes.length) detailBox.appendChild(chips);
      }}
    }}

    draw();
  }}

  // =========================================================================
  // 4. comparison_matrix
  // =========================================================================
  function renderComparisonMatrix() {{
    const weights = {{}};
    for (const c of SPEC.criteria) weights[c.key] = c.weight;
    setStateProvider(() => {{
      const totalW = SPEC.criteria.reduce((acc, c) => acc + weights[c.key], 0) || 1;
      const top = SPEC.options.map((o) => ({{ name: o.name, score: SPEC.criteria.reduce((a, c) => a + (o.scores[c.key] || 0) * weights[c.key], 0) / totalW }}))
        .sort((a, b) => b.score - a.score)[0];
      const out = {{}};
      for (const c of SPEC.criteria) out['重み:' + c.label] = fmtNum(weights[c.key]);
      out['1位'] = top ? top.name : '';
      return out;
    }});

    const resetBtn = el('button', {{
      className: 'btn', type: 'button', text: '重みをリセット',
      onClick: () => {{
        for (const c of SPEC.criteria) {{
          weights[c.key] = c.weight;
          const inp = controls.querySelector(`[data-key="${{c.key}}"]`);
          const valEl = controls.querySelector(`[data-val="${{c.key}}"]`);
          if (inp) inp.value = String(c.weight);
          if (valEl) valEl.textContent = fmtNum(c.weight);
        }}
        draw();
      }},
    }});
    headActions.appendChild(resetBtn);

    const rankList = el('div', {{ className: 'rank-list' }});
    const controls = el('div', {{ className: 'controls' }});

    for (const c of SPEC.criteria) {{
      const valSpan = el('span', {{ className: 'slider-val', 'data-val': c.key, text: fmtNum(weights[c.key]) }});
      const slider = el('input', {{
        type: 'range', min: 0, max: 10, step: 0.5, value: weights[c.key], 'data-key': c.key,
        onInput: (ev) => {{
          weights[c.key] = parseFloat(ev.target.value);
          valSpan.textContent = fmtNum(weights[c.key]);
          draw();
        }},
      }});
      controls.appendChild(el('div', {{ className: 'slider-row' }}, [
        el('div', {{ className: 'slider-head' }}, [el('span', {{ text: `重要度: ${{c.label}}` }}), valSpan]),
        slider,
      ]));
    }}

    app.append(rankList, controls);

    function draw() {{
      const totalW = SPEC.criteria.reduce((acc, c) => acc + weights[c.key], 0) || 1;
      const scored = SPEC.options.map((opt, idx) => {{
        let sum = 0;
        for (const c of SPEC.criteria) sum += (opt.scores[c.key] || 0) * weights[c.key];
        return {{ ...opt, idx, score: sum / totalW }};
      }}).sort((a, b) => b.score - a.score);

      const maxScore = Math.max(...scored.map((s) => s.score), 100);
      rankList.innerHTML = '';
      scored.forEach((opt, rank) => {{
        const pct = Math.min(100, Math.max(0, (opt.score / maxScore) * 100));
        const chips = el('div', {{ className: 'chips' }}, SPEC.criteria.map((c) =>
          el('span', {{ className: 'chip', text: `${{c.label}}: ${{fmtNum(opt.scores[c.key] || 0)}}` }})
        ));
        rankList.appendChild(el('div', {{ className: 'rank-item' }}, [
          el('div', {{ className: 'rank-top' }}, [
            el('strong', {{ text: `#${{rank + 1}}  ${{opt.name}}` }}),
            el('span', {{ className: 'slider-val', text: `${{fmtNum(opt.score)}} pt` }}),
          ]),
          el('div', {{ className: 'rank-bar-bg' }}, [
            el('div', {{ className: 'rank-bar-fill', style: `width:${{pct}}%;background:${{COLORS[opt.idx % COLORS.length]}}` }}),
          ]),
          opt.note ? el('div', {{ className: 'rank-note', text: opt.note }}) : null,
          chips,
        ]));
      }});
    }}

    draw();
  }}

  // ===== 図の現在値（フォローアップ質問・Send to Bot の差し込み用）。各レンダラーが上書きする =====
  let currentState = () => ({{}});
  const BASIS = {_safe_json_for_script(BASIS_LABELS)};
  function setStateProvider(fn) {{ currentState = fn; }}
  window.__xangiVizGetState = () => currentState();

{EXTRA_JS}
  if (SPEC.type === 'function_slider') renderFunctionSlider();
  else if (SPEC.type === 'chart_interactive') renderChartInteractive();
  else if (SPEC.type === 'flow_explorer') renderFlowExplorer();
  else if (SPEC.type === 'comparison_matrix') renderComparisonMatrix();
  else if (EXTRA_RENDERERS[SPEC.type]) EXTRA_RENDERERS[SPEC.type]();

  // ===== フォローアップ・ブリッジ =====
  // Web Chat 内（iframe）では親画面へ postMessage し、xangi 本体が入力欄に文を入れる（自動送信しない）。
  // 単独表示（Discord の閲覧 URL など）では親がいないので、クリップボードへコピーする。
  function fillPrompt(template) {{
    const values = currentState();
    const all = Object.entries(values).map(([k, v]) => `${{k}}=${{v}}`).join('、');
    return template.replace(/\{{(\w+)\}}/g, (m, key) => key === 'state' ? all : (key in values ? String(values[key]) : m));
  }}
  function sendFollowup(text, statusEl) {{
    const embedded = window.parent && window.parent !== window;
    if (embedded) {{
      window.parent.postMessage({{ type: 'xangi-viz.followup', schemaVersion: 1, text }}, '*');
      statusEl.textContent = 'チャットの入力欄に入れました。内容を確認して送信してください。';
      return;
    }}
    const done = () => {{ statusEl.textContent = '質問文をコピーしました。チャットに貼り付けて送ってください。'; }};
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, () => {{ statusEl.textContent = text; }});
    else statusEl.textContent = text;
  }}
  if (SPEC.followups && SPEC.followups.length) {{
    const status = el('p', {{ className: 'followup-status', role: 'status' }});
    const bar = el('div', {{ className: 'followups' }}, SPEC.followups.map((f) => el('button', {{
      className: 'btn followup', type: 'button', text: '↗ ' + f.label,
      title: '押すとこの条件で AI への質問文を作ります',
      onClick: () => sendFollowup(fillPrompt(f.prompt), status),
    }})));
    app.append(bar, status);
  }}
  // custom_html の内側の枠からの依頼は、親画面へ中継する（内側は別オリジンで xangi に直接触れない）。
  window.addEventListener('message', (ev) => {{
    const inner = document.querySelector('iframe.custom-frame');
    const m = ev.data;
    if (!inner || ev.source !== inner.contentWindow || !m || m.type !== 'xangi-viz.followup' || typeof m.text !== 'string') return;
    const status = document.querySelector('.followup-status') || app.appendChild(el('p', {{ className: 'followup-status', role: 'status' }}));
    sendFollowup(m.text.slice(0, 2000), status);
  }});
}})();
</script>
</body>
</html>
"""
