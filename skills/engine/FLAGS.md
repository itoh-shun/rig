# engine: FLAGS — 起動文字列のフラグ

**SKILL.md §3 の flag 一覧の正本。** 起動文字列に `--` で始まる語があるとき、または `--list` /
`--validate` を実行するときに読む。自由文だけの起動では読まない。

### flag 一覧

| flag | 意味 |
|---|---|
| `--issue <id>` | 対象 Issue を指定（intake の入力） |
| `--design` / `--review` | 該当 step を size 非依存で常時 ON にする |
| `--visual` | verify を `visual-verify`（スクリーンショット等の視覚確認）へ委譲する |
| `--tdd` | implement を TDD（red-green-refactor）で行う |
| `--autonomous` | step ゲートを省き自律実行（既定は各 step で確認＝step ゲート ON）。acceptance-gate は維持（§4.5） |
| `--compose` | RUN 前に5軸（RECIPE / STEP / GATE / BACKEND / MODE）を一度に選ぶ。候補・推薦・根拠は `rig-wb wb compose-options` が返し、提示後は `--plan` 正準形式で確認する。`--autonomous` 併用時は対話せず無視 |
| `--plan` | COMPOSE まで実行し、合成ハーネスを人間可読で提示して**停止**（実行しない）（§5） |
| `--save-plan <path>` | `--plan` と併用し、同一内容を `<path>` にも Markdown で書き出す。`--plan` なしなら `[WARN] --save-plan は --plan と組み合わせて使用してください（無視します）` を出して無視。既存ファイルは上書き確認あり（`--autonomous` 時は自動上書き） |
| `--only <step>` / `--from <step>` / `--to <step>` | 実行範囲のスライス（1つだけ / ここから最後まで / 先頭からここまで）。`--from A --to B` で範囲指定（§4.3.1） |
| `--skip <step>` | 指定 step を除外して継続（複数可）。明示 ON より後に適用＝**明示スキップが勝つ**。`--only` 優先・`--save-recipe` には影響しない（§4.3.1） |
| `--recipe <name>` | recipe を名前で指定（project → user → shipped の順で解決・§4.2） |
| `--save-recipe <name>` | 今回合成したハーネスを recipe として保存。既定は project 層、`--user` 併用で user 層（§4.3.2） |
| `--description "<text>"` | `--save-recipe` と併用し保存 recipe の `description` を指定テキストにする。単独指定は `[WARN] --description は --save-recipe と組み合わせて使用してください（無視します）` |
| `--workflow` | 実行バックエンドを **workflow**（ultracode Workflow ツール）に切り替える。既定は **manual**（`patterns/workflow-backend`） |
| `--orchestrate` | **計算的オーケストレーション**を ON＝step 遷移・ゲート判定・リトライ・停止条件・状態保持を散文でなく `scripts/orchestrate.py`（決定論ランナー）に強制させる。半自動＝`init`→`next`/`check`/`verdict`（`acceptance:` 宣言時の verdict は `--criterion N=PASS|FAIL|UNKNOWN` を反復。無回答 PASS は未回答）、長い中断からは `resume`＝verify-first 再開。全自動＝`run`（各 step を別プロセス・マルチプロバイダで実行し検証は別プロバイダ＝構造的に採点者≠生成者）。**自動 ON の条件は §4.3**。`patterns/computational-orchestration` が正本 |
| `--no-orchestrate` | 自動有効化を**この run だけ打ち消す**＝従来の散文エンジンで回す |
| （横断 CLI） | `orchestrate install-shim` で `~/.local/bin/rig` を 1 回張れば任意 cwd から `rig <subcommand>` で起動できる。`$RIG_HOME` 上書き可、`<cwd>/.rig/recipes/<name>.md` が同名 built-in を**プロジェクト overlay**として上書き、`checks:` の実行 cwd は呼び出し元（rig リポジトリではない） |
| `--capture` / `--no-capture` | capture を承認ダイアログなしで実行 / 完全にスキップ。同時指定は `--no-capture` 優先＋WARN（§7.3） |
| `--list` | 利用可能なブリック(§2)・**全 tier の recipe**・flag を一覧表示して停止（RESOLVE/COMPOSE/RUN しない） |
| `--validate` | ブリック整合チェック（doctor）。recipe→facet 参照切れ・frontmatter スキーマ逸脱・§2 目録ドリフトを検査してレポートし停止。手順は `facets/instructions/validate` |
| `--adversarial` | 敵対的レビュー step（`adversarial-review` instruction / lazy-senior・cognitive-economist persona / acceptance-gate）を review・verify の後に追加する。recipe `adversarial-review` は敵対レビューのみを回す |
| `--budget <low\|mid>` | **コスト予算による fan-out の間引き**（size-aware の金銭版・§4.4）。`low`＝既定 3-way まで・workflow 禁止、`mid`＝3-way＋選択投入2枠まで。未指定＝制限なし。**実行時フィルタ**＝`--save-recipe` に保存されない。manifest `default_budget` で恒久設定可 |
| `--verify-findings` | **所見の敵対的検証**を review-gate に挿入。REJECT の根拠を1件ずつ `finding-verifier`（反証者・独立 subagent）に渡し、反証された所見（REFUTED）はゲートに通さない（UPHELD/UNRESOLVED は通す＝疑わしきは所見の利）。`patterns/review-gate`「敵対的検証」が正本 |
| `--persona <name>` | review fan-out にカスタム reviewer persona を**この run だけ追加**（複数可）。tier 解決（§5）で名前解決し manifest `default_personas` に**上乗せ**される |
| `--no-default-personas` | この run に限り manifest `default_personas` の自動投入を**抑止**する（組み込み reviewer＋`--persona` 指定分のみ） |
| `--cross-llm` | **他社 LLM レビュー前提モード**。①**書く側**＝implement step に `cross-llm-legibility` ポリシーを注入（慣用的・明示的・文脈非依存に書く規律）②**見る側**＝review fan-out に `cross-llm-reviewer` persona を追加。該当 step が無い recipe では対応する側だけがスキップされる（#71・§4.3） |
| `--global` | `--list` / `--validate` のスコープを **tier 横断**（shipped＋user(global)＋project）に広げる。手順は `facets/instructions/catalog` |
| `--ppt` | （design pack）デザインドキュメントを PowerPoint としても出力（`powerpoint-server` MCP）。既定 Markdown に追加・併用可 |
| `--claudedesign` | （design pack）claude.ai デザイン機能（`claude_design` MCP）でも生成。MCP 未接続時は報告して Markdown のみ続行 |
| `--url <url>` | （design pack）監査モードを明示。実装画面を Playwright で取得し UI/UX・a11y を採点（bare な URL 引数でも自動検出） |
| `--a11y-level <A\|AA\|AAA>` | （design pack）目標 WCAG レベル（既定 AA）。未達違反は検閲で重大度を上げる |

