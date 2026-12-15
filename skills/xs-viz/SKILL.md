---
name: xs-viz
description: xangi-viz 拡張を使って、会話の理解を助けるインタラクティブな図（数式スライダー・チャート・フロー図・重み比較）を低トークン生成し、ON/OFF を切り替える。「/xs-viz on」「/xs-viz off」「/xs-viz status」「インタラクティブな図にして」「スライダーで触れる図を作って」で使用。長期保存の本格レポートには xs-xangi-report を使う。
arg-choices: [on, off, status]
---

# xangi-viz 操作スキル

会話の中で文字だけでは掴みにくい関係・パラメータ変化・フロー・比較を、軽量な JSON 仕様からインタラクティブ HTML として生成する。**LLM が HTML/CSS/JS を直接書かず、拡張 API へ宣言的 JSON のみを渡すことでトークン消費を抑える。**

## 1. コマンド呼び出し（ON / OFF / 状態確認 / 単発生成）

拡張呼び出しには対象インスタンスが指定する絶対 CLI（例: `<xangi-cli> tool extension_request --id xangi-viz --capability xangi-viz.manage`）を使う。`scope` は現在のチャンネル ID またはセッション ID（不明な場合は `global`）を指定する。

- **`/xs-viz on`**:
  `PUT /api/mode` に `{"scope": "<scope>", "enabled": true}` を送り、ON になった旨を短く報告する。
- **`/xs-viz off`**:
  `PUT /api/mode` に `{"scope": "<scope>", "enabled": false}` を送り、OFF になった旨を短く報告する。
- **`/xs-viz status`**:
  `GET /api/mode?scope=<scope>` と `GET /api/widgets?limit=5` を呼び、現在の ON/OFF 状態と直近の図（タイトル＋URL）を報告する。
- **`/xs-viz <指示>`**（または通常の図解依頼）:
  モードが OFF のままでも単発で図を 1 枚生成する。

## 2. 図を生成する手順（低トークン）

1. 用途に合うテンプレートを 4 種から選ぶ:
   - `function_slider` : 数式・モデル＋スライダー（パラメータの効き方を確認）
   - `chart_interactive` : 折れ線・棒・散布図（系列 ON/OFF・正規化・ホバー詳細）
   - `flow_explorer` : 処理フロー・構成図（ノードクリック詳細・前後ハイライト）
   - `comparison_matrix` : 評価軸の重みスライダー付き比較・トレードオフ
2. 必要なら `GET /api/templates/<type>/schema` でその 1 種だけの例を取得する（全種を毎回読まない）。
3. `POST /api/widgets` に `{"scope": "<scope>", "spec": { ... }}` を送る。
4. 返却 JSON の `mediaDirective` と `viewUrl` をプラットフォームに合わせて返す:
   - **Web Chat の場合**: 応答に `mediaDirective`（`MEDIA:/abs/path/viz-....html`）をそのまま含める（チャット内にインライン表示される）。HTML 本文はチャットに書かない。
   - **Discord / Slack / Telegram の場合**: 簡潔な解説とともに `viewUrl` を提示する。`viewUrl` が `127.0.0.1` の場合は `web_status` で取得できるアクセス可能ホスト（Tailscale IP 等）へ差し替えて案内する。

## 3. 視認性・重なり防止の指針（特に `flow_explorer`）

- ノードの `label` は簡潔にする（目安: 全角 10〜14 文字以内）。詳しい説明は `summary` / `detail` に逃がす。
- エッジの `label` も短くする（目安: 全角 8 文字以内）。長い補足はノード側の `summary` に書く。
- フィードバック制御など逆向きエッジ（ループ）を含む図は、ノード数を 4〜10 個程度に絞り、メイン経路を左→右の `layer` に並べ、帰還要素は対応する列の下側に配置する（`xangi-viz` 側で下レーン迂回とラベル背景ピルを描画する）。
- 概念の「動的な挙動・パラメータの効き方」を見せたい場合は、`flow_explorer` に詰め込まず `function_slider` を選ぶ。

## 4. 注意事項

- 通常のテキスト回答で十分な場面では、ON であっても無理に図を出さない。
- 認証トークンや秘密情報を JSON 仕様へ含めない。
- 読み返して長期保存したい本格レポートは `xs-xangi-report` を使う。
