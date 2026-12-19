#!/usr/bin/env python3
"""xangi Managed Extension「xangi-viz」の HTTP ランタイム。

xangi 本体が `scripts/xangi-extension serve --workspace <path>` で起動する。
127.0.0.1 の自動割当ポートで待ち受け、readiness JSON を標準出力へ 1 行出力する。
stdin 切断・SIGTERM・SIGINT を受け取ったら安全に終了する。

主な API（AI からは `xangi tool extension_request --id xangi-viz --capability xangi-viz.manage` で呼ぶ）:
    GET  /health                          ヘルスチェック
    GET  /api/mode?scope=<id>             指定スコープの ON/OFF 状態取得（scope 省略時は global + 一覧）
    PUT  /api/mode                        ON/OFF 状態更新 {"scope": "...", "enabled": true}
    POST /api/mode                        同上（POST 互換）
    GET  /api/templates                   テンプレート種別と短い説明の一覧
    GET  /api/templates/<type>/schema     指定テンプレートの JSON 例・スキーマ
    GET  /api/widgets?limit=20&scope=...  生成済みウィジェット一覧
    POST /api/widgets                     JSON DSL から単一 HTML を生成・保存し、htmlPath と viewUrl を返す
    GET  /api/widgets/<id>                個別ウィジェットのメタデータ取得
    PUT  /api/widgets/<id>                既存ウィジェットを新版（v2, v3...）で更新（if_version 楽観ロック対応）
    GET  /api/widgets/<id>/versions       版履歴一覧
    POST /api/widgets/<id>/versions       PUT /api/widgets/<id> の POST 互換エイリアス
    POST /api/widgets/<id>/feedback       図の現在状態とコメントを元チャンネルの Bot へ送信（trigger 経由）
    POST /api/widgets/<id>/promote        図の HTML を xangi-report へ長期レポートとして登録
    POST /api/widgets/<id>/pin            ピン留め切替 {"pinned": true}
    DELETE /api/widgets/<id>              ウィジェット削除
    GET  /ui                              管理画面 HTML
    GET  /ui/v/<id>[?v=N]                 個別インタラクティブ図 HTML（版切替・Send to Bot・レポート昇格バー付き）

副作用:
    <workspace>/.xangi/extensions/data/xangi-viz/ 配下に modes.json, widgets.json, widgets/<id>.html を書き込む。
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import signal
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from storage import VizStorage, VizStorageError  # noqa: E402
from templates import (  # noqa: E402
    LowValueError,
    TemplateValidationError,
    assess_value,
    get_template_schema,
    list_template_summaries,
    render_widget_html,
    validate_spec,
)
from templates_extra import embed_images  # noqa: E402
from ui import inject_viewer_toolbar, render_dashboard_html  # noqa: E402

EXTENSION_ID = "xangi-viz"
VERSION = "0.5.0"
# JSON DSL の本文上限。軽量宣言的 JSON なので 256 KiB あれば十分。
JSON_BODY_MAX_BYTES = 256 * 1024
# xangi-report が受け付ける HTML 本文の上限（xs-xangi-report 規約: 2 MiB）。
REPORT_HTML_MAX_BYTES = 2 * 1024 * 1024
# xangi ローカルツールサーバー呼び出しのタイムアウト（秒）。
TOOL_SERVER_TIMEOUT_SEC = 15


def _resolve_tool_server_url(workspace: Path) -> str | None:
    """xangi 本体のローカルツールサーバー URL を解決する。

    Managed Extension 起動時は環境変数 XANGI_TOOL_SERVER が渡される。
    未設定時は <workspace>/.xangi/tool-server-port のポート番号から組み立てる。
    """
    env_url = os.environ.get("XANGI_TOOL_SERVER", "").strip()
    if env_url:
        return env_url.rstrip("/")
    port_file = workspace / ".xangi" / "tool-server-port"
    if port_file.is_file():
        port_raw = port_file.read_text(encoding="utf-8").strip()
        if port_raw.isdigit():
            return f"http://127.0.0.1:{port_raw}"
    return None


def call_xangi_tool(workspace: Path, command: str, flags: dict[str, Any]) -> str:
    """xangi 本体のローカルツールサーバー（POST /api/execute）を呼び出す。

    Send to Bot（trigger）や xangi-report への昇格（extension_request）で使う。
    認証トークンを拡張側へ持ち出さず、xangi 本体の認可・秘密情報マスクを通すため。
    """
    base_url = _resolve_tool_server_url(workspace)
    if not base_url:
        raise VizStorageError(
            "xangi のツールサーバーに接続できません（XANGI_TOOL_SERVER が未設定です）",
            503,
        )
    payload = json.dumps({"command": command, "flags": flags}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/execute",
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TOOL_SERVER_TIMEOUT_SEC) as resp:
            decoded = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        try:
            err_msg = json.loads(detail).get("error", detail)
        except json.JSONDecodeError:
            err_msg = detail
        raise VizStorageError(f"xangi ツール実行に失敗しました ({err.code}): {err_msg}", 502) from err
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as err:
        raise VizStorageError(f"xangi ツールサーバー通信エラー: {err}", 502) from err

    if not isinstance(decoded, dict) or not decoded.get("ok"):
        raise VizStorageError(
            f"xangi ツール実行が拒否されました: {decoded.get('error') if isinstance(decoded, dict) else decoded}",
            502,
        )
    return str(decoded.get("result", ""))


def build_view_url(widget_id: str, host_url: str | None) -> str:
    """Discord 等からブラウザで開く閲覧 URL を組み立てる。

    xangi 本体の proxy ではサブパス付き中継が /api/extensions/<id>/service/... 配下になるため、
    service 経由のパスを返す。XANGI_EXTENSION_HOST_URL がある場合は完全 URL を返す。
    """
    relative = f"/api/extensions/{EXTENSION_ID}/service/ui/v/{widget_id}"
    if host_url and host_url.strip():
        return host_url.strip().rstrip("/") + relative
    return relative


def handle_api_request(
    storage: VizStorage,
    method: str,
    path: str,
    query: dict[str, list[str]],
    body: dict[str, Any],
    host_url: str | None,
    tool_executor: Callable[[str, dict[str, Any]], str] | None = None,
) -> tuple[int, str, bytes]:
    """認証済みリクエストを処理し、(HTTP status, Content-Type, body bytes) を返す。"""
    def run_tool(command: str, flags: dict[str, Any]) -> str:
        if tool_executor is not None:
            return tool_executor(command, flags)
        return call_xangi_tool(storage.workspace_path, command, flags)

    def json_resp(status: int, payload: dict[str, Any]) -> tuple[int, str, bytes]:
        return status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def html_resp(status: int, text: str) -> tuple[int, str, bytes]:
        return status, "text/html; charset=utf-8", text.encode("utf-8")

    def single(key: str, default: str = "") -> str:
        return query.get(key, [default])[0]

    # /ui/api/... はダッシュボード UI からの同一相対パス操作用エイリアス。
    normalized_path = path
    if normalized_path.startswith("/ui/api/"):
        normalized_path = "/api/" + normalized_path[len("/ui/api/"):]

    try:
        # 1. ヘルスチェック
        if method == "GET" and normalized_path == "/health":
            return json_resp(200, {
                "ok": True,
                "ready": True,
                "id": EXTENSION_ID,
                "version": VERSION,
                "templates": [t["type"] for t in list_template_summaries()],
            })

        # 2. UI 画面（一覧・個別図の閲覧）
        if method == "GET" and path in ("/ui", "/ui/"):
            widgets = storage.list_widgets(limit=30)
            modes = storage.list_modes()
            return html_resp(200, render_dashboard_html(widgets, modes))

        if method == "GET" and path.startswith("/ui/v/"):
            widget_id = urllib.parse.unquote(path[len("/ui/v/"):]).strip("/")
            record = storage.get_widget(widget_id)
            if record is None:
                return html_resp(404, "<!doctype html><meta charset='utf-8'><p>指定された図が見つかりません。</p>")
            ver_raw = single("v", "")
            req_ver: int | None = int(ver_raw) if ver_raw.isdigit() else None
            html_content = storage.get_widget_html(widget_id, version=req_ver)
            if html_content is None:
                return html_resp(404, "<!doctype html><meta charset='utf-8'><p>指定された版の図が見つかりません。</p>")
            active_ver = req_ver if req_ver is not None else int(record.get("version", 1))
            return html_resp(200, inject_viewer_toolbar(html_content, record, active_ver))

        # 3. ON / OFF モード管理
        if normalized_path == "/api/mode":
            if method == "GET":
                scope = single("scope", "")
                if scope:
                    return json_resp(200, storage.get_mode(scope))
                return json_resp(200, {
                    "global": storage.get_mode("global"),
                    "modes": storage.list_modes(),
                })
            if method in ("PUT", "POST"):
                if "enabled" not in body or not isinstance(body["enabled"], bool):
                    raise VizStorageError("'enabled' は boolean（true/false）で指定してください", 400)
                scope = body.get("scope")
                if scope is not None and not isinstance(scope, str):
                    raise VizStorageError("'scope' は文字列で指定してください", 400)
                label = body.get("label")
                if label is not None and not isinstance(label, str):
                    raise VizStorageError("'label' は文字列で指定してください", 400)
                return json_resp(200, storage.set_mode(scope, body["enabled"], label))
            if method == "DELETE":
                scope = single("scope", "") or body.get("scope")
                if not isinstance(scope, str) or not scope:
                    raise VizStorageError("削除する 'scope' を指定してください", 400)
                if not storage.delete_mode(scope):
                    return json_resp(404, {"error": "そのスコープの設定はありません"})
                return json_resp(200, {"deleted": True, "scope": scope})

        # 管理画面からのスコープ削除（DELETE を通さない proxy 環境向けに POST でも受ける）
        if normalized_path == "/api/mode/delete" and method == "POST":
            scope = body.get("scope")
            if not isinstance(scope, str) or not scope:
                raise VizStorageError("削除する 'scope' を指定してください", 400)
            if not storage.delete_mode(scope):
                return json_resp(404, {"error": "そのスコープの設定はありません"})
            return json_resp(200, {"deleted": True, "scope": scope})

        # 4. テンプレート一覧・オンデマンドスキーマ取得
        if method == "GET" and normalized_path == "/api/templates":
            return json_resp(200, {"templates": list_template_summaries()})

        if method == "GET" and normalized_path.startswith("/api/templates/") and normalized_path.endswith("/schema"):
            template_type = normalized_path[len("/api/templates/") : -len("/schema")].strip("/")
            schema = get_template_schema(template_type)
            if schema is None:
                return json_resp(404, {"error": f"テンプレート '{template_type}' は存在しません"})
            return json_resp(200, schema)

        # 5. ウィジェット生成・一覧・個別操作
        if normalized_path == "/api/widgets":
            if method == "GET":
                limit_str = single("limit", "20")
                limit = int(limit_str) if limit_str.isdigit() else 20
                scope = single("scope", "") or None
                items = storage.list_widgets(limit=limit, scope=scope)
                for item in items:
                    item["viewUrl"] = build_view_url(item["id"], host_url)
                return json_resp(200, {"widgets": items})

            if method == "POST":
                # spec フィールドで包まれていても、ルート直下に仕様が置かれていても受け付ける。
                raw_spec = body.get("spec") if isinstance(body.get("spec"), dict) else body
                spec = validate_spec(raw_spec)
                # explainer の画像（ローカルパス）を HTML に埋め込む。読めるのはワークスペースと /tmp だけ。
                spec = embed_images(spec, [storage.workspace_path, Path("/tmp")])
                # force=true はユーザーが明示的に図を求めた時だけ。自動生成では価値判定を通す。
                if not bool(body.get("force", False)):
                    reasons = assess_value(spec)
                    if reasons:
                        raise LowValueError(reasons)
                html_content = render_widget_html(spec)
                scope = body.get("scope") if isinstance(body.get("scope"), str) else None
                pinned = bool(body.get("pinned", False))
                record = storage.save_widget(
                    widget_type=spec["type"],
                    title=spec["title"],
                    summary=spec["summary"],
                    spec=spec,
                    html_content=html_content,
                    scope=scope,
                    pinned=pinned,
                )
                view_url = build_view_url(record["id"], host_url)
                return json_resp(201, {
                    "id": record["id"],
                    "version": record["version"],
                    "type": record["type"],
                    "title": record["title"],
                    "summary": record["summary"],
                    "htmlPath": record["htmlPath"],
                    "mediaDirective": f"MEDIA:{record['htmlPath']}",
                    "viewUrl": view_url,
                    "htmlBytes": record["htmlBytes"],
                    "createdAt": record["createdAt"],
                    "pinned": record["pinned"],
                })

        if normalized_path.startswith("/api/widgets/"):
            rest = normalized_path[len("/api/widgets/"):].strip("/")
            parts = rest.split("/")
            widget_id = urllib.parse.unquote(parts[0])

            if len(parts) == 1 and method == "GET":
                record = storage.get_widget(widget_id)
                if record is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                return json_resp(200, {**record, "viewUrl": build_view_url(widget_id, host_url)})

            # 既存ウィジェットの版更新（v2, v3...）。PUT と POST /versions の両方で受ける。
            if (len(parts) == 1 and method == "PUT") or (len(parts) == 2 and parts[1] == "versions" and method == "POST"):
                raw_spec = body.get("spec") if isinstance(body.get("spec"), dict) else None
                if raw_spec is None:
                    raise VizStorageError("更新時は 'spec' オブジェクトを指定してください", 400)
                if_version_raw = body.get("if_version", body.get("ifVersion"))
                if_version: int | None = None
                if if_version_raw is not None:
                    if not isinstance(if_version_raw, int) or isinstance(if_version_raw, bool) or if_version_raw < 1:
                        raise VizStorageError("'if_version' は 1 以上の整数で指定してください", 400)
                    if_version = if_version_raw
                change_note = body.get("changeNote", "")
                if not isinstance(change_note, str):
                    change_note = ""
                spec = validate_spec(raw_spec)
                spec = embed_images(spec, [storage.workspace_path, Path("/tmp")])
                # 既存図の修正依頼では既定で価値判定を緩める（force=false の明示時のみ再判定）。
                if body.get("force") is False:
                    reasons = assess_value(spec)
                    if reasons:
                        raise LowValueError(reasons)
                html_content = render_widget_html(spec)
                updated = storage.update_widget(
                    widget_id,
                    widget_type=spec["type"],
                    title=spec["title"],
                    summary=spec["summary"],
                    spec=spec,
                    html_content=html_content,
                    if_version=if_version,
                    change_note=change_note,
                )
                if updated is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                view_url = build_view_url(widget_id, host_url)
                return json_resp(200, {
                    "id": updated["id"],
                    "version": updated["version"],
                    "type": updated["type"],
                    "title": updated["title"],
                    "summary": updated["summary"],
                    "htmlPath": updated["htmlPath"],
                    "mediaDirective": f"MEDIA:{updated['htmlPath']}",
                    "viewUrl": view_url,
                    "htmlBytes": updated["htmlBytes"],
                    "updatedAt": updated["updatedAt"],
                    "pinned": updated["pinned"],
                })

            if len(parts) == 2 and parts[1] == "versions" and method == "GET":
                versions = storage.list_widget_versions(widget_id)
                if versions is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                return json_resp(200, {"id": widget_id, "versions": versions})

            if len(parts) == 2 and parts[1] == "feedback" and method == "POST":
                record = storage.get_widget(widget_id)
                if record is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                comment = body.get("comment")
                if not isinstance(comment, str) or not comment.strip():
                    raise VizStorageError("'comment' は空でない文字列で指定してください", 400)
                comment_clean = comment.strip()[:1000]
                channel = body.get("channel") if isinstance(body.get("channel"), str) and body["channel"].strip() else str(record.get("scope", ""))
                if not channel or channel == "global":
                    raise VizStorageError("送信先チャンネルが特定できません（チャットから作成した図で実行してください）", 400)
                ver = body.get("version")
                active_ver = ver if isinstance(ver, int) and not isinstance(ver, bool) and ver >= 1 else int(record.get("version", 1))
                state_raw = body.get("state")
                state_lines = []
                if isinstance(state_raw, dict):
                    for k, v in list(state_raw.items())[:30]:
                        state_lines.append(f"- {k}: {v}")
                state_block = "\n".join(state_lines) if state_lines else "（変更なし）"
                message = (
                    f"[xangi-viz からの修正依頼]\n"
                    f"対象の図: {record.get('title', widget_id)} (id: {widget_id}, 現在の版: v{active_ver})\n"
                    f"閲覧URL: {build_view_url(widget_id, host_url)}\n"
                    f"ユーザーのコメント: {comment_clean}\n"
                    f"操作中の現在値:\n{state_block}\n\n"
                    f"この依頼を反映して `PUT /api/widgets/{widget_id}` に `if_version: {active_ver}` と "
                    f"`changeNote` を付けて新バージョンへ更新し、変更点と閲覧URLを返答してください。"
                )
                trigger_result = run_tool(
                    "trigger",
                    {
                        "channel": channel,
                        "source": f"xangi-viz:{widget_id}:v{active_ver}",
                        "message": message,
                    },
                )
                return json_resp(200, {
                    "ok": True,
                    "id": widget_id,
                    "version": active_ver,
                    "channel": channel,
                    "triggerResult": trigger_result,
                })

            if len(parts) == 2 and parts[1] == "promote" and method == "POST":
                record = storage.get_widget(widget_id)
                if record is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                ver = body.get("version")
                target_ver = ver if isinstance(ver, int) and not isinstance(ver, bool) and ver >= 1 else int(record.get("version", 1))
                html_content = storage.get_widget_html(widget_id, version=target_ver)
                if html_content is None:
                    return json_resp(404, {"error": f"指定された版 v{target_ver} の HTML が見つかりません"})
                if len(html_content.encode("utf-8")) > REPORT_HTML_MAX_BYTES:
                    raise VizStorageError("HTML サイズが xangi-report の上限（2 MiB）を超えています", 400)
                report_title = body.get("title") if isinstance(body.get("title"), str) and body["title"].strip() else str(record.get("title", widget_id))
                report_payload: dict[str, Any] = {
                    "title": report_title.strip()[:200],
                    "sourceNotes": f"xangi-viz ({widget_id} v{target_ver}) から昇格保存",
                    "content": html_content,
                }
                if isinstance(body.get("project"), str) and body["project"].strip():
                    report_payload["project"] = body["project"].strip()[:100]
                raw_result = run_tool(
                    "extension_request",
                    {
                        "id": "xangi-report",
                        "capability": "xangi-report.manage",
                        "path": "/api/reports",
                        "method": "POST",
                        "body-json": json.dumps(report_payload, ensure_ascii=False),
                    },
                )
                report_id = ""
                revision: int | None = None
                try:
                    parsed_res = json.loads(raw_result)
                    if isinstance(parsed_res, dict):
                        report_obj = parsed_res.get("report") if isinstance(parsed_res.get("report"), dict) else parsed_res
                        report_id = str(report_obj.get("id", ""))
                        rev_raw = report_obj.get("revision")
                        if isinstance(rev_raw, int):
                            revision = rev_raw
                except json.JSONDecodeError:
                    pass
                promo = storage.record_promotion(
                    widget_id,
                    report_id=report_id,
                    version=target_ver,
                    revision=revision,
                )
                return json_resp(200, {
                    "ok": True,
                    "id": widget_id,
                    "version": target_ver,
                    "reportId": report_id,
                    "revision": revision,
                    "promotedReport": promo,
                    "rawResult": raw_result,
                })

            if len(parts) == 1 and method == "DELETE":
                deleted = storage.delete_widget(widget_id)
                if not deleted:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                return json_resp(200, {"deleted": True, "id": widget_id})

            if len(parts) == 2 and parts[1] == "delete" and method == "POST":
                deleted = storage.delete_widget(widget_id)
                if not deleted:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                return json_resp(200, {"deleted": True, "id": widget_id})

            if len(parts) == 2 and parts[1] == "pin" and method == "POST":
                pinned = bool(body.get("pinned", True))
                updated = storage.set_pinned(widget_id, pinned)
                if updated is None:
                    return json_resp(404, {"error": "ウィジェットが見つかりません"})
                return json_resp(200, {"id": widget_id, "pinned": updated["pinned"]})

        return json_resp(404, {"error": f"Not found: {method} {path}"})
    except LowValueError as err:
        # 422 + code で「入力は正しいが図にしない」ことを AI 側に区別させ、テキスト回答へ切り替えさせる。
        return json_resp(422, {
            "error": str(err),
            "code": "low_value",
            "reasons": err.reasons,
            "hint": "図は出さず、文章・箇条書き・Markdown 表で答えてください。ユーザーが明示的に図を求めた場合だけ force=true で再送できます。",
        })
    except TemplateValidationError as err:
        return json_resp(400, {"error": str(err)})
    except VizStorageError as err:
        return json_resp(err.status_code, {"error": str(err)})
    except Exception as err:  # noqa: BLE001
        return json_resp(500, {"error": f"内部エラー: {err}"})


def create_server(workspace: Path, auth_token: str, host_url: str | None) -> ThreadingHTTPServer:
    """127.0.0.1 の自動割当ポートで待ち受ける HTTP サーバーを構築する。"""
    storage = VizStorage(workspace)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # 診断ログは stderr へ出力し、stdout は readiness JSON 専用に保つ。
            sys.stderr.write(f"[xangi-viz] {self.address_string()} - {format % args}\n")

        def _authorized(self) -> bool:
            if not auth_token:
                return True
            header = self.headers.get("Authorization", "")
            expected = f"Bearer {auth_token}"
            return hmac.compare_digest(header, expected)

        def _dispatch(self, method: str) -> None:
            if not self._authorized():
                payload = json.dumps({"error": "unauthorized"}).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            body: dict[str, Any] = {}
            if method in ("POST", "PUT", "PATCH"):
                length_raw = self.headers.get("Content-Length", "0")
                length = int(length_raw) if length_raw.isdigit() else 0
                if length > JSON_BODY_MAX_BYTES:
                    payload = json.dumps({"error": "request body too large"}).encode("utf-8")
                    self.send_response(413)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if length > 0:
                    raw = self.rfile.read(length)
                    try:
                        decoded = json.loads(raw.decode("utf-8"))
                        body = decoded if isinstance(decoded, dict) else {}
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        payload = json.dumps({"error": "invalid JSON body"}).encode("utf-8")
                        self.send_response(400)
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return

            status, content_type, payload = handle_api_request(
                storage, method, parsed.path, query, body, host_url
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_PUT(self) -> None:
            self._dispatch("PUT")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def _watch_stdin(shutdown_event: threading.Event, server: ThreadingHTTPServer) -> None:
    """親プロセス終了（stdin EOF）を検知してサーバーを停止する。"""
    try:
        while not shutdown_event.is_set():
            chunk = sys.stdin.buffer.read(1)
            if not chunk:
                break
    except OSError:
        pass
    finally:
        shutdown_event.set()
        server.shutdown()


def serve(workspace: Path) -> int:
    """Managed Extension サーバーを起動し、readiness JSON を出力して待機する。"""
    auth_token = os.environ.get("XANGI_EXTENSION_AUTH_TOKEN", "")
    host_url = os.environ.get("XANGI_EXTENSION_HOST_URL", "")
    server = create_server(workspace, auth_token, host_url or None)
    port = server.server_address[1]
    shutdown_event = threading.Event()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        shutdown_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    threading.Thread(target=_watch_stdin, args=(shutdown_event, server), daemon=True).start()

    ready_event = {
        "schemaVersion": 2,
        "event": "ready",
        "id": EXTENSION_ID,
        "workspace": str(workspace.resolve()),
        "baseUrl": f"http://127.0.0.1:{port}",
    }
    sys.stdout.write(json.dumps(ready_event, ensure_ascii=False) + "\n")
    sys.stdout.flush()

    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="xangi-viz managed HTTP extension")
    sub = parser.add_subparsers(dest="command", required=True)
    serve_parser = sub.add_parser("serve", help="Start the managed HTTP server")
    serve_parser.add_argument("--workspace", required=True, help="Workspace absolute path")
    args = parser.parse_args(argv)

    if args.command == "serve":
        return serve(Path(args.workspace))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