> **フラグと recipe キーの等価**。`--tdd` / `--design` / `--review` / `--visual` / `--adversarial` / `--cross-llm` / `--orchestrate` / `--no-orchestrate` / `--capture` / `--no-capture` / `--verify-findings` / `--no-default-personas` / `--workflow` / `--autonomous`。これらはそれぞれ同名の recipe キー（§3.5）と等価であり `--save-recipe` で保存される（§4.3）。**各フラグの効果詳細・競合規則の正本は `facets/instructions/resolve` 3.1**。

**`--list` 指定時** → §2 のブリック目録・flag 一覧に加え、recipe を全 tier 走査する（§4.2 と同じ project → user → shipped 順）。tier 別・pack 別にグルーピング表示し、**停止**（解決も実行もしない）。各エントリは `name [N steps · badge…]  steps: <id列>  extends: <親 [tier]>  — description` 形式。**表示仕様の正本は `facets/instructions/list`**。`--list` 実行時は必ずこれを読んで従う。tier/pack グルーピング・badge の導出と固定並び順・`steps:` フィールド・`★ default` マーカー・shadow 表示・出力例がそこにある。**`--global` 併用時**は recipe 以外の全ブリック（persona・wiki 等）も横断し、レジストリ地図（`facets/instructions/catalog`）を提示。

**`--validate` 指定時** → ブリック整合チェック（doctor）。結果を提示して**停止**（`--list` と同じく副作用なしの点検モード）。**検査項目・severity・エラーフォーマットの正本は `facets/instructions/validate`**。`--validate` 実行時は必ずこれを読んで従う。検査項目は① recipe→facet 参照切れ／② manifest 参照・値検証／③ frontmatter スキーマ／③-b persona スキーマ。④ §2 目録ドリフト／⑤ wiki 衛生／⑥ ai-quirks 二相ペア〔--global〕／⑦ accumulated スキーマも同じ。CI 用サブセットは `scripts/validate.py`。**`--global` 併用時**は tier 横断で点検する（全 tier の orphan・リンク切れ・参照欠落・重複）。
