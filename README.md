# xangi-viz

会話の内容を、触って理解できるインタラクティブな図にする xangi 拡張です。AI は短い JSON を渡すだけで、拡張が単一の HTML を生成します。

- Web Chat ではチャット内に表示され、Discord などでは閲覧 URL で開けます。
- 図が文章より役立つ時だけ出します。価値の低い図は `422 low_value` で断り、文章で答えさせます。
- Python 標準ライブラリだけで動き、生成した HTML は外部と通信しません。

## テンプレート

| type | 用途 |
| --- | --- |
| `explainer` | 記事・製品・論文を番号付きのカードで解説（画像・数字・手順・比較・出典） |
| `function_slider` | 数式のパラメータをスライダーで動かす |
| `chart_interactive` | 折れ線・棒・散布図 |
| `flow_explorer` | 分岐やループのある小さな構造図 |
| `comparison_matrix` | 重みを変えると順位が変わる比較 |
| `calculator` | 複数の入力から結果を計算 |
| `timeline` | 年代順の出来事 |
| `step_explainer` | 手順・導出を 1 段ずつ |
| `quiz` | 選択式の確認問題 |
| `custom_html` | 上で表せない時だけの自由 HTML（隔離された枠で実行） |

各テンプレートの JSON 例は `GET /api/templates/<type>/schema` で取得できます。

## 使い方

同梱スキル `xs-viz` を使うと、チャットから操作できます。

- `/xs-viz on` / `off`: この会話で図の自動表示を切り替える
- `/xs-viz status`: 状態と最近の図を表示
- 「図にして」「視覚化して」: その場で 1 枚作る

## セットアップ

```sh
xangi extension link /path/to/xangi-viz/xangi-extension.json
xangi extension start xangi-viz
```

スキルの配置とデータの保存先は [XANGI_SETUP.md](XANGI_SETUP.md) を参照してください。

## 親画面との連携（任意）

埋め込み先の画面が対応していれば、次の 2 つが使えます。対応していなくても図は表示されます。

- 図の「この条件で聞く」ボタン → 親へ `{type: "xangi-viz.followup", schemaVersion: 1, text}` を送る（親は入力欄に入れる。自動送信はしない）
- 親から `{type: "xangi.appearance", schemaVersion: 1, colorScheme, background}` を受け取ると、テーマと背景色を合わせる

## テスト

```sh
python3 -m unittest discover -s tests
```
