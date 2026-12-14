# xangi-viz セットアップ

## 前提

- Python 3.10 以上（標準ライブラリのみで動作、追加パッケージ不要）
- xangi 本体（Managed HTTP Extension schemaVersion 2 対応）

## 登録と起動

```sh
/path/to/xangi/bin/xangi extension link /path/to/xangi-viz/xangi-extension.json
/path/to/xangi/bin/xangi extension start xangi-viz
/path/to/xangi/bin/xangi extension status xangi-viz
/path/to/xangi/bin/xangi extension doctor xangi-viz
```

## スキルの配置

同梱スキル `skills/xs-viz/SKILL.md` をワークスペースの `.agents/skills/xs-viz/SKILL.md` へ配置します。

## データ保存先

- `<workspace>/.xangi/extensions/data/xangi-viz/modes.json`（スコープ別 ON/OFF 状態）
- `<workspace>/.xangi/extensions/data/xangi-viz/widgets.json`（メタデータ一覧）
- `<workspace>/.xangi/extensions/data/xangi-viz/widgets/<id>.html`（生成 HTML 本体）

未ピン留めの図は既定 30 日で自動削除されます。ソースディレクトリ外に保存されるため、拡張の更新や登録解除でデータは消えません。
