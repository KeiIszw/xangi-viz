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
from templates import TemplateValidationError, render_widget_html, validate_spec  # noqa: E402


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

        # テンプレート一覧とスキーマ取得
        status, _, body = self._req("GET", "/api/templates")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["templates"]), 4)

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


if __name__ == "__main__":
    unittest.main()
