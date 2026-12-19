"""xangi-viz のワークスペース単位ストレージ管理。

xangi-viz サーバー（server/runtime.py）から呼ばれ、以下をワークスペース内の
永続ディレクトリ（<workspace>/.xangi/extensions/data/xangi-viz/）に保存・管理する。
- スコープごとの ON/OFF モード設定（modes.json）
- 生成済みウィジェットのメタデータ一覧（widgets.json）
- 単一完結 HTML ファイル本体（widgets/<id>.html）

Web Chat の HTML Artifact（MEDIA:/abs/path/...）はワークスペース配下の実ファイルを
直接プレビューするため、HTML 本体はワークスペース配下へ保存する。
リポジトリの更新で消えないよう、ソースコード外に分離している。
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

# 会話中の使い捨て図が増え続けないよう、ピン留めされていない図は 30 日で自動削除する。
DEFAULT_TTL_DAYS = 30
SECONDS_PER_DAY = 86_400
# 1 ワークスペースあたりの最大保持件数（ピン留め含む）。暴走時のディスク圧迫を防ぐ。
MAX_WIDGETS_STORED = 500


class VizStorageError(Exception):
    """ストレージ操作や入力検証のエラー。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class VizStorage:
    """モード設定と生成済みウィジェット HTML の永続管理クラス。

    同一プロセス内の複数 HTTP スレッドから同時に呼ばれるため、
    ファイル読み書きはすべてインスタンス内の Lock で直列化する。
    """

    def __init__(self, workspace_path: Path, ttl_days: int = DEFAULT_TTL_DAYS) -> None:
        """ストレージを初期化する。

        Args:
            workspace_path: xangi 本体が渡すワークスペースの絶対パス。
            ttl_days: ピン留めされていないウィジェットを保持する日数。
        """
        self.workspace_path = workspace_path.resolve()
        self.base_dir = self.workspace_path / ".xangi" / "extensions" / "data" / "xangi-viz"
        self.widgets_dir = self.base_dir / "widgets"
        self.modes_path = self.base_dir / "modes.json"
        self.widgets_index_path = self.base_dir / "widgets.json"
        self.ttl_days = max(1, ttl_days)
        self._lock = threading.Lock()
        self.widgets_dir.mkdir(parents=True, exist_ok=True)

    def _read_json(self, path: Path, default: Any) -> Any:
        """JSON ファイルを読み込む。存在しない場合は default を返す。"""
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def _write_json_atomic(self, path: Path, payload: Any) -> None:
        """一時ファイル経由で JSON を原子的に書き込む（途中クラッシュによる破損を防ぐ）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp_path, path)

    def _normalize_scope(self, scope: str | None) -> str:
        """スコープ識別子（チャンネルID・セッションID・global等）を正規化する。"""
        cleaned = (scope or "global").strip()
        if not cleaned:
            return "global"
        if len(cleaned) > 128:
            raise VizStorageError("scope は 128 文字以内で指定してください", 400)
        return cleaned

    def get_mode(self, scope: str | None = None) -> dict[str, Any]:
        """指定スコープの ON/OFF 状態を取得する。

        未登録スコープは既定で enabled=False を返す（OFF 時ゼロトークン運用のため）。
        """
        scope_key = self._normalize_scope(scope)
        with self._lock:
            modes = self._read_json(self.modes_path, {})
            entry = modes.get(scope_key)
            if not isinstance(entry, dict):
                return {
                    "scope": scope_key,
                    "enabled": False,
                    "updatedAt": None,
                }
            return {
                "scope": scope_key,
                "enabled": bool(entry.get("enabled", False)),
                "label": str(entry.get("label", "")),
                "updatedAt": entry.get("updatedAt"),
            }

    def list_modes(self) -> list[dict[str, Any]]:
        """保存されている全スコープの ON/OFF 状態一覧を返す。"""
        with self._lock:
            modes = self._read_json(self.modes_path, {})
            result: list[dict[str, Any]] = []
            for scope_key, entry in sorted(modes.items()):
                if isinstance(entry, dict):
                    result.append(
                        {
                            "scope": scope_key,
                            "enabled": bool(entry.get("enabled", False)),
                            "label": str(entry.get("label", "")),
                            "updatedAt": entry.get("updatedAt"),
                        }
                    )
            return result

    def set_mode(self, scope: str | None, enabled: bool, label: str | None = None) -> dict[str, Any]:
        """指定スコープの ON/OFF 状態を更新する。

        label は画面表示用の名前（例: "Discord #general"）。チャンネル ID だけでは
        どの会話か分からないため、ON/OFF を切り替える AI が分かる範囲で渡す。
        None の場合は既存の名前を保つ。
        """
        scope_key = self._normalize_scope(scope)
        updated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._lock:
            modes = self._read_json(self.modes_path, {})
            if not isinstance(modes, dict):
                modes = {}
            previous = modes.get(scope_key) if isinstance(modes.get(scope_key), dict) else {}
            new_label = previous.get("label", "") if label is None else label.strip()[:80]
            modes[scope_key] = {"enabled": bool(enabled), "updatedAt": updated_at}
            if new_label:
                modes[scope_key]["label"] = new_label
            self._write_json_atomic(self.modes_path, modes)
            return {
                "scope": scope_key,
                "enabled": bool(enabled),
                "label": new_label,
                "updatedAt": updated_at,
            }

    def delete_mode(self, scope: str | None) -> bool:
        """スコープ設定を消す（以後は既定の OFF 扱い）。存在しなければ False。"""
        scope_key = self._normalize_scope(scope)
        with self._lock:
            modes = self._read_json(self.modes_path, {})
            if not isinstance(modes, dict) or scope_key not in modes:
                return False
            del modes[scope_key]
            self._write_json_atomic(self.modes_path, modes)
            return True

    def _unlink_widget_files(self, widget_id: str) -> None:
        """ウィジェットの最新版 HTML と全バージョン履歴 HTML を削除する。"""
        if not self._is_valid_widget_id(widget_id):
            return
        targets = [self.widgets_dir / f"{widget_id}.html", *self.widgets_dir.glob(f"{widget_id}.v*.html")]
        for path in targets:
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass

    def _cleanup_expired_locked(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """TTL を過ぎた未ピン留めウィジェットを削除する（ロック取得済み前提）。"""
        now_ts = time.time()
        ttl_seconds = self.ttl_days * SECONDS_PER_DAY
        kept: list[dict[str, Any]] = []
        for item in items:
            created_ts = float(item.get("createdTs", 0))
            pinned = bool(item.get("pinned", False))
            expired = (not pinned) and created_ts > 0 and (now_ts - created_ts > ttl_seconds)
            if expired:
                self._unlink_widget_files(str(item.get("id", "")))
                continue
            kept.append(item)
        return kept

    def _write_html_atomic(self, html_path: Path, html_content: str) -> None:
        """HTML ファイルを一時ファイル経由で原子的に書き出す。"""
        temp_html = html_path.with_suffix(".html.tmp")
        temp_html.write_text(html_content, encoding="utf-8")
        os.replace(temp_html, html_path)

    def _version_html_path(self, widget_id: str, version: int) -> Path:
        """指定バージョン番号の HTML スナップショットパスを返す。"""
        return self.widgets_dir / f"{widget_id}.v{version}.html"

    def save_widget(
        self,
        *,
        widget_type: str,
        title: str,
        summary: str,
        spec: dict[str, Any],
        html_content: str,
        scope: str | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        """生成済みウィジェットの HTML とメタデータを保存する。

        Args:
            widget_type: テンプレート種別（例: function_slider）。
            title: 図のタイトル。
            summary: チャット要約用の短い説明。
            spec: 検証済みの宣言的 JSON 仕様。
            html_content: 単一完結 HTML 文字列。
            scope: 生成元のチャンネル／セッション識別子。
            pinned: True の場合は TTL 自動削除の対象外にする。

        Returns:
            保存されたウィジェットのメタデータ dict（htmlPath を含む）。
        """
        scope_key = self._normalize_scope(scope)
        now_ts = time.time()
        created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts))
        date_prefix = time.strftime("%Y%m%d", time.gmtime(now_ts))
        widget_id = f"viz-{date_prefix}-{secrets.token_hex(4)}"
        html_path = self.widgets_dir / f"{widget_id}.html"

        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                items = []
            items = self._cleanup_expired_locked(items)

            # HTML 本体を原子的に書き出す（最新版と v1 スナップショットの両方）。
            v1_path = self._version_html_path(widget_id, 1)
            self._write_html_atomic(html_path, html_content)
            self._write_html_atomic(v1_path, html_content)
            html_bytes = len(html_content.encode("utf-8"))

            v1_entry = {
                "version": 1,
                "createdAt": created_at,
                "changeNote": "",
                "type": widget_type,
                "title": title,
                "summary": summary,
                "htmlPath": str(v1_path),
                "htmlBytes": html_bytes,
                "spec": spec,
            }
            record = {
                "id": widget_id,
                "type": widget_type,
                "title": title,
                "summary": summary,
                "scope": scope_key,
                "pinned": bool(pinned),
                "version": 1,
                "createdAt": created_at,
                "updatedAt": created_at,
                "createdTs": now_ts,
                "htmlPath": str(html_path),
                "htmlBytes": html_bytes,
                "spec": spec,
                "versions": [v1_entry],
            }
            items.insert(0, record)

            # 上限を超えた場合、未ピン留めの古い項目から削除する。
            if len(items) > MAX_WIDGETS_STORED:
                overflow_removed = 0
                trimmed: list[dict[str, Any]] = []
                for item in reversed(items):
                    if len(items) - overflow_removed > MAX_WIDGETS_STORED and not item.get("pinned"):
                        self._unlink_widget_files(str(item.get("id", "")))
                        overflow_removed += 1
                        continue
                    trimmed.append(item)
                items = list(reversed(trimmed))

            self._write_json_atomic(self.widgets_index_path, items)
            return record

    def update_widget(
        self,
        widget_id: str,
        *,
        widget_type: str,
        title: str,
        summary: str,
        spec: dict[str, Any],
        html_content: str,
        if_version: int | None = None,
        change_note: str = "",
    ) -> dict[str, Any] | None:
        """既存ウィジェットに新しいバージョン（v2, v3...）を追記して更新する。

        if_version が指定されていて現在の版と一致しない場合は 409 を送出し、
        他の変更を黙って上書きしない（楽観ロック）。
        """
        if not self._is_valid_widget_id(widget_id):
            return None
        now_ts = time.time()
        updated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts))
        html_path = self.widgets_dir / f"{widget_id}.html"
        html_bytes = len(html_content.encode("utf-8"))

        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return None
            target: dict[str, Any] | None = None
            for item in items:
                if item.get("id") == widget_id:
                    target = item
                    break
            if target is None:
                return None

            current_version = int(target.get("version", 1))
            if if_version is not None and int(if_version) != current_version:
                raise VizStorageError(
                    f"バージョンが競合しています（指定: v{if_version}, 現在: v{current_version}）。最新版を取得してやり直してください",
                    409,
                )

            # 旧形式レコード（versions 未保持）は v1 を履歴に退避してから追記する。
            versions = target.get("versions")
            if not isinstance(versions, list) or not versions:
                v1_path = self._version_html_path(widget_id, 1)
                if html_path.exists() and not v1_path.exists():
                    self._write_html_atomic(v1_path, html_path.read_text(encoding="utf-8"))
                versions = [{
                    "version": 1,
                    "createdAt": target.get("createdAt", updated_at),
                    "changeNote": "",
                    "type": target.get("type", widget_type),
                    "title": target.get("title", title),
                    "summary": target.get("summary", summary),
                    "htmlPath": str(v1_path),
                    "htmlBytes": int(target.get("htmlBytes", 0)),
                    "spec": target.get("spec", {}),
                }]

            next_version = current_version + 1
            next_v_path = self._version_html_path(widget_id, next_version)
            self._write_html_atomic(html_path, html_content)
            self._write_html_atomic(next_v_path, html_content)

            versions.append({
                "version": next_version,
                "createdAt": updated_at,
                "changeNote": change_note.strip()[:200],
                "type": widget_type,
                "title": title,
                "summary": summary,
                "htmlPath": str(next_v_path),
                "htmlBytes": html_bytes,
                "spec": spec,
            })
            target.update({
                "type": widget_type,
                "title": title,
                "summary": summary,
                "version": next_version,
                "updatedAt": updated_at,
                "htmlPath": str(html_path),
                "htmlBytes": html_bytes,
                "spec": spec,
                "versions": versions,
            })
            self._write_json_atomic(self.widgets_index_path, items)
            return target

    def list_widget_versions(self, widget_id: str) -> list[dict[str, Any]] | None:
        """ウィジェットの版履歴サマリー一覧を返す（spec 本文は除く）。"""
        record = self.get_widget(widget_id)
        if record is None:
            return None
        versions = record.get("versions")
        if not isinstance(versions, list) or not versions:
            return [{
                "version": int(record.get("version", 1)),
                "createdAt": record.get("createdAt"),
                "changeNote": "",
                "type": record.get("type"),
                "title": record.get("title"),
                "summary": record.get("summary"),
                "htmlBytes": record.get("htmlBytes", 0),
            }]
        return [
            {k: v for k, v in entry.items() if k != "spec"}
            for entry in versions
            if isinstance(entry, dict)
        ]

    def record_promotion(
        self,
        widget_id: str,
        *,
        report_id: str,
        version: int,
        revision: int | None = None,
    ) -> dict[str, Any] | None:
        """xangi-report へ昇格保存した記録をメタデータに残す。"""
        if not self._is_valid_widget_id(widget_id):
            return None
        promoted_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return None
            for item in items:
                if item.get("id") == widget_id:
                    item["promotedReport"] = {
                        "reportId": report_id,
                        "version": int(version),
                        "revision": revision,
                        "promotedAt": promoted_at,
                    }
                    self._write_json_atomic(self.widgets_index_path, items)
                    return item["promotedReport"]
            return None

    def list_widgets(self, limit: int = 30, scope: str | None = None) -> list[dict[str, Any]]:
        """保存済みウィジェットの一覧を新しい順で返す（spec 本文は省いて軽量化）。"""
        capped_limit = max(1, min(limit, 200))
        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return []
            cleaned = self._cleanup_expired_locked(items)
            if len(cleaned) != len(items):
                self._write_json_atomic(self.widgets_index_path, cleaned)
            filtered = cleaned
            if scope:
                scope_key = self._normalize_scope(scope)
                filtered = [item for item in cleaned if item.get("scope") == scope_key]
            return [
                {k: v for k, v in item.items() if k not in ("spec", "versions")}
                for item in filtered[:capped_limit]
            ]

    def get_widget(self, widget_id: str) -> dict[str, Any] | None:
        """ID 指定でウィジェットのメタデータを取得する。見つからなければ None。"""
        if not self._is_valid_widget_id(widget_id):
            return None
        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return None
            for item in items:
                if item.get("id") == widget_id:
                    return item
            return None

    def get_widget_html(self, widget_id: str, version: int | None = None) -> str | None:
        """ID 指定（および任意のバージョン番号指定）でウィジェットの HTML 本文を読み込む。"""
        if not self._is_valid_widget_id(widget_id):
            return None
        if version is not None:
            if version < 1:
                return None
            v_path = self._version_html_path(widget_id, version)
            if v_path.exists():
                try:
                    return v_path.read_text(encoding="utf-8")
                except OSError:
                    return None
            # 旧レコードで v1 が未コピーの場合は現行ファイルを v1 として返す。
            record = self.get_widget(widget_id)
            if record is not None and version == int(record.get("version", 1)):
                html_path = self.widgets_dir / f"{widget_id}.html"
                if html_path.exists():
                    try:
                        return html_path.read_text(encoding="utf-8")
                    except OSError:
                        return None
            return None
        html_path = self.widgets_dir / f"{widget_id}.html"
        if not html_path.exists():
            return None
        try:
            return html_path.read_text(encoding="utf-8")
        except OSError:
            return None

    def set_pinned(self, widget_id: str, pinned: bool) -> dict[str, Any] | None:
        """ウィジェットのピン留め状態を切り替える。"""
        if not self._is_valid_widget_id(widget_id):
            return None
        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return None
            updated_record: dict[str, Any] | None = None
            for item in items:
                if item.get("id") == widget_id:
                    item["pinned"] = bool(pinned)
                    updated_record = item
                    break
            if updated_record is not None:
                self._write_json_atomic(self.widgets_index_path, items)
            return updated_record

    def delete_widget(self, widget_id: str) -> bool:
        """ウィジェットのメタデータと HTML ファイルを削除する。"""
        if not self._is_valid_widget_id(widget_id):
            return False
        with self._lock:
            items = self._read_json(self.widgets_index_path, [])
            if not isinstance(items, list):
                return False
            new_items = [item for item in items if item.get("id") != widget_id]
            if len(new_items) == len(items):
                return False
            self._unlink_widget_files(widget_id)
            self._write_json_atomic(self.widgets_index_path, new_items)
            return True

    @staticmethod
    def _is_valid_widget_id(widget_id: str) -> bool:
        """パストラバーサルを防ぐため、生成規則に一致する ID のみ許可する。"""
        if not widget_id or len(widget_id) > 64:
            return False
        return all(ch.isalnum() or ch in ("-", "_") for ch in widget_id)
