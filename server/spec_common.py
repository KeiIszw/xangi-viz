"""xangi-viz のテンプレート検証で共有するエラー型と入力ヘルパー。

templates.py（既存 4 種）と templates_extra.py（追加テンプレート）の両方から使うため、
循環 import を避けてこのモジュールに切り出している。
"""

from __future__ import annotations

from typing import Any


class TemplateValidationError(Exception):
    """テンプレート仕様（JSON DSL）の検証エラー。"""


class LowValueError(TemplateValidationError):
    """図にする価値が低い仕様（テキストや表で足りる）を自動生成から外すためのエラー。

    ChatGPT の Intelligent UI と同じく「図が答えを実質的に良くする時だけ出す」方針を、
    スキル文面だけでなくサーバー側でも機械的に担保する。ユーザーが明示的に図を求めた時は
    呼び出し側が force=true を付けてこの判定を飛ばす。
    """

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("図にする価値が低いため生成しませんでした: " + " / ".join(reasons))
        self.reasons = reasons


def _require_str(obj: dict[str, Any], key: str, default: str = "", required: bool = False) -> str:
    value = obj.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise TemplateValidationError(f"'{key}' は文字列で指定してください")
    cleaned = value.strip()
    if required and not cleaned:
        raise TemplateValidationError(f"'{key}' は必須です")
    return cleaned


def _require_number(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TemplateValidationError(f"'{field_name}' は数値で指定してください")
    return float(value)
