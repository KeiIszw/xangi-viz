# xangi-viz

会話の理解を助ける軽量なインタラクティブ図（数式スライダー・インタラクティブチャート・フロー図・重み付け比較マトリクス）を、低トークンの宣言的 JSON から単一完結 HTML として生成する xangi Managed Extension です。

## 特徴

- **低トークン設計**: LLM は HTML/CSS/JS を書かず、100〜500 トークン程度の JSON 仕様だけを `POST /api/widgets` に渡します。
- **Web Chat / Discord 両対応**:
  - **Web Chat**: 生成した単一 HTML を `MEDIA:/abs/path/...` で返し、本体の `HtmlArtifact` によりチャット内にインライン表示します。
  - **Discord 等**: 同じ図を `/api/extensions/xangi-viz/ui/v/<id>` として配信し、ワンタップで開ける閲覧 URL を返します。
- **必要な時だけ図にする**: ChatGPT の Intelligent UI と同様に「図が答えを実質的に良くする時だけ」出す。サーバー側で価値判定（動かせる変数がない式、データ点 5 未満、3 ノード以下の一本道、選択肢 2 件未満または評価軸 3 未満の比較、`takeaway` 未記入）を行い、該当すれば `422 low_value` を返す。明示依頼時は `force: true` で生成できる。
- **最小文字サイズ 12px**: SVG の図は縮小されても実表示の文字が 12px を下回らない（グラフは描画幅を枠に追従、横長のフロー図は横スクロール）。HTML 部分は 12.5px 以上。
- **ON / OFF 切替**: 同梱スキル `xs-viz`（`/xs-viz on|off|status`）でチャンネル・セッション単位の有効/無効を切り替えられます。
- **依存ゼロ・外部通信ゼロ**: Python 3 標準ライブラリのみで動作し、生成 HTML も外部 CDN に依存しません。

## 対応テンプレート（v0.4）

1. `function_slider` — 数式とスライダーでパラメータ変化をリアルタイム描画
2. `chart_interactive` — 折れ線・棒・散布図（系列 ON/OFF・正規化・ホバー詳細）
3. `flow_explorer` — ノード＆エッジの構造・状態遷移図（クリック詳細・前後ハイライト）
4. `comparison_matrix` — 評価軸の重みスライダー付き比較・トレードオフ可視化
5. `calculator` — 複数入力→複数出力の計算機（出力は前の出力も参照可）
6. `timeline` — 日付付きの出来事を年ごとに並べ、分類で絞り込み・クリックで詳細
7. `step_explainer` — 手順・導出・アルゴリズムを 1 ステップずつ送る（式・メモ付き、← → キー対応）
8. `quiz` — 選択式の確認問題（即時の正誤・解説・正答数）
9. `explainer` — 番号付きセクションにカード（画像・大きな数字・一本道の手順・棒比較・カード一覧・縦タイムライン・選択で変わる結果・出典）を積む解説ページ。画像はローカルファイルを HTML に埋め込む
10. `custom_html` — 既存の型で表せない時だけの自由 HTML/CSS/JS。内側の別オリジン iframe に入れ、CSP で外部通信を禁止する（合計 60KB まで）

## 共通の機能

- **フォローアップ**: `followups` で「この条件で聞く」ボタンを付けられる。押した時点の値を `{state}` / `{入力名}` に差し込み、Web Chat では親画面へ `{type: "xangi-viz.followup", schemaVersion: 1, text}` を postMessage し、受け口を持つ xangi 本体なら入力欄に入れる（自動送信しない）。受け口が無い本体では何も起きない。単独表示ではクリップボードへコピーする。
- **テーマ追従**: 親画面から `{type: "xangi.appearance", schemaVersion: 1, colorScheme, background}` を受け取ると、その配色と背景色で描画する。届かない場合は OS の `prefers-color-scheme` に従う。
- **値の根拠バッジ**: `basis`（sourced / calculated / user / illustrative）で、出典の値・計算値・入力値・仮の値を見分けられるようにする。
- 設計の一部は [Open Intelligent UI](https://github.com/CopilotKit/OpenIntelligentUI)（MIT）のプレイブックを参考にした。

## テスト

```sh
python3 -m unittest discover -s tests -v
```

## セットアップ

[XANGI_SETUP.md](XANGI_SETUP.md) を参照してください。
