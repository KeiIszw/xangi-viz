"""xangi-viz のユニットテストおよび HTTP API 統合テスト。

実行例:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from runtime import create_server  # noqa: E402
from templates import TEMPLATE_CATALOG, TemplateValidationError, assess_value, render_widget_html, validate_spec  # noqa: E402


class TestTemplates(unittest.TestCase):
    """4 種類の JSON DSL バリデーションと単一 HTML レンダリングの検証。"""

    def test_function_slider_shorthand_expr(self) -> None:
        spec = validate_spec(
            {
                "type": "function_slider",
                "title": "正弦波",
                "params": [{"key": "a", "min": 1, "max": 5, "default": 2}],
                "expr": "a * sin(x)",
            }
        )
        self.assertEqual(len(spec["series"]), 1)
        html_out = render_widget_html(spec)
        self.assertIn("renderFunctionSlider", html_out)
        self.assertNotIn("https://", html_out)

    def test_chart_interactive_line_and_scatter(self) -> None:
        line_spec = validate_spec(
            {
                "type": "chart_interactive",
                "chartKind": "line",
                "title": "精度",
                "labels": ["E1", "E2"],
                "series": [{"name": "Valid", "values": [70, 85]}],
            }
        )
        self.assertIn("Valid", render_widget_html(line_spec))

        scatter_spec = validate_spec(
            {
                "type": "chart_interactive",
                "chartKind": "scatter",
                "title": "散布図",
                "series": [{"name": "Run1", "points": [{"x": 1, "y": 2, "label": "A"}]}],
            }
        )
        self.assertIn("Run1", render_widget_html(scatter_spec))

    def test_flow_explorer_and_invalid_edge(self) -> None:
        spec = validate_spec(
            {
                "type": "flow_explorer",
                "title": "フロー",
                "nodes": [{"id": "a", "label": "入力"}, {"id": "b", "label": "出力"}],
                "edges": [{"from": "a", "to": "b", "label": "変換"}],
            }
        )
        self.assertIn("renderFlowExplorer", render_widget_html(spec))

        with self.assertRaises(TemplateValidationError):
            validate_spec(
                {
                    "type": "flow_explorer",
                    "nodes": [{"id": "a", "label": "A"}],
                    "edges": [{"from": "a", "to": "missing"}],
                }
            )

    def test_comparison_matrix(self) -> None:
        spec = validate_spec(
            {
                "type": "comparison_matrix",
                "title": "比較",
                "criteria": [{"key": "cost", "label": "コスト", "weight": 5}],
                "options": [{"name": "案A", "scores": {"cost": 80}}],
            }
        )
        self.assertIn("renderComparisonMatrix", render_widget_html(spec))

    def test_script_tag_escape(self) -> None:
        spec = validate_spec(
            {
                "type": "flow_explorer",
                "title": "XSS</script><script>alert(1)</script>",
                "nodes": [{"id": "a", "label": "<b>A</b>"}],
            }
        )
        html_out = render_widget_html(spec)
        self.assertNotIn("</script><script>alert(1)</script>", html_out)


class TestValueGate(unittest.TestCase):
    """図にする価値の判定（Intelligent UI 風の「必要な時だけ図」）を確認する。"""

    def test_static_formula_and_missing_takeaway_are_low_value(self) -> None:
        spec = validate_spec({"type": "function_slider", "expr": "2 * x"})
        reasons = assess_value(spec)
        self.assertTrue(any("takeaway" in r for r in reasons))
        self.assertTrue(any("パラメータ" in r for r in reasons))

    def test_few_points_and_small_comparison_are_low_value(self) -> None:
        chart = validate_spec({"type": "chart_interactive", "takeaway": "t", "chartKind": "bar",
                               "labels": ["a", "b"], "series": [{"name": "s", "values": [1, 2]}]})
        self.assertTrue(assess_value(chart))
        matrix = validate_spec({"type": "comparison_matrix", "takeaway": "t",
                                "criteria": [{"key": "c1", "label": "速さ"}, {"key": "c2", "label": "価格"}],
                                "options": [{"name": "A", "scores": {"c1": 3, "c2": 4}},
                                            {"name": "B", "scores": {"c1": 4, "c2": 2}}]})
        self.assertTrue(assess_value(matrix))

    def test_branching_flow_with_takeaway_passes(self) -> None:
        spec = validate_spec({"type": "flow_explorer", "takeaway": "誤差が制御器へ戻る",
                              "nodes": [{"id": i} for i in "abcd"],
                              "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"},
                                        {"from": "c", "to": "d"}, {"from": "d", "to": "b"}]})
        self.assertEqual(assess_value(spec), [])
        self.assertIn("誤差が制御器へ戻る", render_widget_html(spec))


class TestExtraTemplates(unittest.TestCase):
    """calculator / timeline / step_explainer / quiz の検証・価値判定・描画を確認する。"""

    def test_examples_pass_and_render(self) -> None:
        for kind in ("calculator", "timeline", "step_explainer", "quiz", "explainer", "custom_html"):
            spec = validate_spec(TEMPLATE_CATALOG[kind]["example"])
            self.assertEqual(assess_value(spec), [], kind)
            self.assertIn("EXTRA_RENDERERS", render_widget_html(spec))

    def test_invalid_and_low_value(self) -> None:
        with self.assertRaises(TemplateValidationError):
            validate_spec({"type": "quiz", "questions": [{"q": "?", "choices": ["a", "b"], "answer": 5}]})
        with self.assertRaises(TemplateValidationError):
            validate_spec({"type": "calculator", "inputs": [{"key": "a"}], "outputs": [{"key": "a", "expr": "a"}]})
        timeline = validate_spec({"type": "timeline", "takeaway": "t",
                                  "events": [{"date": 2024, "label": "x"}, {"date": "2020", "label": "y"}]})
        self.assertEqual([e["date"] for e in timeline["events"]], ["2020", "2024"])
        self.assertTrue(assess_value(timeline))


class TestExplainerImages(unittest.TestCase):
    """explainer の画像埋め込みが、許可した場所の画像ファイルだけを data URI にすることを確認する。"""

    def _spec(self, image: str) -> dict:
        return validate_spec({"type": "explainer", "takeaway": "t", "sections": [{"heading": "h", "blocks": [
            {"kind": "hero", "image": image}, {"kind": "text", "text": "a"}, {"kind": "text", "text": "b"}]}]})

    def test_embeds_local_png_and_rejects_others(self) -> None:
        import tempfile

        from templates_extra import embed_images

        with tempfile.TemporaryDirectory() as root:
            png = Path(root) / "a.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            spec = embed_images(self._spec(str(png)), [Path(root)])
            self.assertTrue(spec["sections"][0]["blocks"][0]["image"].startswith("data:image/png;base64,"))
            for bad in ("https://example.com/a.png", "/etc/hostname", str(Path(root) / "missing.png")):
                with self.assertRaises(TemplateValidationError):
                    embed_images(self._spec(bad), [Path(root)])


class TestOpenIntelligentUiFeatures(unittest.TestCase):
    """フォローアップ質問・値の根拠バッジ・自由 HTML 枠を確認する。"""

    def test_followups_and_basis(self) -> None:
        spec = validate_spec({**TEMPLATE_CATALOG["calculator"]["example"], "basis": "illustrative",
                              "followups": [{"label": "この条件で聞く", "prompt": "{state} の時の注意点は？"}]})
        page = render_widget_html(spec)
        self.assertIn("xangi-viz.followup", page)
        self.assertIn("仮の値（例示）", page)
        with self.assertRaises(TemplateValidationError):
            validate_spec({**TEMPLATE_CATALOG["calculator"]["example"], "basis": "made-up"})
        with self.assertRaises(TemplateValidationError):
            validate_spec({**TEMPLATE_CATALOG["calculator"]["example"], "followups": [{"label": "x"}] * 5})

    def test_custom_html_is_isolated(self) -> None:
        with self.assertRaises(TemplateValidationError):
            validate_spec({"type": "custom_html", "html": "<p>x</p>"})  # whyCustom なし
        spec = validate_spec({"type": "custom_html", "whyCustom": "3D", "html": "<p>x</p>",
                              "js": "const s = '</script><img src=x onerror=alert(1)>';"})
        self.assertNotIn("</script><img", spec["srcdoc"])
        self.assertIn("connect-src 'none'", spec["srcdoc"])
        page = render_widget_html(spec)
        self.assertIn("allow-scripts", page)
        self.assertNotIn("allow-same-origin", page)


class TestMinimumFontSize(unittest.TestCase):
    """図中の文字が最小サイズ（12px）を下回らないことを全テンプレートで確認する。"""

    def test_no_font_below_minimum(self) -> None:
        import re

        for kind, entry in TEMPLATE_CATALOG.items():
            page = render_widget_html(validate_spec(entry["example"]))
            css_sizes = [float(v) for v in re.findall(r"font-size: ?([0-9.]+)px", page)]
            svg_sizes = [float(v) for v in re.findall(r"'font-size': ([0-9.]+)", page)]
            self.assertTrue(css_sizes and min(css_sizes) >= 12, kind)
            self.assertTrue(all(v >= 12 for v in svg_sizes), kind)
        self.assertIn("const MIN_FONT_PX = 12;", page)


class TestHttpRuntime(unittest.TestCase):
    """認証・モード切替・ウィジェット生成・UI 配信の HTTP 統合テスト。"""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmpdir.name)
        self.token = "test-secret-token"
        self.server = create_server(self.workspace, self.token, "https://xangi.example.ts.net")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmpdir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, auth: bool = True) -> tuple[int, str, bytes]:
        url = f"http://127.0.0.1:{self.port}{path}"
        headers: dict[str, str] = {}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers.get("Content-Type", ""), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Content-Type", ""), err.read()

    def test_auth_required(self) -> None:
        status, _, _ = self._req("GET", "/health", auth=False)
        self.assertEqual(status, 401)
        status, _, body = self._req("GET", "/health", auth=True)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ready"])

    def test_mode_toggle_and_widget_lifecycle(self) -> None:
        # 初期状態は OFF
        status, _, body = self._req("GET", "/api/mode?scope=ch-1")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["enabled"])

        # ON に切替
        status, _, body = self._req("PUT", "/api/mode", {"scope": "ch-1", "enabled": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["enabled"])

        # 表示名付きで保存され、名前を省いた更新では名前が残る。削除すると既定（OFF）に戻る
        status, _, body = self._req("PUT", "/api/mode", {"scope": "123456789012345678", "enabled": True, "label": "Discord #general"})
        self.assertEqual(json.loads(body)["label"], "Discord #general")
        status, _, body = self._req("PUT", "/api/mode", {"scope": "123456789012345678", "enabled": False})
        self.assertEqual(json.loads(body)["label"], "Discord #general")
        status, _, page = self._req("GET", "/ui")
        self.assertIn("Discord #general", page.decode("utf-8"))
        status, _, _ = self._req("POST", "/api/mode/delete", {"scope": "123456789012345678"})
        self.assertEqual(status, 200)
        status, _, _ = self._req("POST", "/api/mode/delete", {"scope": "123456789012345678"})
        self.assertEqual(status, 404)

        # テンプレート一覧とスキーマ取得
        status, _, body = self._req("GET", "/api/templates")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["templates"]), 11)

        status, _, body = self._req("GET", "/api/templates/function_slider/schema")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["type"], "function_slider")

        # ウィジェット生成
        status, _, body = self._req(
            "POST",
            "/api/widgets",
            {
                "scope": "ch-1",
                "spec": {
                    "type": "function_slider",
                    "title": "減衰振動",
                    "takeaway": "減衰比を上げるほど振動が早く収まる",
                    "params": [{"key": "zeta", "label": "減衰比", "min": 0, "max": 2, "step": 0.1, "default": 0.2}],
                    "expr": "exp(-zeta * x) * cos(3 * x)",
                },
            },
        )
        self.assertEqual(status, 201)
        created = json.loads(body)
        wid = created["id"]
        self.assertTrue(Path(created["htmlPath"]).exists())
        self.assertEqual(created["viewUrl"], f"https://xangi.example.ts.net/api/extensions/xangi-viz/service/ui/v/{wid}")
        self.assertEqual(created["mediaDirective"], f"MEDIA:{created['htmlPath']}")

        # 価値の低い仕様は 422 low_value で弾き、force=true なら生成する
        low_spec = {"type": "flow_explorer", "title": "3 段", "nodes": [{"id": "a"}, {"id": "b"}, {"id": "c"}],
                    "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]}
        status, _, body = self._req("POST", "/api/widgets", {"scope": "ch-1", "spec": low_spec})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)["code"], "low_value")
        status, _, body = self._req("POST", "/api/widgets", {"scope": "ch-1", "spec": low_spec, "force": True})
        self.assertEqual(status, 201)

        # /ui と /ui/v/<id> の表示
        status, ctype, html_body = self._req("GET", "/ui")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("減衰振動", html_body.decode("utf-8"))

        status, ctype, html_body = self._req("GET", f"/ui/v/{wid}")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("renderFunctionSlider", html_body.decode("utf-8"))

        # ピン留めと削除
        status, _, body = self._req("POST", f"/api/widgets/{wid}/pin", {"pinned": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["pinned"])

        status, _, _ = self._req("DELETE", f"/api/widgets/{wid}")
        self.assertEqual(status, 200)
        self.assertFalse(Path(created["htmlPath"]).exists())


class TestInteractiveSurfaceAndBreakdown(unittest.TestCase):
    """interactive_surface・Breakdown・custom_html パレット規約のテスト。"""

    def test_interactive_surface_and_explainer_breakdown(self) -> None:
        from templates import TEMPLATE_CATALOG, assess_value, render_widget_html, validate_spec

        # interactive_surface のスキーマ例が検証・価値判定・HTML 描画を通る
        spec = validate_spec(TEMPLATE_CATALOG["interactive_surface"]["example"])
        self.assertEqual(assess_value(spec), [])
        html_out = render_widget_html(spec)
        self.assertIn("renderInteractiveSurface", html_out)
        self.assertIn("createBreakdownWidget", html_out)
        self.assertIn("__xangiVizGetState", html_out)

        # コントロールも編集可能項目も無い静的パネルは low_value になる
        static_spec = validate_spec({
            "type": "interactive_surface",
            "title": "静的パネル",
            "takeaway": "動かすものがない",
            "controls": [],
            "panels": [{"kind": "note", "text": "ただの説明"}],
        })
        self.assertTrue(len(assess_value(static_spec)) > 0)

        # explainer の breakdown ブロック
        ex_spec = validate_spec({
            "type": "explainer",
            "title": "予算内訳テスト",
            "takeaway": "項目を動かすと合計と構成比が即時更新される",
            "sections": [{
                "heading": "内訳",
                "blocks": [
                    {
                        "kind": "breakdown",
                        "title": "月次コスト",
                        "unit": "万円",
                        "items": [
                            {"label": "固定費", "value": 12, "editable": True},
                            {"label": "変動費", "value": 8, "editable": True},
                        ],
                    },
                    {"kind": "callout", "text": "固定費を抑えると毎月の余力が安定する"},
                    {"kind": "stats", "items": [{"value": "20万円", "label": "月額合計"}, {"value": "60%", "label": "固定費比率"}]},
                ],
            }],
        })
        self.assertEqual(assess_value(ex_spec), [])
        self.assertIn("createBreakdownWidget", render_widget_html(ex_spec))

    def test_custom_html_exposes_chart_palette(self) -> None:
        from templates import render_widget_html, validate_spec

        spec = validate_spec({
            "type": "custom_html",
            "title": "パレット確認",
            "takeaway": "系列カラー変数が使える",
            "whyCustom": "テスト用",
            "html": "<div>ok</div>",
        })
        self.assertIn("--c0:#155f9f", spec["srcdoc"])
        self.assertIn("--c5:#17869a", spec["srcdoc"])
        self.assertIn("xangiFollowup", render_widget_html(spec))


class TestVersioningFeedbackAndPromotion(unittest.TestCase):
    """版管理（v1/v2・楽観ロック）・Send to Bot・xangi-report 昇格のテスト。"""

    def test_versions_feedback_and_promote(self) -> None:
        from runtime import handle_api_request
        from storage import VizStorage

        calls: list[tuple[str, dict[str, object]]] = []

        def fake_tool(command: str, flags: dict[str, object]) -> str:
            calls.append((command, flags))
            if command == "trigger":
                return "✅ トリガーを発火しました (id: trig-1, source: xangi-viz)"
            if command == "extension_request":
                return json.dumps({"report": {"id": "rep-20261219-01", "revision": 1}})
            raise AssertionError(f"unexpected command: {command}")

        with tempfile.TemporaryDirectory() as tmp:
            storage = VizStorage(Path(tmp))
            v1_spec = {
                "type": "calculator",
                "title": "予算 v1",
                "takeaway": "単価と日数から合計を求める",
                "inputs": [
                    {"key": "days", "label": "日数", "min": 1, "max": 10, "default": 5},
                    {"key": "rate", "label": "日額", "min": 100, "max": 500, "default": 200},
                ],
                "outputs": [
                    {"key": "total", "label": "合計", "expr": "days * rate"},
                    {"key": "tax", "label": "税込", "expr": "total * 1.1"},
                ],
            }
            status, _, body = handle_api_request(
                storage, "POST", "/api/widgets", {},
                {"scope": "1545082204802125937", "spec": v1_spec},
                "https://xangi.example.ts.net",
                tool_executor=fake_tool,
            )
            self.assertEqual(status, 201)
            created = json.loads(body)
            wid = created["id"]
            self.assertEqual(created["version"], 1)

            # v2 へ更新
            v2_spec = {**v1_spec, "title": "予算 v2（旅館なし）"}
            status, _, body = handle_api_request(
                storage, "PUT", f"/api/widgets/{wid}", {},
                {"if_version": 1, "changeNote": "旅館を外した", "spec": v2_spec},
                "https://xangi.example.ts.net",
                tool_executor=fake_tool,
            )
            self.assertEqual(status, 200)
            updated = json.loads(body)
            self.assertEqual(updated["version"], 2)

            # 古い if_version で更新すると 409 Conflict
            status, _, _ = handle_api_request(
                storage, "PUT", f"/api/widgets/{wid}", {},
                {"if_version": 1, "spec": v2_spec},
                "https://xangi.example.ts.net",
                tool_executor=fake_tool,
            )
            self.assertEqual(status, 409)

            # 版一覧と個別版の閲覧（ツールバー付き・保存本体は純粋 HTML）
            status, _, body = handle_api_request(
                storage, "GET", f"/api/widgets/{wid}/versions", {}, {},
                "https://xangi.example.ts.net",
            )
            self.assertEqual(status, 200)
            self.assertEqual(len(json.loads(body)["versions"]), 2)

            status, _, v1_page = handle_api_request(
                storage, "GET", f"/ui/v/{wid}", {"v": ["1"]}, {},
                "https://xangi.example.ts.net",
            )
            self.assertEqual(status, 200)
            v1_text = v1_page.decode("utf-8")
            self.assertIn("予算 v1", v1_text)
            self.assertIn("data-xangi-viz-toolbar", v1_text)
            # ファイル本体にはツールバーが混入しない
            raw_file = Path(created["htmlPath"]).read_text(encoding="utf-8")
            self.assertNotIn("data-xangi-viz-toolbar", raw_file)

            # Send to Bot（feedback）
            status, _, body = handle_api_request(
                storage, "POST", f"/api/widgets/{wid}/feedback", {},
                {"comment": "さらに10%削って", "state": {"日数": "5", "日額": "200"}, "version": 2},
                "https://xangi.example.ts.net",
                tool_executor=fake_tool,
            )
            self.assertEqual(status, 200)
            self.assertEqual(calls[-1][0], "trigger")
            self.assertEqual(calls[-1][1]["channel"], "1545082204802125937")
            self.assertIn("さらに10%削って", str(calls[-1][1]["message"]))
            self.assertIn("if_version: 2", str(calls[-1][1]["message"]))

            # xangi-report 昇格（promote）
            status, _, body = handle_api_request(
                storage, "POST", f"/api/widgets/{wid}/promote", {},
                {"version": 2},
                "https://xangi.example.ts.net",
                tool_executor=fake_tool,
            )
            self.assertEqual(status, 200)
            promo_res = json.loads(body)
            self.assertEqual(promo_res["reportId"], "rep-20261219-01")
            self.assertEqual(calls[-1][0], "extension_request")
            self.assertEqual(calls[-1][1]["id"], "xangi-report")
            sent_body = json.loads(str(calls[-1][1]["body-json"]))
            self.assertNotIn("data-xangi-viz-toolbar", sent_body["content"])

            # 削除すると全バージョンファイルも消える
            v1_file = storage.widgets_dir / f"{wid}.v1.html"
            v2_file = storage.widgets_dir / f"{wid}.v2.html"
            self.assertTrue(v1_file.exists() and v2_file.exists())
            status, _, _ = handle_api_request(storage, "DELETE", f"/api/widgets/{wid}", {}, {}, None)
            self.assertEqual(status, 200)
            self.assertFalse(v1_file.exists())
            self.assertFalse(v2_file.exists())


if __name__ == "__main__":
    unittest.main()
