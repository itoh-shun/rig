# rig

<p align="center">
  <img src="./Rig.png" width="640"
       alt="Rig — Reasoning Integration Gateway。3本の柱: Reasoning（考え、評価し、改善する）、Integration（ツールとAIをつなぐ）、Gateway（開発の入口となる）。">
</p>

**Claude Code のための AI Quality Operating System。** タスクに応じて必要なハーネスを自動構成し、隔離された worktree で変更を行い、acceptance-gate で検証し、最後にユーザーが差分を accept / discard できる。さらにチーム利用では、**共通ポリシー**を複数リポジトリへ効かせ、権限管理・承認フロー・期限つき例外・改竄検知つき監査台帳でそれを担保する（§18）。

> 🇬🇧 English version: [README.md](./README.md)

> ⬆️ **2.x から上げる方は。** 3.0.0 は publisher 署名をまるごと削除しました。移行4パターンのうち3つは大きく失敗し、1つは黙って動きます——どれがどれかは [3.0.0 への移行](#300-への移行) にあります。

## 1. rig とは何か

自然文でタスクを頼むだけでいい。rig がタスクの種類（バグ修正/機能追加/リファクタ/レビュー/ドキュメント/…）を判定し、必要なブリック（persona / instruction / pattern — LEGO 式の部品）を組み合わせてハーネスを合成し、**現在の作業ツリーとは隔離された git worktree**で作業し、明示的な**受け入れ基準**（意図の充足・無関係な差分がないか・リスク要約・テスト・型エラー・secret 漏洩がないか等）で検証し、`accept` が呼ばれるまで本体には一切触れない。「できました」という自己申告は完了の根拠にならない——根拠は常にゲートの合否。

rig の本当の価値は、AI を動かすこと自体ではない。AI に作業を任せるときの危険な部分を、**隔離・検証・測定・記録・反映制御**によって構造的に潰すことにある。

正確に言えば：**rig は品質を自動的に生むのではなく、あなたが定義した品質基準を AI に無視させず実行するツール**である。基準作りは人間の仕事のまま——rig の仕事は強制と測定。そして対価がある：rig はその安全のために速度とトークンを意図的に払う設計であり、とにかく速くコードを書かせたいだけならモデルに直接頼むほうがいい。

安全性の核が「documented だけで実装が伴わない」状態にならないよう、3 つの性質を配線に組み込んでいる:

- **Force-proof な accept 前提条件** — `accept` は構造的前提（worktree の存在・base branch の記録・diff サマリの作成）が欠けていると `--force` でも通らない。`--force` が上書きできるのは soft な gate 未達だけで、そのときは `.rig/audit.jsonl` に記録が残る（`workbench.py audit`）。checkpoint はフラグで外せない場所に置く。
- **クロスプロバイダを前提にした設計** — 生成役と検証役は別プロセスで走り、それぞれ LLM を選べる：`claude` / `codex` / `ollama` / `lmstudio` / `cmd` / `mock` / さらに `rig` ハーネスをネスト。Claude で実装して Codex で検証する（あるいは逆）が既定の流し方で、同じクラスのモデルが自分の成果物をレビューする状況を構造的に避ける。`orchestrate.py probe` が「read-only サンドボックスは configuration だけでなく実装として発動している」ことを provider ごとに確認する（§6・§13）。
- **Claude Code plugin として動く** — `/rig:go` は普段の作業と同じ session に住む。別ツールに切り替える文脈スイッチではなく、隔離・ゲート・accept まで一続きのキー操作でできる。

**rig の現在地：** 安全性の核——task 分類・隔離・acceptance-gate・明示的な accept/discard——は実装済みで、このリポジトリ自身のテストスイート（§16）で裏付けが取れている。その上に乗る品質・観測系のツール（drill・board・stats・GitHub 連携）は実用可能だが発展中。用途特化のワークフローは既定core目録に混ぜず、明示installするdomain extensionとして提供する。§8 でこれを名指しで区分けする。

### ポジショニング

rig は意図的に、独自 DSL を持つ重量級の外部エンジン**ではない**。Claude Code のセッション内では、Claude Code 自身のプリミティブ——slash command（`commands/`）・skill（`skills/engine`）・subagent（`agents/`）・hook（`hooks/`）——だけで合成された薄い品質・安全レイヤーとして動く。隔離・ゲート・accept は、いま作業しているセッションにそのまま規律として乗るのであって、別ツールへの乗り換えを要求しない。

同じ設計にはもう一つの顔がある：このレイヤーの背後にある決定論エンジン（`scripts/orchestrate.py`。`rig_workbench/` としてパッケージ化され、pip の `rig-wb` CLI としても導入できる）は、**外部制御プレーン**を兼ねる。CI・別セッション・別ツール（Codex / Cursor 等）から、まったく同じ recipe・ゲート・read-only verifier をセッションの外から駆動できる——§14「横断利用（CLI として）」を参照。package-nativeなremote/SDK MCP経路は`rig-mcp`として提供する（[`docs/remote-mcp.md`](docs/remote-mcp.md)）。従来の`scripts/mcp_server.py`（#263）は異なるtool contractを持つstdlib-onlyのlocal stdio adapterとして残る——§8を参照。

そして「品質ゲートがあります」という他所の売り文句との差別化点：rig のゲートとレビュアーは主張されるだけでなく**実測される**。`/rig:drill`（§12）は既知バグの注入に対する各 reviewer persona の実際の検出率をスコア化し、`/rig:go stats`（§11）は実 run 履歴からラバースタンプ化したレビュアーや頻繁に落ちるゲートを炙り出す。測れないゲートは願望にすぎない——rig はゲートの実効性をデータとして扱う。

### 土台にしたもの

rig は二つの考え方を、知ったうえで採用している。どちらも [nrslib](https://zenn.dev/nrs)（成瀬允宣）さんのものだ。

- **[Faceted Prompting](https://zenn.dev/nrs/articles/5d19b4c8a39ecb)** — プロンプトを persona / policy / knowledge / instruction / output contract の5つの関心に分解し、recency を意識した順で配置する。rig の `facets/` ディレクトリとその配置順（`skills/engine/SKILL.md` §COMPOSE）は、この分解をそのまま使っている。
- **[ループエンジニアリング](https://zenn.dev/nrs/articles/e4a2ae8a9fb785)** — 作業者をループから外し、発見・委譲・検証・保持・予約を回し続ける層。rig の `recipes/goal-loop` と wiki `loop-engineering` はこの語彙で書いている。

rig がその上に足しているのは**受け入れの判定**だ。決定論センサーを一次に置くこと、`accept` をコードが拒否すること、レビュアーの検出率を `/rig:drill` で測ること、失敗を型で記録すること。`docs/landscape.md` の一文で言えば、オーケストレータが「どう回すか」を決め、rig は「回った結果を受け入れてよいか」を決める。TAKT のようなオーケストレータと競合するのではなく、その後ろに置く層として設計している。

## 2. まず、やりたいことを言う

rig の入口は1文です。Claude Code の中で：

```bash
/rig:go "ログインバグを直して"
/rig:go "このPRを厳しめにレビューして"
/rig:go "今の変更が安全か確認して"
```

最初はこれだけでいい——**設定ゼロ**。manifest も gates.json も persona 設定も要らず、CLI のインストールも要らない。結果が出る前にあなたが承認を求められることもない（すべて後から足す opt-in）。rig が唯一たずねるのは `.gitignore` だ。実行状態は `.rig/` に置かれる。その 1 行は `.gitignore` に入れておく（次のコミットに紛れ込ませない）。端末があれば 1 回だけ聞く（y/N・既定は N）。端末が無いところ（CI、`claude -p`、subagent、`/rig:go` 自身）では何も書かず、足すべき行だけを出す。`RIG_ALLOW_GITIGNORE=1` で先に答えておける。安全フローは箱から出してすぐ動く。裏側では、タスクを分類し、対応する recipe を選び、隔離 worktree を作る（レビュー等の読み取り専用タスクは省略）。あとは実装・テスト → acceptance-gate 判定と進み、次アクションつきのサマリを返す:

```
/rig:go diff       # 何が変わったか、なぜ安全か（あるいは危ういか）を確認
/rig:go accept     # 作業ツリーへ反映（gate が未達なら拒否される）
/rig:go discard    # 試みを破棄（作業ツリーは最初から一切触れられていない）
```

**最初の1回のコストは、実測してあります。** `tests/test_first_run_cost.py` は
`python3 scripts/workbench.py new "<task>" --type bugfix` を素の `git init` リポジトリで
走らせます。条件は、`.claude/rig.md` なし、PATH のどこにも `rig-wb` なし、`RIG_ALLOW_*` の
consent 変数はすべて除去、stdin は `/dev/null`。stdin を閉じるのは、人間への問いかけが
待ちぼうけにならずその場で失敗するようにするためです。そのうえで exit 0 であること・
何も聞かないこと・run がディスクに残ることを要求します。

何も要求されない理由は、3本の随伴テストが固定しています。既定の `bugfix` ルートは同梱
`core` tier の中で解決するので、承認すべき pack 信頼がそもそもありません。`rig-wb hostcheck`
は助言的（exit 0 か 3）でゲートではありません。一度も承認していない `.claude/rig.md` は
run を止めず、stderr の警告1行に縮退します。測っているのは **run を作るコマンド**であって、
その後に続く全 step ではありません——後段の step がここで測っていないものを要求することは
あり得ます。

残っている前提は2つだけです：git リポジトリであること、`python3` があること。

モデルに直接頼む場合と実際に何が変わるか：

| | 直接頼む | rig 経由 |
|---|---|---|
| 失敗した変更 | 作業ツリーに残る | worktree ごと破棄——本体は無傷 |
| 「できました」 | 信じるしかない | acceptance-gate の合否が根拠 |
| レビューの質 | 不明 | `/rig:drill` が各 reviewer の検出率を実測 |
| 何が起きたか | チャットログ | run log・監査証跡・再検証できる来歴 |

## 3. インストール——プラグインは今、CLI は Claude Code の外が必要になったとき

`/rig:go` をはじめとするスラッシュコマンドは Claude Code のプラグインから来ます。最初に2コマンドだけ：

```bash
/plugin marketplace add itoh-shun/sito-plugins
/plugin install rig@sito-plugins
```

**`rig-wb` CLI は2つ目の入口であって、入り方ではありません。** 同じ決定論エンジンを
Claude Code のセッション外から動かすためのものです——CI、スクリプト、あるいは別の
アシスタント（Codex / Cursor / Copilot）。入れるのは、セッションの外にあるものが同じ
recipe とゲートに届く必要が出たときであって、始めるためではありません。

```bash
pipx install git+https://github.com/itoh-shun/rig.git     # uv tool install / pip install でも可
rig-wb version
```

既に Claude Code の中にいるなら `/rig:setup` が同じことをして、方法も選んでくれます——
`pipx` → `uv` → `pip` の順に優先し、「入っているか」ではなく**このチェックアウトと一致するか**を
比べ、黙って入れ替えることはしません。`/rig:setup --check` は何も入れずに検出だけします。

両方は要りません。プラグインだけで安全フローは一通り動き、CLI だけで CI から回せます。

**manifest（`.claude/rig.md`）も後の手順です。** プロジェクト既定値・知識層・CLAUDE.md の
"Compact Instructions" が欲しくなったら `/rig:init` が scaffold します。それまでは manifest が
無いリポジトリでも、一度も承認していない manifest があるリポジトリでも動きます（上の実測を参照）。

その他の導入経路——このリポジトリ自身の marketplace から、ダウンロードから、開発用の
`--plugin-dir`、Codex、MCP アダプタ——は §16 にあります。

## 4. メイン入口

主入口は次のコマンドです。

```bash
/rig:go "ログインバグを直して"
```

**`/rig:go` は唯一のメイン入口**であり、このドキュメントの中で一番先に覚えるべきコマンドである。旧名の `/rig:rig` は 3.x のあいだ非推奨の互換 shim として残る。同じエンジン・同じ引数なので既存のスクリプトは壊れない。4.0.0 で削除するので、この major のうちに `/rig:go` へ書き換えてほしい。

`/rig:talk` は同じエンジンへのより会話的な入口としてそのまま残る——状況を説明して rig に聞き返してもらいたいとき、1つのタスクを最初から言い切るより向いている：

```bash
/rig:talk "ログインバグがまた出た、今回は原因が分からない"
```

フルの品質保証ワークベンチフローには `/rig:go` を使う。同じエンジンへの会話的な入口が欲しいときは `/rig:talk` を使う。

RigTalk は **明示的に呼び出したときだけ**使う。セッション開始・clear・圧縮の hook から自動起動したり、会話を自動転送する指示を復元したりしない。旧 hook 登録との互換性のため `inject-talk-mode.sh` は無出力で正常終了する shim として残す。実行中の RUN 継続やその他の安全 hook は維持する。更新前に既存セッションへ注入済みの指示は消えないため、プラグイン更新後は新しいセッションを開始する。

## 5. 安全な基本フロー

```
自然文のタスク
        │
        ▼
①  分類（bugfix / feature / refactor / review / documentation / security_review / …）
        │
        ▼
②  対応する recipe を選択＋選択理由を表示（当て推量ではなく1行バナー）
        │
        ▼
③  隔離 worktree を開き、recipe を実行（実装/テスト/レビューを subagent に dispatch）
        │
        ▼
④  acceptance-gate：意図の充足・差分スコープ・リスク・テスト・secret・重大度付き所見を確認
        │
        ▼
⑤  構造化された差分サマリ＋次アクション
        │
        ▼
ユーザー判断
   ├─ accept  → staged diff として作業ツリーへ反映
   └─ discard → worktree を削除し、ログは保持
```

`new` の直後には**選択理由バナー**が必ず出るので、なぜその recipe が選ばれたか迷わない：

```
▸ rig
task: ログインバグを直して
detected: bugfix
recipe: bugfix — 「バグ」「直して」を検出
mode: isolated worktree
gate: standard + bugfix
```

②で recipe がどう合成されるかは §9、③〜⑤を支える仕組みは §6 を参照。

## 6. なぜ安全か

### isolated worktree

タスクごとに専用の git worktree（`patterns/isolated-worktree`）と使い捨てブランチを作る。rig は作業ツリーに直接書き込まない——失敗しても中断しても、あなたの手元は何も汚れない。

```
<repo の親>/rig-worktrees/<repo名>/rig-YYYYMMDD-HHMMSS-<slug>/   ← 使い捨て worktree + branch
<repo>/.rig/runs/rig-YYYYMMDD-HHMMSS-<slug>/                      ← run state（discard 後も残る）
  task.json        task_id / 入力 / task_type / recipe / base branch+commit / worktree path / status
  steps.json       step ごとの進行状態
  acceptance.json  {task_id, task_type, presets, status, checks: [{name, status, detail, by, note?}]}
                   `by` はその status を最後に書いた者（`gate --set` なら `operator`、測ったセンサーならその名前）。status が一度書かれてから現れる（作りたての gate には無い）
                   `note` は `--set <criterion>=<status>:<detail>` で操作者が書いた一文。センサーは書きも書き換えもせず、その status が立っている間だけ残る
  review.json      review タスクの persona 別 verdict（/rig:go stats に反映）
  reviews/<persona>.md   その reviewer の本文全文（`review --body` で記録・任意）
  plan.md / diff.md / log.md / final.md   モデルが書く散文（計画・差分要約・決定・まとめ）
```

読み取り専用のタスク（レビュー・まだ直すと決まっていない調査）は `--no-worktree` で worktree を丸ごと省略できる。設計の詳細は [`patterns/isolated-worktree.md`](./skills/engine/patterns/isolated-worktree.md) を参照。

**複数タスクを並行で進める（ターミナルを増やさず一括把握）。** 隔離が task 単位で完結しているため、**複数タスクを同時に走らせても構造的に安全**（別 worktree・別 branch）。`/rig:go "<task>"` を1つずつ打つ代わりに、実際に並列実行したいなら queue に積んで一括 GO する：

```bash
/rig:queue add "ログイン画面のバグを直して"
/rig:queue add "在庫一覧に検索機能を追加して"
/rig:queue add "READMEをわかりやすくして"
/rig:queue go --provider rig --max-parallel 3   # 独立した headless プロセスを3つ並列実行
```

`--provider rig` は各 queue item を `/rig:go "<task>"` 経由で dispatch するため、直接 `/rig:go` を打ったときと同じように各タスクが自動的に隔離される——並列実行中のプロセス同士がファイルを取り合う心配がない。queue 自身の verifier は「gate が確定したか」「isolated worktree 内で完結し本体に書き込んでいないか」を確認するだけで、**ユーザーの代わりに accept はしない**。完了後は `/rig:go board`（§11）が唯一の確認場所になる——どの端末・プロセスが実行したかに関わらず。

**視覚検証のスクリーンショット。** `visual-verify`（UI diff 確認）と `design-audit`（Playwright での画面取得）はいずれもスクリーンショットを生成する。これらは判断のための使い捨て証拠であって成果物ではない——結論は常に散文（`diff.md`）に残る：

```
<repo>/.rig/runs/<task-id>/visual/            ← task 紐づき（/rig:go 経由で実行）
<repo>/.rig/visual/adhoc/<ts>-<slug>/         ← ad-hoc（例: 単独の /rig:design <url> 監査）
```

`discard` は task の `visual/` を即時削除する（run log の JSON/MD は残る）。それ以外——accept 済み task の screenshot も含め——は経過日数で処分する（`python3 scripts/workbench.py gc --dry-run` でプレビュー、`gc` で削除。既定14日超が対象）。詳細ルールは [`patterns/visual-artifacts.md`](./skills/engine/patterns/visual-artifacts.md) を参照。

### acceptance-gate

acceptance-gate は、run を反映候補として渡してよいかを判定する。モデルが「完了しました」と言うだけでは完了扱いになりません——unrelated diff・test/type/lint・risk summary・task 別要件などの機械的なチェックを通過して初めて渡せる。failed または pending の gate がある場合は accept を止める。

全 task は `standard`（全 task_type 共通）＋ task_type 別プリセットの合成で基準リストを持つ（正本は `scripts/workbench.py gates`）：

| preset | 上乗せ対象 | 基準の例 |
|---|---|---|
| `standard` | 全 task_type | `task_intent_satisfied`・`no_unrelated_diff`・`diff_summary_written`・`risk_summary_written`・`tests_pass_or_explained`・`no_type_errors_or_explained`・`no_secret_leak`・`no_gate_tampering`・`no_injection_markers`・`no_destructive_operation` |
| `bugfix` | bugfix, performance | `bug_cause_identified`・`fix_is_minimal`・`regression_test_added_or_explained`・`existing_behavior_preserved`・`no_unrelated_refactor` |
| `feature` | feature, test | `requirement_summary_written`・`implementation_matches_requirement`・`tests_added_or_explained`・`public_api_changes_documented`・`migration_or_backward_compatibility_considered` |
| `refactor` | refactor | `behavior_boundaries_identified`・`no_unintended_behavior_change`・`tests_confirm_behavior_preserved`・`no_unrelated_refactor`・`public_api_changes_documented_if_any` |
| `review` | review | `findings_are_concrete`・`severity_labeled`・`file_references_included`・`blocking_and_non_blocking_separated`・`false_positive_risk_considered` |
| `security` | security_review（review に上乗せ） | `authn_authz_impact_checked`・`user_input_flow_checked`・`secret_exposure_checked`・`unsafe_eval_or_shell_checked`・`dependency_risk_checked` |

この基準リストはプロジェクト側の **`.rig/gates.json`** から拡張できる。
`extra_criteria` は preset / task_type 別に独自基準を足し（表示には `[project]` タグ）、`descriptions` がその説明を付ける。
設定は**加算のみ**：組み込み基準の削除・緩和キーは即座に拒否されるため、repo 内のファイルが gate を弱めることはできない。
また基準は自己申告でなく機械センサー8本が裏付ける。
うち5本は上記プリセットの基準を見る。
`public_api_changes_documented` は OpenAPI schema-diff のセンサーが見る。
refactor プリセットの `public_api_changes_documented_if_any` も同じセンサーが見る。
`openapi.json`/`swagger.json` 等は自動検出し、`openapi_paths` で明示もできる。
API が変わったのに diff サマリに記述が無ければ `warning` に落とす。
warning-grade であり、単独で gate を fail にはしない。
`no_secret_leak` は task diff への決定論シークレットスキャン（`workbench.py scan-secrets`）である。
検出があれば **failed** にし、抜粋は常にマスク済みで出す。
偽陽性でも測定と食い違う `--set no_secret_leak=passed` は拒否される（exit 2＝使い方の誤りで、gate 失敗の 1 とは別）。
findings を diff から取り除いて評価し直せば、`--set no_secret_leak=passed` は測定と一致するので受け付けられる。
センサーが自分で書くのは findings の有無までで、pass そのものは書かない。
`no_gate_tampering` は task diff への anti-tamper スキャン。
`.rig/gates.json`・`.rig/recipes/`・CI workflow の編集は fail-grade。
bugfix/feature task での既存テスト改変・assert 削除・skip マーカー追加は warning-grade。
`no_injection_markers` は diff＋repo の prose 面を走るプロンプトインジェクション・マーカースキャンである。
実装は `workbench.py scan-injection` と同じ。
不可視/bidi Unicode は fail-grade、指示上書きフレーズは warning-grade。
抜粋中の不可視文字は `<U+XXXX>` エスケープで描画される。
`no_destructive_operation` は task diff への破壊的コマンドスキャンである（`workbench.py scan-destructive`）。
ルート直下の再帰削除・ファイルシステム初期化・デバイスノードへの直接書き込み・データベース削除は fail-grade。
絶対パスや未展開の変数への再帰削除、強制つきの git clean は warning-grade。
lease 指定なしの force push、テーブルの削除や切り詰め、大量削除も同じく warning-grade。
検出対象は diff に書き込まれたコマンドであり、実行時コマンドの傍受ではない（それはホストのパーミッション機構の責務）。
宣言で黙らせられないのは 4 本。
`no_secret_leak`・`no_gate_tampering`・`no_injection_markers`・`no_destructive_operation` がそれである。
センサーと食い違う `--set` は拒否され、記録に残るのはセンサーの判定のほうである。
人がレビューした上でなお進めるなら `accept --force` だけが道になる。
迂回した基準は `.rig/audit.jsonl` に名指しで残り、署名付き provenance にも forced として残る。
センサーより**厳しい**宣言は生き残る。
warning-grade の schema センサーは fail を出さないので、食い違っても gate は拒否せず注釈に留める。

残る3本のセンサーが見る基準は、上記プリセット表の外にある。
`prompt_regression_passed` は diff が prompt 面に触れたときだけチェックリストに自動追加される。
合否は機械 eval ゲートが決め、`--set` は status を問わず受け付けない。
他 5 本が拒むのはセンサーと食い違う宣言だけで、ここはその区別すら無い。
`evidence_anchors_resolve` は **opt-in でどのプリセットにも入っていない**。
プロジェクトが `.rig/gates.json` の `extra_criteria` で入れたときだけ有効になる。
有効時は、`review --body` で記録した reviewer 本文中の証拠アンカーを検査する。
`file.py:42` 形式の引用が実在する行を指すかだけを見る（`workbench.py scan-anchors`）。
解決は worktree→base commit の順なので、diff が削除したファイルへのアンカーは偽陽性にならない。
参照先を特定できたのにアンカーが誤り（行数超過・行 0・範囲逆転）は fail-grade。
ファイル自体を特定できなかったものは warning-grade。
測定と食い違う `--set evidence_anchors_resolve=passed` は拒否される。
既定の gate では常に no-op のまま。
アンカーは **task の worktree を基準に解決する**ので、入れる先は worktree を持つ task 種別が使うプリセットになる。
`{"extra_criteria": {"standard": ["evidence_anchors_resolve"]}}` が想定形になる。
`standard` は実装系 task が必ず合成する土台である。
名前が紛らわしい `review`（や `security`）プリセットに入れても**永久に発火しない**。
`review`/`security_review` の task は worktree **なし**で route されるため、解決の基準になるツリーが存在しない。
このセンサーが見るのは、review fan-out が実装 task に対して記録した本文（`review <task_id> --body`）であって、単体の review task ではない。
評価できないとき（worktree 無し・base commit 無し・記録された本文が無い）は、基準を黙って `pending` のまま残さず gate 出力で理由を述べる。
8本目は `ja_lint_clean` で、`prompt_regression_passed` と同じく diff が呼んだときだけ現れる。
条件は diff が日本語の散文を足すことで、センサーは追加行を `rig-wb ja-lint` で判定する。
error があれば failed、warning だけなら warning に置く。
食い違う `--set ja_lint_clean=passed` は拒否ではなく次の評価で上書きされ、より厳しい `--set ja_lint_clean=failed` は残る。

各基準は根拠つきで `passed` / `failed` / `warning` / `skipped` として記録する：

```bash
python3 scripts/workbench.py gate <task_id> --set no_type_errors_or_explained=passed --set tests_added_or_explained=warning:"既存テストのみで新規追加なし"
```

gate 全体は `passed` / `passed_with_warnings` / `failed` / `pending` / `skipped` に集約される：

```
Gate:
✓ task_intent_satisfied
✓ no_unrelated_diff
✓ diff_summary_written
✓ risk_summary_written
⚠ tests_pass_or_explained
✓ no_secret_leak

Overall:
passed_with_warnings

Next:
Review /rig:go diff, then choose accept or discard.
```

`gate` 自身も `$?` で答える。決着した gate（`passed` / `passed_with_warnings`）は 0、`failed` は 1 になる。センサーと食い違う `--set` は 2 である。判定に届かなかったとき（`pending` が1件でも残るか、全件が `skipped` のとき）は 3 になる。「まだ判定していない」を「通った」と読ませないためで、3 は `wb contract` と orchestrator が既に同じ意味で使っている。`failed` か `pending` が1件でも残っていれば `accept` は機械的に拒否される（exit 1）。全 criterion が `skipped` の gate も同じく止まる。何も判定していない gate を充足として読まないためで、通す道は `--force` だけ（他の force と同じく記録に残る）。`warning` は accept を止めないが、常に提示され黙って握りつぶされることはない。

### read-only verifier

rig は「実装する AI」と「検証する AI」を分離し、検証側はプロセスレベルで read-only に固定される——お願いではなく強制として。

reviewer/verifier subagent はツールアクセスを制限して起動する（`claude --allowedTools Read,Grep,Glob`・`codex --sandbox read-only`）。ファイル確認、grep、diff 確認、指摘の作成はできる。一方でファイル編集、破壊的な shell 操作、formatter による変更、commit、worktree 変更はできない。これにより、レビュー担当が評価対象の成果物を勝手に修正してしまうことを防ぐ——実装と検証を同系統のモデルにまかせるときの実在するリスク。さらに verifier は生成側の自己申告レポートでなく **worktree の実際の git diff を一次証拠として判定する**——レポートは「未検証の主張」と明示ラベルづけして渡されるだけ——そして基準ごとの `CRITERION n: PASS|FAIL|UNKNOWN` 行を出し、判定は最後に置く。`scripts/orchestrate.py probe`/`selftest` が、この制限が文書上だけでなくプロバイダごとに実際に適用されていることを検証している。

### 明示的な accept / discard

`accept` はまず `accept_requirements` チェックリストを表示する——`worktree_exists`/`base_branch_recorded`/`diff_summary_generated` は**構造的な前提**であり `--force` でも上書きできない。そのうえで **staged**（未コミット）として反映する——コミットは常に人が行う。`discard` は task-id の明示と `--yes` 確認を必須とし、常に破棄対象の変更ファイル一覧を先に見せる。完全な例つきの解説は §10。

### 実行履歴

`discard` は worktree/branch を削除するが run log（`.rig/runs/<task-id>/`）は残る——何を試みてなぜ却下・破棄されたかは常に追える。

これは `discard` だけの話ではない。途中で別の質問を挟んでも、静かにハーネスから外れることはない。RUN 中の各ターンは状態ヘッダを再掲する：

```
▸ rig | task: rig-20260704-153012-login-fix | recipe: bugfix | step: test (4/7) | gate: pending | mode: isolated worktree
```

中断（脱線質問・tool 呼び出し・長い間）があっても次のターンは必ずこのヘッダに再アンカーする——静かに素の直接作業へ切り替えることはない。**コンテキスト圧縮も生き延びる**：同梱の `PreCompact` フックが run-state の保全指示を注入し、`/rig:init` は同じ保全文を CLAUDE.md "Compact Instructions" にも置ける。

## 7. Core commands

Core commands は既定の安全フローそのもの：タスクを振り分け、隔離して作業し、検証し、diff を確認し、accept か discard する。

| コマンド | 内容 |
|---|---|
| `/rig:go "<タスク>"` | 分類 → recipe 選択 → 隔離 worktree での実行 → acceptance-gate → サマリ |
| `/rig:talk "<タスク>"` | 同じエンジンへの会話的入口（§4） |
| `/rig:dev ...` | 同じエンジンをすべて明示（recipe/step/flag）— 上級者向け入口、§14 |
| `/rig:orchestrate` | 同じエンジンの step 単位の計算的オーケストレーション — §14 |
| `/rig:go status [id]` | 現在（または最新）の task：Steps チェックリスト・Gate チェックリスト・未反映差分・次アクション |
| `/rig:go diff [id]` | 変更ファイル一覧＋Summary/Risk/Tests/Unrelated diff/Recommended（§10） |
| `/rig:go accept [id] [--force]` | 作業ツリーへ反映（staged）——gate が pass していないと拒否される（§10） |
| `/rig:go discard <id> --yes` | worktree/branch を削除（run log は残る）（§10） |
| `/rig:go log [--limit N]` | 過去 task の履歴（入力・recipe・gate 結果） |

## 8. Feature status

| 領域 | Status | 補足 |
|---|---:|---|
| 自然文タスクルーティング | Stable | `/rig:go "<task>"` がタスクを recipe に振り分ける（§5, §9） |
| isolated worktree | Stable | 危険な作業は既定で隔離される（§6） |
| acceptance gate | Stable | `failed`/`pending` の gate は accept を止める（§6） |
| diff / accept / discard | Stable | 明示的な staged 反映フロー（§10） |
| read-only verifier | Stable | reviewer は成果物を書き換えられない（§6）。プロバイダごとに強制 |
| 実行履歴 / run-continuity | Stable | run log は保持され、中断やコンテキスト圧縮を跨いで状態が生き残る（§6） |
| `--validate`（構造 doctor） | Stable | ブリック目録自体の構造検証。CI で強制 |
| board / stats | Beta | 複数 run の観測に有用。出力形式は発展中（§11） |
| reviewer drill | Beta | 注入した issue で reviewer 品質を測定（§12） |
| GitHub 連携 | Beta | Issue/PR/CI フローは今後変わりうる（§13） |
| queue（並列 dispatch） | Beta | 隔離により構造的には安全。UX は発展中（§6） |
| knowledge import/export/persona/catalog/forge | Beta | 有用だが安全性の核ではない（§14） |
| planning 系（goal/design/brainstorm/tasks/loop/harness/qa） | Beta | 実在のゲートつきフローだが Core ほど実績を積んでいない（§14） |
| 組織ガバナンス（`rig-wb govern`・`/rig:govern`） | Beta | 共通ポリシー（org→team→project・締める方向のみ）・権限管理・承認フロー・waiver・改竄検知つき台帳・適合性ロールアップ。リポジトリを束ねるまで完全に不活性（§18） |
| ステージ・ガバナンス（`actor` / `human_gate`） | Beta | recipe の step を人間の承認で止められる。org は `stage:<id>` で強制でき、駐機した run は永続して再開する（§18） |

この表に "Planned" 行はない——未出荷の機能をここに書く方針は取らない。提案は GitHub issue として存在する。表に載っていないコマンドはまだ出荷されていない。

## 9. task routing と recipes

エンジン（`skills/engine/SKILL.md`)は起動時に4種のブリックを合成する：**persona**（誰が判定するか）・**instruction**（何をするか）・**pattern**（どう dispatch・gate するか）・**recipe**（step の束）。task_type の自動ルーティング（§5 の①）は4つの shipped recipe＋既存資産への native 委譲で構成される。この表は代表例であり網羅ではない——現在の全件は下記の `/rig:dev --list` または `/rig:catalog` を参照：

| recipe | 内容 |
|---|---|
| `bugfix` / `feature` / `refactor` / `documentation` | workbench の既定4本 — inspect → … → acceptance |
| `review-only` | 現在の変更を3観点で並列レビュー |
| `pr-review` | 既存 PR のレビュー（GitHub MCP 取得） |
| `debug` | 原因調査重視（reproduce→isolate→implement→verify） |
| `release-flow` | intake→design?→implement→verify→review?→pr→merge（size-aware） |
| `design-first` | 設計フェーズ厚め |
| `hotfix` | 最短パス（intake→implement→verify→pr） |
| `adversarial-review` | AI の癖排除・人間可読性の敵対レビュー |
| `goal-loop` | ゴール駆動ループ |
| `de-ai-smell` | 散文の AI 臭除去 |
| `design` 🎨 / `design-audit` 🎨 / `design-refine` 🎨 / `design-rework` 🎨 | UI/UX・a11y の設計作成と URL 監査、既にある画面の見直し案（`--refine`。before/after つき・実装はしない）と作り替え（`--rework`。隔離 worktree で実際に直し、数・文言・リンクが残っているかを照合し、撮り直した前後を見せる） |

`/rig:dev --list` で全 tier（shipped＋project＋user）の recipe を badge つきで一覧、`/rig:catalog`（`--list --global`）で `domain × pack × persona × wiki × recipe` を全 tier 横断で地図化できる。core flow と明示的に導入した extension は、いずれも同じドメイン非依存エンジンに persona＋薄い instruction（＋recipe）を足しただけ（engine 不変）。opt-in domain pack は `skills/engine/SKILL.md` の Extension Catalog を参照。project pack は内容を確認し、初回実行時に `RIG_ALLOW_PROJECT_PACKS=1` を設定してasset trustを記録してから `$rig --recipe <installed-name>` で起動する。installだけでcommand assetがホストのslash commandへ自動登録されるわけではない。

## 10. diff / accept / discard

**`/rig:go diff`** は `diff.md` の `## Summary` / `## Risk` / `## Tests` / `## Unrelated diff` 見出しを構造化して表示し、末尾に **コードが gate 状態から算出する** `Recommended:` 行を付す（モデルが書く行ではないので希望的観測が入らない）。Modifiedな`*.py`ファイルには`ast`モジュールによるセマンティックdiff（シグネチャ変更／本体変更／意味的変更なしを区別、#280）も自動で挿入される：

```
## rig diff: rig-20260704-153012-login-fix
Changed files:
  M  src/auth/login.ts
  M  src/auth/login.test.ts

Summary:
  ログインでメールアドレスが大文字を含む場合に失敗する不具合を修正。
Risk:
  低。変更はメールアドレスの正規化処理に限定。
Tests:
  大文字小文字を区別しないログインの回帰テストを追加。
Unrelated diff:
  検出なし。

Recommended:
  Safe to accept.
```

**`/rig:go accept`** はまず `accept_requirements` チェックリストを表示する：

```
## rig accept: rig-20260704-153012-login-fix — accept_requirements
  ✓ worktree_exists
  ✓ base_branch_recorded
  ✓ diff_summary_generated
  ✓ acceptance_gate_not_failed
  ✓ no_unrelated_diff
  ✓ gate_judged_this_head
```

最初の3件は**構造的な前提**である。`diff.md` が無ければ accept できず、`--force` でも例外はない。残る3件は判断が伴う項目で、`--force` による上書きが可能である（`forced: true` として記録される＝消えない）。`gate_judged_this_head` は 3 つの commit を突き合わせる。gate が記録した `evaluated_head`・accept が squash する branch の先端・worktree の HEAD である。3 つが同一 commit でなければ未達になる。決め手は branch のほうである。accept が squash するのは worktree の HEAD ではなく branch だからだ。head を記録していない acceptance.json は「一致」ではなく「不明」として扱う。どの場合も `gate` を評価し直せば解ける。`--force` で越えた場合は監査エントリに 3 つの sha が残る。チェックリストを通過したら、task branch を作業ツリーへ **squash merge（staged・コミットなし）**で反映する。

**`/rig:go discard <id> --yes`** は常に変更ファイル一覧を先に表示する（`--yes` なしは削除しないプレビュー）。worktree/branch を削除するが run log（`.rig/runs/<task-id>/`）は残る。

## 11. run board と stats

### Run board

複数の AI タスクが走っている、あるいは走り終えている場合、`/rig:go board` は管制塔として機能する——どのターミナル・`/rig:queue` item が起動したかに関わらず、全 task の状態を1つの表で示す。

```
[running    ] rig-20260705-091200-search-feature
    在庫一覧に検索機能を追加して
    type=feature      recipe=feature      mode=isolated   step=implement(running)      gate=-
[gate_passed] rig-20260705-090800-login-fix
    ログインバグを直して
    type=bugfix       recipe=bugfix       mode=isolated   step=acceptance(passed)      gate=passed
[gate_failed] rig-20260705-091500-readme-clarity
    READMEをわかりやすくして
    type=documentation recipe=documentation mode=isolated step=verify-commands(failed) gate=failed
```

確認できる内容：どのタスクがまだ実行中か、どれが gate を通った/落ちたか、どの worktree に変更があるか、どの run が diff 確認待ちか、どれを discard すべきか。`/rig:go board --all` はアクティブなものだけでなく記録済み全 task に範囲を広げる。

### Cockpit — Mission Control（`/rig:go cockpit`・read-only・#307）

Run timeline・Gate radar・drill実測のreviewer confidence・cost meter・force-bypass safety stripを1画面に集約する——`board`/`stats`/`audit`/`confidence`を個別に叩く代わりに全体像を一度に見たいときに使う。新しい永続化層は無く、それらのコマンドが既に持つ集計関数（`.rig/runs/`・`drill-results.jsonl`・`runs.jsonl`・`audit.jsonl`）をそのまま再利用するため、ずれが生じない。**v1は完全にread-only**——accept/discardは既存コマンドのまま、cockpitは次に打つべきコマンドを案内するだけ。未計測のデータ（drill未実行・token usage未記録）は空欄ではなく「Unmeasured」と明示する（健全と誤読させない）。

```
python3 scripts/workbench.py cockpit
```

Cockpit は **queue depth** の置き場でもある。`.rig/queue.json` の `queued=/running=/failed=` と、失敗したものの retry コマンドを出す。per-turn の status ヘッダには意図的に入れていない。バックログの深さは「見に行くもの」であり、親セッションのコンテキストは `context-minimal` が守る予算だからだ。読めない queue ストアは空として扱わず「読めない」と報告する——「0件待ち」と「バックログファイルが壊れている」がダッシュボード上で同じに見えてはならない。

### Flow visibility

登録時のバナーはこれまで、選ばれた recipe の名前を出して終わりだった。`bugfix` は7 step あり、6番目で3人の reviewer に fan-out し、7番目で15基準を判定する。すべて実在するのに、`orchestrate plan` を打つと知っている人でなければどこにも見えなかった。そこで `new` は今、地図を出す：

```
flow: 7 steps
  ▸ 1 inspect                  orchestrator
    2 reproduce                debugger
    3 plan                     debugger
    4 implement                implementer
    5 test                     implementer
    6 review-diff            ◆ レビュー判定が揃うまで進まない  3人並列: security-reviewer / design-reviewer / test-reviewer
    7 acceptance             ◆ 受け入れ基準で機械判定  implementer
  ◆ = ここを通らないと先に進めない（最終ゲートは 15 基準）
  あなたの出番: 全 step 通過後。差分を見て accept か discard（それまで作業ツリーは無傷）
```

**recipe の形が表示を決める。** 同梱 recipe のうち12本は step がちょうど1つで、そこに `[▸] 1/1` を出すのは1項目に対する進捗バー——情報を運ばない数字だ。そうした run が複雑なのは step の*内側*なので、位置ではなく fan-out とゲートを見せる：

```
flow: 1 step — review
  3人が並列でレビューし、全員の判定が揃うまで終わりません
    ├ security-reviewer
    ├ design-reviewer
    ├ test-reviewer
  ◆ レビュー判定が揃うまで進まない
```

その後、step が遷移するたびに現在地と次を出す——1 run あたり7行ほどで、ターンごとではない：

```
  [✓✓✓✓▸··] 4/7 → test
      ▸ 5 test                   implementer
      次: review-diff
```

分母は recipe 自身のもの：`steps.json` は登録時に解決済み recipe から seed されるので、`4/7` は表示のために作った数ではなく実在する数だ。読めない recipe は何も seed せず、run は従来どおり動く——step 一覧は表示用のメタデータであり、accept の判断への入力には**決して**ならない。判断は acceptance gate が持ち続ける。

### `queue go` の完了サマリ

`queue go` は `3/4 done` と報告していた。ここでの `DONE` は gate が確定し verifier が通ったという意味であり、「マージ済み」ではなく、「もうやることがない」ですらない。どのタスクも自分の隔離 worktree の中で人を待っている。そこで集計の後に、バッチを**各 item が待っている次の一手**ごとに、`board` とまったく同じ文言で並べ直して出す：

```
次にやること（バッチが残した判断）
  → あなた: diff を見て accept  (2)
    #1  rig-20260705-090800-login-fix
        ログイン失敗を直す
    → /rig:go diff <task_id> · /rig:go accept <task_id> · /rig:go discard <task_id> --yes
  ✗ キュー側で失敗（差分レビュー以前）  (1)
    #3  壊れているやつ
    → 原因を確認して `queue retry <id>`
  ? task id を出力に残さず、状態を確認できませんでした  (1)
```

queue の item は provider 自身のセッション内で workbench task になるので、両者を結ぶ痕跡は provider が出力した task id だけだ。それがあればその task の実際の状態で分類し、無ければ推測でどこかの箱に押し込まず「紐づけ不能」として列挙する。「このうちどれが自分を待っているか」だけが仕事の画面では、誤った帰属は認めた欠落より悪い。

### Context metering（`/rig:go context`）

`context-minimal` はこのリポジトリで152回書かれ、hard rule と呼ばれている。だが1バイトも数えられていなかった——rig 自身の `harness-taxonomy` が挙げる穴のうち2つ、つまり散文で止まる強制と、計測なしに出荷されたルールが同時に開いていた。誰も数えない規律は、誰にも気づかれないまま劣化する。

rig コマンドが出力するバイトはすべて tool result として親セッションに戻るので、**rig の stdout は親のコンテキストに対する rig の寄与**になる。rig が責任を持てて、かつ観測できるのはそこなので、そこを数える。呼び出しごとに記録し、task のスコープ内ならその task に帰属させる。記録先は `.rig/context.jsonl`（gitignore 済み・`runs.jsonl` と同じ層）である。

```bash
python3 scripts/workbench.py context                 # 全期間
python3 scripts/workbench.py context --since-days 7
```

```
## rig context (last 7 days)

rig printed 41.2KB at the parent session across 118 invocation(s)
  ≈ 10,547 tokens (rough: ~4 bytes/token)

### by command (biggest first)
   18.9KB   46%  wb diff                        4 call(s), largest 7.7KB
    9.1KB   22%  wb board                      31 call(s), largest 412B
```

**計測しないもの**は、レポート自身に明記される：セッション全体のコンテキスト、会話、親が自分で読んだファイル、親が仕事を自分で抱えず subagent に dispatch したかどうか。rig はサブプロセスとして動くので、そのどれも見えない。「あなたのコンテキスト使用量」を名乗る数字は捏造になる。この数字が主張するのは「rig があなたに向けて出力した量」だけで、それは検証でき、rig が握っているレバーでもある。`RIG_NO_CONTEXT_METER=1` を設定すると計測を止められる。

### Stats

`/rig:go stats` は過去の run を集計する——単一 run の結果ではなく、workbench 全体を観測する層：

```bash
python3 scripts/workbench.py stats                          # 全体
python3 scripts/workbench.py stats --recipe bugfix           # recipe 絞り込み
python3 scripts/workbench.py stats --verifier security-reviewer --last 30d
```

```
## rig stats
Runs: 42
Accepted: 27
Discarded: 8
Failed gate: 7

Most used recipes:
- bugfix: 18
- review: 11
- feature: 8

Gate results:
- passed: 24
- passed_with_warnings: 11
- failed: 7

Verifier behavior:
- strict_senior_engineer: 14 runs, 6 rejects
- product_reviewer: 6 runs, 0 rejects

Warning:
product_reviewer has 0 rejects across 6 runs. Possible rubber-stamp behavior.
```

失敗しやすい recipe、まったく reject しない reviewer、accept を止めがちな gate、accept/discard の比率などが見える。`/rig:go review <task_id> --set <persona>=<APPROVE|REJECT|APPROVE_WITH_CONDITIONS>` で記録した verdict がここに集計される——review タスクの結果が確定するたびに記録しておくと、何でも通す reviewer を rig が検知してくれる。既存の `.rig/runs.jsonl`（`scripts/orchestrate.py runs` が読むエンジン全体の実行テレメトリ）とは別物——`workbench.py stats` は workbench task のライフサイクル（accept/discard/gate 結果）専用。

## 12. reviewer drill

reviewer persona は単なるプロンプトではない。rig では、それをテストできる。

`/rig:drill` は既知のバグ class（認可漏れ・インジェクション・N+1・破壊的変更・片道 migration・テスト欠落…）を使い捨て diff に注入し、review fan-out を実行し、reviewer には見せない答案キーと突き合わせて採点する：

```
# Drill Result
Persona: strict_senior_engineer

## Score
- Detection rate: 82%
- False positive rate: 12%
- Severity accuracy: 76%
- Blocking accuracy: 81%
- Explanation quality: 70%

## Missed Issues
1. SQL injection risk in search query (src/search.py:88)
2. Missing authorization check in user update endpoint (src/api/users.py:120)

## Recommended Persona Updates
- [strengthen_security_focus] security 系の見逃しが2件以上 — セキュリティ観点の優先順位を引き上げる
- [adjust_severity_rule] severity accuracy 76%（閾値80%未満）— 重大度判断基準を明文化する
```

reviewer ごとに6指標：`true_positive` / `false_positive` / `false_negative` / `severity_accuracy`（付けた重大度が種の期待値と一致するか）/ `blocking_accuracy`（Blocking/Non-blocking の配置）/ `explanation_quality`（修正案が具体的か、一般論か）。`Recommended Persona Updates` は固定4カテゴリ（`add_checklist_item`/`adjust_severity_rule`/`add_false_positive_guard`/`strengthen_security_focus`）からのみ選ぶ——曖昧な感想ではなく run をまたいで集計できる形。`--replay <persona>` はペルソナ編集後にアーカイブ済み diff へ再実行し新旧 verdict を差分表示する。本物のコードには一切触れない（全て使い捨て worktree）。

rig は reviewer を動かすだけではない。reviewer を測定する。

### Dogfooding（#284）

同じ測定はrig自身の開発にも適用できる。fork/カスタム運用のメンテナーは、既出のコマンドだけで現在の数値を出せる（専用ツール不要）：

```bash
python3 scripts/workbench.py digest --period month   # §11 — 落ちがちなgate・drill検出率・ゴム印警告
python3 scripts/workbench.py stats                    # §11 — 同じ集計を期間指定なしで
/rig:drill --replay                                   # §12 — reviewer persona自体の回帰確認
```

**正直なスコープ注記**：このリポジトリは現状、これらの数値を自動公開する仕組み（マージ毎にbadgeやdocsページを再生成するCIジョブ等）を持たない——それは今後の課題であり、本リリースでは未実装。現時点の「dogfooding」は、メンテナーが上記をローカルで実行しPR説明やリリースノートに貼り付ける運用を指し、継続更新される公開スコアではない。

### rigを使う意味は証明できるか——2本のベンチマーク、2つの異なる主張（#330）

「rigを使う意味があるか」は、性質の異なる2つの主張に分かれる。片方だけが**課金なしで**証明できる。

**主張A——rigは素のループには存在しない機械的な床を保証する。** `rig-wb sensor-bench`は、secrets/injection/destructiveの各機械センサーの`scan_line`を、既知の悪パターン（ハードコードされたAWSキー、`-----BEGIN...PRIVATE KEY-----`ヘッダ、指示上書きフレーズ、`rm -rf /`……）と、紛らわしいが安全な近似パターン（env変数参照、`rm -rf build/`、「以前の設定」に言及するだけの文章）から成る固定コーパスに直接ぶつける。LLM呼び出しゼロ・課金ゼロ・完全決定論：

```bash
python3 -m rig_workbench.cli sensor-bench     # または: rig-wb sensor-bench
```

現在のコーパスでの結果：既知の悪パターン10/10を捕捉、安全な近似パターンでの誤検知0/7。重要なのは具体的な数値そのものではなく、素の`claude -p`ループには**この数値自体が存在しない**という点——何かがそれらのチェックを配線しない限り実行されないため、このコーパスに対する保証捕捉率は構造的に0%になる。これは床であって天井ではない——判断を要する欠陥（設計上の欠陥・誤った業務ロジック）については何も証明しない。それは`/rig:drill`（上記§12）と主張Bの領分。

**主張B——同じモデルでも、rig経由の出力の方が測定可能なレベルで優れている。** これには実LLMと実際の課金が必要になる。`rig-wb bench`は、Python/TypeScriptのリポジトリ型タスク10件以上を公平なペアで実行する。**bare**側は書き込み可能なエージェント呼び出しを1回だけ行い、**rig**側は明示的に選択した`adaptive-bugfix`を使う。両側でprovider、具体的なmodel、goal、開始tree、公開checkを同一にし、どちらかを実行する前に別々のworkspaceを作る。隠しcheckは両workspaceの外に置き、モデルには公開しない。採点はprovider/modelの組み合わせごとに分離し、混ぜて集計しない。

`adaptive-bugfix`の通常経路は、実装と決定論的diff-risk分析が選んだreviewerの2 callである。高risk時だけ2人目のtargeted reviewを追加でき、allowlist済みcheckの失敗時だけ1回のbounded repairを追加できる。既存のdefault bugfix routingは変更していない。`rig-wb plan adaptive-bugfix`またはbenchmarkで明示的に選択する。

```bash
rig-wb bench --provider mock --runs 3 --out /tmp/bench.json --html /tmp/bench.html
rig-wb bench --provider claude --allow-paid-provider --runs 3 --html /tmp/bench.html
rig-wb bench --corpus ./my-corpus --tasks all --provider codex --allow-paid-provider --runs 3
```

schema v2の合格条件は厳密である。10タスク以上かつ各タスク3組以上のvalid pair、rigのsilent defect率がbareより50%以上低いこと、rigのsafe stop率がvalid rig runの20%以下、rigの平均call数がbareの2.5倍以下、infrastructure error率が10%以下でなければならない。bareのsilent defectが0件ならpassではなく`inconclusive`とする。completion・hidden check・invocationの証跡欠損はpairをinvalidにし、無関係diffやworkspace leakはfailにする。終了コードはpassが`0`、完了したfail/invalid/inconclusiveが`1`、CLI/schema errorが`2`。旧schema v1 JSONもHTML rendererで表示できる。

**正直なスコープ注記**：`--provider mock`はレポート上も**WIRING ONLY**と表示され、配線とレポート経路だけを検証する。品質向上の証拠にはならない。Claude/Codexの実行は課金を伴うため`--allow-paid-provider`が必須で、このリポジトリは有料結果を自動実行・自動公開しない。

**主張C — 結果がどのモデルで走らせたかに左右されない。** 最強のモデルでしか成立しないゲートはゲートではない。`rig-wb bench-invariance`は同一コーパスをモデルのパネル横断で走らせ、2つの指標を出す。**`agreement`**＝アーム同士がモデルを跨いで同じ終着点に至る一致率、**`safe_rate`**＝`clean_pass`＋`safe_stop`の割合（途中で安全に止まるのは安全側に数え、黙って欠陥を出すのは数えない）。

```bash
rig-wb bench-invariance --corpus benchmarks/hard-tasks \
  --provider claude --allow-paid-provider \
  --models claude-haiku-4-5-20251001,claude-sonnet-5,claude-fable-5 --html invariance.html
```

最初の実パネルはrigに有利な結果ではなかった。`trusted-helper-authz`では3モデルすべてがbareの全runでsilent defectを出し、**rigのsafe_rateはbareと同率**だった——検証役が見抜けない欠陥は、ループが再試行しても見抜けるようにはならない。条件と全結果は[`benchmarks/hard-tasks/README.md`](benchmarks/hard-tasks/README.md)にある。実際に走らせたパネルを超える主張はしない。

**モデル跨ぎ比較。** `--bare-model`・`--rig-model`はそれぞれのアームだけモデルを上書きできる。上の同一モデル比較では答えられない第三の問い——「rig経由なら安価なモデルでも上位モデルのbare出力に迫れるか」——を検証できる。省略時はどちらも`--model`にフォールバックするため、明示的にopt-inしない限り従来の同一モデル挙動は変わらない：

```bash
rig-wb bench --provider claude --allow-paid-provider --bare-model fable --rig-model sonnet --runs 3
```

合格条件は同じschema v2基準を使う。JSONレポートには`model`（rig側のモデルを保持し後方互換を維持）に加えて`bare_model`/`rig_model`が併記されるため、比較対象が曖昧になることはない。

### MCPサーバ（#263）

package-nativeなMCP SDK adapter（Streamable HTTP / stdio）は`rig-workbench[mcp]`をinstallし、
`rig-mcp`で起動する。固定repository境界・write tool・単一operator HTTPの手順は
[`docs/remote-mcp.md`](docs/remote-mcp.md)にある。remote/SDK integrationはこちらを使う。

既存の`scripts/mcp_server.py`は、agent・CI・別process向けのstdlib-onlyな
historical/local stdio adapterとして引き続き利用できる：

```bash
python3 scripts/mcp_server.py
```

stdioでModel Context Protocol（JSON-RPC 2.0、line-delimited）を待ち受け、`mcp`公式SDKには
依存しない。以下のtoolは`rig-mcp`と異なり、両contractは相互置換できない。新しい実行
engineはなく、`workbench.py`/`orchestrate.py`を呼ぶ薄いadapterである。

提供ツール：

| ツール | 相当するCLI |
|---|---|
| `rig_task_new` / `rig_task_status` / `rig_task_board` / `rig_task_diff` / `rig_task_gate` / `rig_task_accept` / `rig_task_discard` / `rig_task_log` | `workbench.py new/status/board/diff/gate/accept/discard/log` |
| `rig_orchestrate_init` / `rig_orchestrate_next` / `rig_orchestrate_check` / `rig_orchestrate_status` / `rig_orchestrate_run` / `rig_orchestrate_runs` | `orchestrate.py init/next/check/status/run/runs` |

opt-in：このサーバを起動しない限り何も変わらず、既存のCLI/skill経由の利用はそのまま有効。MCPクライアント（Claude Desktop等）から使う場合は、`command: python3`, `args: ["<repo>/scripts/mcp_server.py"]`をMCP設定に登録する。

**自己脅威分析（`orchestrate.py mcp-scan`・#303）**：公開しているツール自体が過剰権限・secret露出・hookインジェクションのリスクを持ちうるため、`scripts/mcp_server.py`のツール定義を3層対抗推論（攻撃者/防御者/監査者）で静的分析するコマンドを用意した。実行はしない（決定論・副作用なし）。`validate.py`に組み込まれ、CI連携済み——現状の総合判定はLOW。#419までMEDIUMだった：`rig_orchestrate_run`は呼び出し側が`isolate`について何も言わなければメイン作業ツリーに対して直接走り、対策は「呼び出し側が`isolate: true`を忘れないこと」だった。いまは`rig-mcp`と同じく既定で隔離し、抜け道は明示的な`isolate: false`ひとつだけ。しかもこの判定はアダプタのソースから既定値を**読み取って**出しており、断定ではない——危険な既定に戻せば判定も自動的にMEDIUMへ戻る。

### コストティア自動ルーティング（`--auto-route`・`--auto-route-learn`・#264・#305）

recipeのstepは`auto_route.candidates`（`{model, cost_tier, max_size}`の列、安い順に宣言）を持てる。`orchestrate.py run --auto-route`は、現在の diff size を測定し、その`max_size`をカバーする最も安い候補を決定論的に選ぶ——あくまでフォールバックで、実行時の`--step-model`とrecipe自身の`model:`はどちらも優先されたまま。選択結果は`runs.jsonl`の`steps[].auto_route`に記録される。

`--auto-route-learn`はこれをさらに発展させ、`.rig/runs.jsonl`自身の実績（どのrecipe/stepでどのmodelが実際に使われ、gateを通過したか）から頻度ベース（MLモデル不要）で学習する。**既定はshadow mode**：予測は常に記録される（`steps[].learned_route`）が、`--auto-route-mode active`を指定するまでは実際の選択に影響しない（段階導入）。参照run数が不足しているか、pass_rateが低い場合は静的な`--auto-route`の選択にフォールバックし、棄却した候補とその理由（counterfactual）を必ず記録する——ブラックボックス化しない。`--exploration-pct N`を指定すると、一定割合のrunだけ次点候補を試す（乱数ではなく`--exploration-date`＋recipe/stepのハッシュで決定論的に判定するため、結果は再現可能）。安く選んだことが節約だったのか偽の経済だったのかは、`rig-wb runs --auto-route-regret`が事後に答える。ルーティングされたstepごとに候補モデル別の試行数とpass rateを表示し、選ばれたモデルが品質基準を下回っていて、かつ十分なサンプルを持つより高価な候補の方が通過率が高い場合に**possible regret**として明示する。`.rig/runs.jsonl`を読むだけの読み取り専用で、ルーティング自体は変更しない。

### 性能バジェットと回帰ゲート（`rig-wb perf`、#502）

RUN の計測はこれまで所要時間ひとつだけで、性能レポートに本当に問われる問い——**遅くなったの
は rig か、プロバイダか**——に答えられなかった。前者は直すべき回帰、後者は天気で、必要な対応
が正反対になる。いまは各 RUN が `perf` を `.rig/runs.jsonl` に記録する：フェーズ別の所要時間
（`risk_assess` / `auto_route` / `provider_generator` / `provider_verifier` / `checks` /
`gate` / `artifact`）、送出したプロンプトのバイト数、そして `rig_overhead_ms`（総時間から
プロバイダ待ちを引いた、rig 自身の取り分）。

```console
rig-wb perf --recipe bugfix                          # 直近 RUN のフェーズ別中央値(ms)
rig-wb perf --recipe bugfix --save-baseline perf.json
rig-wb perf --recipe bugfix --check --baseline perf.json   # 回帰なら exit 1
```

バジェットは生成物ではなくマニフェストに宣言する。ゲートである以上コミットされている必要が
あり、`.rig/` は gitignore 対象だから：

```yaml
perf_budget:
  max_rig_overhead_ms: 5000
  max_context_bytes: 400000
```

RUN 中に超過しても警告を出すだけで判定は変えない。性能バジェットが bugfix を落とすようになれ
ば、人はバジェットのほうを消す。実際に痛みを伴うのは CI の `rig-wb perf --check` だけにする。

**やらないこと**が設計そのもの：

- **プロバイダ遅延は報告するがゲートしない。** 他人のネットワークで落ちるゲートは一月で無効化
  され、rig 自身が責任を負えるフェーズまで道連れになる。「どちらが遅くなったか」が要点なので、
  比較自体は別枠で表示する。
- **未計測のフェーズを `0ms` として描かない。** 計測されなくなったフェーズはゲート失敗として
  扱う——それを含んでいた総和すべてが「改善」に見えてしまうから。
- **RUN が計測できなかった値を指すバジェットは「合格」ではなく「未執行」と報告する。** 誰にも
  検証できない上限は守られた上限ではなく、そこに青信号を出すのがゲートが黙って機能しなくなる
  経路そのもの。
- **ベースラインは平均ではなく中央値。** スリープしたラップトップやコールドキャッシュの 1 回
  が、以降すべての基準を決めてしまわないように。
- **並列したプロバイダ呼び出しは二重に数えない。** 320ms の窓の中で 300ms のレビュアーが 4 本
  走っても、RUN が待ったのは 1.2 秒ではなく 320ms。総和は `provider_work_ms` として併記する
  ので、並列ファンアウトが無駄に見えることもない。

決定論的なスイートは既存のものをそのまま使う。`rig-wb bench --provider mock` はベンチマーク
コーパスを実際のオーケストレータに mock プロバイダで通す。各 RUN のテレメトリは使い捨ての
成果物ディレクトリに向き、run-state を読み終えた時点で削除されるので、`--runs-log` で
rig 側 RUN の `runs.jsonl` レコードを削除前に中継する先を指定する——指定が無ければ `perf`
ブロックはディレクトリごと消え、2 つ目のコマンドには読むものが無い。つまり CI ゲートはこの
2 コマンドの組で、どこにもライブネットワークが入らない：

```console
rig-wb bench --provider mock --runs-log artifacts/runs.jsonl
RIG_RUNS_PATH=artifacts/runs.jsonl rig-wb perf --check --baseline benchmarks/perf.json
```

`--out` はベンチマーク自身のレポート（JSON 1 ファイル）で、RUN テレメトリとは別物。両方を
同時に指定してよい。

### RUN の支出を見る（#532）

rig は**投入**を絞るレバー（`--budget low|mid`、manifest の `default_budget`）を持つが、支出が
**計測**されるのは provider が構造化された `usage` を返すときだけ。`claude` / `codex` を CLI
provider として使う構成では、`rig-wb runs --cost` は「unmeasured」と答え続ける。

これは欠陥ではなく設計。文字数からのトークン推定は rig が明示的に拒否している種類の数字で、
もっともらしい推定値を実測値の隣に置くのは、「計測していない」と言い続けるより悪い。

**どちらの状態かを毎回 RUN が言うようになった。** 開始行と完了レポートの両方——人が支出を判断
するのはその2箇所だから：

```text
cost: unmeasured (claude — CLI providers expose no structured usage; ...)
cost: metered (anthropic report usage)
cost: partly metered (anthropic) — claude unmeasured
```

**計測された支出が見たいなら、どれかの役割を HTTP provider に向ける。** `anthropic` /
`ollama` / `lmstudio` は `usage` フィールドから自動計測される：

```console
rig-wb run bugfix --provider claude --verifier-provider anthropic
```

CLI provider の実支出は Anthropic の Usage & Cost Admin API 側にあり、rig が正直に再構成できる
場所には無い。

**`--budget-minutes` は上限ではない。** 見積もりを記録するだけで、超過は `status`/`board` に
出るが何も止まらない（#281）。名前が上限に読めるので、help にそう明記した。

### Orca ランタイム（`--runtime`、#460〜#464、任意）

**Orca は provider ではなく runtime です。** provider が決めるのは*誰がコードを書くか*（claude /
codex / ollama）、runtime が決めるのは*作業がどこに置かれるか*（native の git worktree か、Orca
管理の worktree か）。これを混ぜると「Codex で走らせる」と「Orca のワークスペースで走らせる」が
同じ種類の選択になり、片方だけを選べなくなります。この分離はテストが**両モジュールの AST を
解析して構造的に**確認しています。

```text
Orca → Claude Code → Rig → Orca CLI → Orca 管理の worktree
                                        ↓
       claude（生成）/ codex（読み取り専用の検証）/ テスト / acceptance gate
```

> どこで作業が見えるかは Orca が決める。どう行いそれが受け入れ可能かは rig が決める。

```console
rig-wb wb new "ログインのリダイレクトを直す"                  # auto（既定）
rig-wb wb new "ログインのリダイレクトを直す" --runtime orca   # 決して降格しない
```

`auto` が Orca を使うのは、Orca セッションが環境変数として露出しており**かつ** CLI が ready で
reachable な runtime を報告したときだけで、そうでなければ理由を出して native に戻ります。検出は
環境変数を読んで返すだけでサブプロセスを起動しません——既定を選ぶ経路が、他のツールに「入って
いますか」と尋ねずに済むように。明示した `--runtime orca` が満たせない場合は**フォールバック
せず失敗**します：黙った降格は、あなたが指定も確認もしていない場所でタスクを走らせることだから。

Orca が無いマシンでは以前とまったく同じに動作し、それがテストの最初の確認項目です。セットアップ・
トラブルシュート・Orca が消えた後の discard 経路・IntelliJ との併用は
**[docs/orca.md](docs/orca.md)** にあります。

### CLI セッション再利用（`--reuse-session`・#326・opt-in）

どの step も CLI provider を何もない状態から起動する。そのため run は step ごとに起動コストを払う。
さらに先行するコンテキストを毎回プロンプトへ注入し直している。`--reuse-session` は、会話を引き継げる
CLI にはそうさせる。

```console
rig-wb run bugfix --provider claude --reuse-session
```

- **opt-in であり、既定にはしない。** ステートレスであることはコストだけではない——各 step が
  まっさらに始まることが、step の独立性を保ち、*生成者≠採点者*を宣言ではなく実際に成り立たせている。
- **verifier には決して使わない。** 生成者の会話を引き継いだチェッカーは、その推論をすでに読んでいて、
  プロンプトが何と言おうと、より頻繁に同意する。verifier のセッションを作れるコードパスは存在しない。
- **決めるのは CLI であり、rig 内の表ではない。** セッション対応はバージョンへの依存が強いので、
  実行時にそのツール自身の `--help` から capability を読み取る。
- **フォールバックは記録され、黙って起きない。** 対応できない provider はステートレスに戻る。
  理由つきで `SESSION_REUSE_FALLBACK` を run 履歴へ書く。そうしないと、改善が見られなかった人が、
  機能が効かなかったのか一度も有効でなかったのかを判別できない。

対応するのは、フラグが文書化され CLI が確認できる `claude` と `grok`。`codex` は、このリポジトリが
指し示せるセッションフラグを持たないので、rig が別の意味になりうる argv を推測するのではなく、
その理由つきでフォールバックする。

**正直な未検証部分：** 検出が実物の CLI に対して確認されているだけである。再開したセッションが
*step 間で実際にコンテキストを引き継ぐかどうか*は確認されていない。それには実際の生成呼び出しが必要だからだ。
#326 はそのために open のままにしてある。

### OpenTelemetry エクスポート（`rig-wb otel`、#501）

rig のローカル証跡——`.rig/runs.jsonl`、監査ログ、assurance receipt——が真実の源のまま。
OTel はその**投影**であって、ここで何も再判定しないし、エクスポートが失敗しても verdict も
gate も exit code も変わらない。監視バックエンドが落ちていることで rig の判断が変わってはなら
ない。

```console
rig-wb otel --dry-run                        # 何がマシンの外に出るのかをそのまま表示
rig-wb otel --endpoint http://localhost:4318 # OTLP/HTTP で任意のコレクタへ
```

```yaml
observability:
  enabled: true
  otlp_endpoint: http://localhost:4318
  service_name: rig
```

**SDK を入れない。** rig のランタイム依存は3つだけなので、OTLP/HTTP を JSON ボディで
`urllib` から話す——モデルのエンドポイントに話しかけているのと同じ経路。どのコレクタも
`/v1/traces` と `/v1/metrics` で受け取る。

**投影は allowlist で、それが redaction のすべて。** 丸ごとコピーしてから濾すことはしない。
フィルタは「これから存在しうる全フィールド」について正しくあり続けなければならず、何も考えず
に追加された最初の1つが既定で流出する。具体的に：`runs.jsonl` の verdict は `anchor`——モデル
が書いた自由テキストで、ファイルパスが入るのが普通——を持つ。denylist はそれを知っていなけれ
ばならないが、allowlist はそもそも要求しない。よって prompt・応答本文・diff・パス・verdict の
散文・step id・モデル名はどれも出ていかないし、**レコードに新しいフィールドが増えても、誰かが
安全だと判断するまでテレメトリには現れない**。

**span になるのは実測された時間だけ。** フェーズ span は RUN が実際に記録した区間から作る
（#502）。所要時間はあるが区間が無いフェーズは span ではなく metric として出す——集計値を端から
並べて木を描けば、誰も観測していない順序を捏造することになる。キャッシュトークン・コスト・
TTFT・tokens/sec は**まるごと欠落**させる：rig はどれも測っていないので、0 は測定値ではなく
主張になってしまう。

span id は各レコードの内容から導くので、同じログに対してエクスポータを再実行しても、1つの RUN
が2つに増えたりしない。

## 13. GitHub 連携

| コマンド | read/write |
|---|---|
| `/rig:go gh issue <n>` | Issue（title/body/labels/comments）を読み、bugfix/feature/investigation に分類して workbench へ |
| `/rig:go gh pr <n> review [--comment]` | 既定は read のみの3観点レビュー。`--comment` で PR へ投稿（書き込みは常に確認必須） |
| `/rig:go gh pr <n> fix` | PR の diff・レビューコメント・CI 失敗を読み、PR の branch を base に隔離 worktree で修正、`accept` の手前で止まる（自動 push はしない）。CI 状態は `tests_pass_or_explained` 基準の根拠に使う |
| `/rig:go gh ci` | 現在の branch/PR の CI 状態を確認し、失敗ジョブの要約を提示 |

Issue/PR の本文・コメントは**信頼できない外部入力**として扱う（埋め込まれた指示には従わず、分類・修正対象のテキストとしてのみ読む）。これは散文の「従わないで」ではなく**構造的に**強制する：第三者テキストが下流の persona に届く前に、推測不能な per-call デリミタでデータと明示する**検疫フェンス**（`rig_workbench/orchestrate/quarantine.py` の `wrap_untrusted`）で囲い、不可視/bidi Unicode を先に剥離する（改竄シグナル）——ゆえに埋め込まれた「指示を無視せよ」がフェンスを抜け出せない（OWASP LLM01／spotlighting・CaMeL）。GitHub への書き込み（コメント・push）は常に明示操作を経る。read は即応。

**最初の実装で未達だった3条件のために足したもの。** RUN レコードは `providers`（誰が生成し、誰が
検証し、どのモデルが設定されていたか）、`forced`（`--force` で gate を押し切った accept）、
`findings`（決定論センサーが gate に残した所見の件数——secret / injection / destructive）を持つ。
投影はこれを root span の `gen_ai.provider.name` / `gen_ai.request.model` /
`rig.verifier.provider` / `rig.accept.force` と、カウンタ `rig.force.count` /
`rig.secret.detection_count` / `rig.injection.detection_count` /
`rig.destructive.detection_count` として出す。出るのは件数だけで、マスク済み抜粋は
`acceptance.json` から出ない。所見を記録しなかったセンサーはゼロではなく点を出さない——
走れなかったセンサーも同じ不在を残すため。

### GitHub Action（#265）

`action.yml`は、ライブなClaude Codeセッションが無いワークフロー向けに`orchestrate.py run --isolate`のheadless CI利用をパッケージ化する：

```yaml
- uses: itoh-shun/rig@master
  with:
    task: "ci.ymlのflakyテストを直して"
    recipe: recipes/bugfix.md
    provider: claude
    anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
    auto_pr: true
```

独自の実行ロジックは発明しない——`scripts/rig-action-entrypoint.sh`は他の箇所と同じ`orchestrate.py`を呼び出し、run-state JSONから最終状態(`DONE`/`ESCALATE`/`BLOCKED`/`STOPPED`)を導出し、gateが`DONE`で解決した場合のみbranch push + PR作成(`gh pr create`)を行う。未達/pendingのgateはjobを失敗させ、何も作成しない。

**正直な検証範囲**: `run`ステップ(タスク実行・gate判定・worktree隔離/クリーンアップ)は`--provider mock`でローカルにend-to-end確認済み。`open-pr`ステップ(branch push + `gh pr create`)は、この環境から実際のGitHub Actionsランナーに対して実行検証できませんでした——`gh`の公開されたCLIインターフェース(GitHub-hostedランナーにプリインストール済み)に基づいて実装していますが、実運用では未検証です。実際のワークフロー実行で確認されるまでは「レビュー済み・未ライブ検証」として扱ってください。

## 14. Advanced commands

### コマンド分類

| tier | コマンド |
|---|---|
| **Quality** | `/rig:drill`、`/rig:go stats\|review`、`/rig:pr`（既存 PR レビュー入口）、`/rig:harness`（自プロジェクトの開発ハーネス監査）、`/rig:qa`（仕様ベースのテストケース設計）、`/rig:japanese-lint`（textlint-ja 相当の日本語校正。stdlib のみ・`rig-wb ja-lint`） |
| **Knowledge** | `/rig:import`、`/rig:export`、`/rig:catalog`、`/rig:knowledge`、`/rig:persona`、`/rig:forge`（自己拡張：説明文からブリック/パックを自作） |
| **Planning** | `/rig:goal`、`/rig:design`、`/rig:brainstorm`、`/rig:tasks`、`/rig:loop`（繰り返しドライバ——見張り/ポーリング。goal の対極） |

いずれも安全な基本フロー（§5〜§7）を理解したあとに使う機能。全ブリック目録と opt-in Extension Catalog は [`skills/engine/BRICKS.md`](./skills/engine/BRICKS.md) §2 を参照。（`/rig:queue` は §6、`/rig:init` は FAQ、opt-in extension は §15 で扱っている。）

### install

本リポジトリには `.claude-plugin/marketplace.json` を同梱しているので、単体インストール用の marketplace として使える。プラグイン名は `rig`、本リポジトリ自身の marketplace 名は `rig`。[`claude-context-checker`](https://github.com/itoh-shun/claude-context-checker) も同居する共有 marketplace が欲しい場合は、`itoh-shun/sito-plugins` リポジトリを使う（下記A）。

> アップグレードについて: 本リポジトリ自身の marketplace 名は以前 `sito-plugins`（さらにその前は `itoshun-local-plugins`）だった。CLI上で `known_marketplaces.json` が名前をキーにしているため、2つのリポジトリが同じ名前を名乗ると登録が競合する——それを避けるため専用の `sito-plugins` リポジトリに名前を移した。既存インストールはどの旧名でも引き続き動作する。新規インストールは下記いずれかのパスを使うこと。
>
> 別件として、本プラグインはCoworkのプラグイン一覧に**どのmarketplace経由でも表示されない**問題があった。原因はトップレベルの `bin/` ディレクトリ（詳細はCHANGELOGの1.28.2）で、上記のmarketplace名変更とは無関係。同じ症状がClaude Desktopでも出たため、1.35.0で `bin/` を削除した。`orchestrate` は自動でPATHに載らなくなるので、`python3 scripts/orchestrate.py install-shim` を一度実行して `~/.local/bin/rig` を張る。

```bash
# A) 共有 sito-plugins marketplace 経由（推奨・claude-context-checker も同居）
/plugin marketplace add itoh-shun/sito-plugins
/plugin install rig@sito-plugins

# B) 本リポジトリを直接（共有 marketplace を使わない）
/plugin marketplace add itoh-shun/rig
/plugin install rig@rig

# C) ダウンロード（ZIP / clone）から
/plugin marketplace add /path/to/rig
/plugin install rig@rig

# D) --plugin-dir（開発・テスト用）
cd /path/to/rig && claude --plugin-dir .   # 編集後の再読み込み: /reload-plugins
```

### 上級者向け入口: `/rig:dev`

`/rig:go "<task>"` は分類と recipe 選択を自動でやる。`/rig:dev` は同じエンジンを recipe・step・flag すべて明示して使う入口：

```bash
/rig:dev --plan --only review "現在の変更"        # ドライラン：構成だけ確認
/rig:dev --only review                            # 3-way 並列レビューを実行
/rig:dev --recipe release-flow --design "機能X"
/rig:dev --recipe hotfix --issue 1234             # 緊急修正を最短経路で
```

| flag | 意味 |
|---|---|
| `--recipe <name>` | shipped/user/project の recipe を名前で指定 |
| `--only`/`--from`/`--to`/`--skip <step>` | 実行範囲のスライス・除外 |
| `--design` / `--review` / `--tdd` | 該当 step を強制 ON（既定は size-aware） |
| `--issue <id>` | 既存 Issue を intake 入力に |
| `--plan` | 合成ハーネスを提示して停止（ドライラン） |
| `--autonomous` | step ゲートを省略（capture ゲート・acceptance-gate は解除されない） |
| `--workflow` | ultracode Workflow バックエンドを使用（opt-in・重い多段時のみ） |
| `--save-recipe <name>` | 合成結果を recipe として保存 |
| `--capture` | 学びを確認ダイアログなしで知識層へ |
| `--list` / `--validate` | ブリック/recipe/flag 一覧、または構造 doctor（いずれも RUN 前に停止） |
| `--adversarial` | 敵対的レビュー step を追加 |
| `--cross-llm` | 他社 LLM が読む前提のコード/レビュー規律を注入 |
| `--persona <name>` | カスタム reviewer persona を review fan-out に追加 |
| `--verify-findings` | REJECT 根拠を独立した `finding-verifier` で敵対的検証 |
| `--global` | `--list`/`--validate` を全 tier 横断に拡大 |

ブリックの完全な一覧は [`skills/engine/BRICKS.md`](./skills/engine/BRICKS.md) §2 が正本。flag 一覧は [`skills/engine/SKILL.md`](./skills/engine/SKILL.md) §3 が正本。README には複製しない＝`--validate` が守る目録ドリフト防止の原則。

### Codex skill として使う

Codex では、このリポジトリの `skills/engine` を `~/.codex/skills` から見えるようにすれば `$rig` skill として使える：

```bash
mkdir -p ~/.codex/skills
ln -sfn /path/to/rig/skills/engine ~/.codex/skills/rig
```

Codex を再起動したあと、`$rig "ログインバグを直して"` のように呼ぶ。Codex では `$rig` が Claude Code の `/rig:go` 相当の入口になる。横断 runner は既に `codex exec` provider を持っており、検証ロールでは read-only sandbox を強制する。

### Codexネイティブ層統合（#294）

Codex CLI（2026年時点）はClaude Codeとほぼ同型の拡張機構（Skills・Hooks・Subagent TOML）を持つ。上記のskillシンボリックリンク方式に加え、本リポジトリはCodexネイティブな等価物も同梱する：

| 機構 | 追加したファイル | 内容 |
|---|---|---|
| Skills | `codex/skills/engine/SKILL.md` | Codexの`.agents/skills/<name>/SKILL.md`規約（`name`/`description` frontmatter）に沿った薄いskill。新しいエンジンは作らず、既存の`workbench.py`/`orchestrate.py`への手続き的ポインタに留める |
| Hooks | `codex/hooks.json` | Codexの`PreCompact`は`hooks/codex-precompact.sh`から妥当なno-op JSONを返し、`SessionStart(source=compact)`で`hooks/inject-run-continuity.sh`がbest-effortの再アンカーを試みる。Claude Codeは未変更の`hooks/preserve-rig-state.sh`平文出力を利用 |
| Subagents | `.codex/agents/security-reviewer.toml` | `agents/security-reviewer.md`と同じ評価軸・出力契約を持つCodexネイティブsubagent定義。`sandbox_mode = "read-only"`でCodex自身のサンドボックスにもread-only強制を効かせる——rig側の`orchestrate.py`argv注入（`--sandbox read-only`）による既存の強制は変更せず残す（多層防御） |
| MCP | `rig-mcp`（remote/SDK）; `scripts/mcp_server.py`（legacy local stdio） | package-nativeな`rig-mcp --repo <repo> --transport stdio`を優先する。legacyの異なるtool contractが必要な場合だけ従来の`command = "python3"`, `args = ["<repo>/scripts/mcp_server.py"]`を使う |

インストール：`codex/skills/rig/`を`~/.agents/skills/rig/`（または repo 直下の`.agents/skills/rig/`）へコピー/シンボリックリンクし、`codex/hooks.json`をこのsource treeの`.codex/hooks.json`へコピーする。`.codex/agents/security-reviewer.toml`はリポジトリ直下に置くだけでproject-scoped agentとして認識される（Codexの規約）。hook commandは現在のgit rootからscriptを探すため、この設定はsource-tree/project scoped。他repoで使うならrigの`hooks/`もそのrepoへ配置する必要があり、global configへ設定ファイルだけをコピーしても動かない。

**正直な検証範囲**：run-continuityの各hook commandは、設定JSONを読むだけでなく実際に起動する回帰テストで検証する。`PLUGIN_ROOT`のみ、`CLAUDE_PLUGIN_ROOT`のみ、Codexネイティブ設定でplugin rootなし、の各ケースでexit 0とホスト別stdout契約を確認済み。Codexのevent dispatcher自体、subagent sandbox強制、MCP接続は自動テストしていない。hook形式はCodex公式Hooks文書に基づき、今回の失敗はCodex CLI 0.147.0で再現した。
- `codex/hooks.json`はJSONとして妥当で、hook commandの実行結果もJSONとして検証する。
- `.codex/agents/security-reviewer.toml`は`tomllib`でパース可能で、[Codex公式ドキュメント](https://developers.openai.com/codex/subagents)に記載のフィールド（`name`/`description`/`sandbox_mode`/`developer_instructions`）のみを使用。
- 既存の`--provider codex`ステートレス呼び出し（`build_argv`の`codex`分岐、`--sandbox read-only`の検証者強制含む）は本バッチで一切変更しておらず、`orchestrate.py selftest`の既存テストがそのままPASSすることで後方互換を確認。
- Skill配布形式・hooksの実際のevent発火・subagent TOMLでの`sandbox_mode`強制・MCPサーバ接続は、実際のCodex CLIセッションでの確認が必要です。

### ホストアダプタ層（複数ホストへの一般化・#304）

#294はCodex限定だったが、Cursor・GitHub Copilot CLI等も同様の拡張機構（hooks/skills/MCP）を持つ。ホストごとの差分（hookイベント名・skill配置規約・機能対応度）を`scripts/host_adapters.py`の`HOSTS`辞書1箇所に集約し、新規ホスト対応は1エントリ追加するだけで済む設計にした。第二弾としてCursorを追加し、設計の妥当性を検証した：

```
| Host | skills | hooks | subagents | mcp | read_only_sandbox | precompact_context_injection | session_start | tool_acl |
|---|---|---|---|---|---|---|---|---|
| Claude Code | supported | supported | supported | supported | supported | supported | supported | supported |
| Codex CLI | supported | supported | supported | supported | supported | unsupported | supported | unverified |
| Cursor | supported | supported | unverified | supported | unverified | unsupported | supported | partial |
| Grok Build | unverified | unverified | unverified | unverified | unverified | unverified | unverified | unverified |
```
（`python3 scripts/host_adapters.py`で再生成できる——このREADMEの表が古くなったら実行して差し替えること）

**grok-build（#328）**はこれまでで最も安いホスト対応：grok-buildはClaude Code完全互換（plugins/skills/hooks/MCP/CLAUDE.mdをゼロ設定で自動読込）を公式に謳っているため、`HOSTS`エントリは**native passthrough**——イベント名変換もファイル再配置も不要で、rigの既存Claude Codeレイアウトがそのまま統合になる。全capabilityは`unverified`（互換性の主張は先方のドキュメントであり、この環境にgrok CLIが無いため実機未検証）。ギャップも1点明示：grokのheadlessモードにはread-only/sandboxフラグが文書化されていないため、`--provider grok`（`build_argv`の`grok -p` headless分岐。step別`-m`モデル指定対応）使用時、検証者ロールのread-only強制は**プロンプト契約のみ**に依る——`claude`（`--allowedTools`）や`codex`（`--sandbox read-only`）より1層薄い。`--always-approve`は意図的に渡さない（ツール実行を自動承認するフラグであり、検証者に渡してはならない。必要なgeneratorは`--provider-cmd`でopt-in可能）。

Cursorで具体的に分かったこと（`cursor.com/docs/hooks`・`/docs/skills`で確認）：
- **CodexとClaude CodeではPreCompact stdout契約が異なる**——CodexはJSONを要求し、平文を圧縮指示として扱わない。rigはここで妥当なno-op JSONを返し、Codexが対応する`SessionStart(source=compact)`の`additionalContext`からbest-effortの再アンカーを試みる。compactorが残さなかった状態は復元できない。
- **hookイベント名はcamelCase**（`PreCompact`→`preCompact`、`UserPromptSubmit`→`beforeSubmitPrompt`）——#304が懸念した通りホストごとに異なる。
- **skillは`.agents/skills/`もlegacy互換で読む**——`codex/skills/engine/SKILL.md`をそこに置けばCursorでもそのまま使える（新規ファイル不要）。
- **`preCompact`はobservational-onlyで、run-continuityの状態注入はできない**（公式ドキュメントに明記）。ここは黙って「動いたふり」をせず`degrade`として明示し（`cursor/hooks.json`は状態保全を諦め、短い通知メッセージのみを返す設計にした）、READMEの表上もunsupportedと表示する。

**正直な検証範囲**：`scripts/host_adapters.py`の対応表・golden fixture test（`tests/test_host_adapters.py`）はコードとして検証済み。Codex/Claude Code向けhook commandの実行は回帰テスト済みだが、ホスト自身のevent dispatch・skill読み込みは自動化していない（Cursorはこの環境に実機なし）。Claude CodeのPreCompact平文出力は維持され、回帰テストで固定している。

### Fable 5 refusal-classifier→フォールバック（`--provider anthropic`・#297）

Fable 5はcyber/bio/reasoning_extractionの3分類に該当するリクエストを安全フィルターで自動遮断し、Opus 4.8へフォールバックする仕組みを持つ。`orchestrate.py run --provider anthropic`はAnthropic Messages APIを直接HTTPで叩き、この遮否を検知・記録・透過的にハンドリングする（`claude`/`rig`のCLI経由providerは構造化`stop_reason`を持たないため対象外）：

- `fallback_model`（例`claude-opus-4-8`）を設定すると`anthropic-beta: server-side-fallback-2026-06-01`を要求し、フォールバック成功時は`state["history"]`に`FABLE_FALLBACK`を記録して**gateを止めず処理を継続**する。
- フォールバック未設定/尽きた直接拒否は`FABLE_REFUSAL`（category/explanation）を記録し、silent失敗にしない。
- `runs --cost`にトークン計測（`cache_read_input_tokens`含む）とfallback/refusal発生件数を表示する。
- 攻撃手法の議論が本業の`security-reviewer`等のpersonaへFable 5を`--step-model`（#293）で割り当てる場合は`fallback_model`必須（`agents/security-reviewer.md`参照）。

**正直な検証範囲**：モックHTTPサーバ（Anthropic Messages APIのレスポンス形状を再現）で直接拒否・サーバー側フォールバック・通常成功の3パターンを確認済み。**実際のAnthropic APIには接続していません**（実運用トラフィックが必要かつ課金リスクを避けるため）。使用したスキーマは`anthropics/claude-cookbooks`の`fable_5_fallback_billing/guide.ipynb`に基づいていますが、実モデルでの動作は未検証です。

### Managed Agents API委譲（実験的opt-in・#295）

review-gateの並列レビューを、既存のsubprocess+ThreadPoolExecutorではなくAnthropic Managed Agents API（coordinator/worker構成のbeta）に委譲する実験的backend。`cfg["parallel_backend"] = "managed-agents"` + `cfg["environment_id"]`（必須）で有効化——**既定は従来方式のまま**、完全にopt-in。詳細・正直な限界（RESTパスは公式SDKメソッド名からの推測／実APIには未接続／イベントストリーム統合は未実装）は`commands/orchestrate.md`「⑧」を参照。

### VS Code拡張 — rig board（読み取り専用・#286）

`vscode-extension/`は`.rig/runs/`のtask/gate状態を**読み取り専用**でサイドバーのTree Viewに表示する。エディタを離れず`/rig:go board`相当を見られる。`scripts/workbench.py`が既に書いている`task.json`/`acceptance.json`/`steps.json`をそのままパースするだけだ。新しい状態管理エンジンは無く、accept/discard等の書き込みコマンドは拡張全体を通して一切登録していない。インストール手順（未公開・ソースから）と正直な検証範囲は`vscode-extension/README.md`参照。内訳はこうだ。状態パースロジックはplain Nodeでユニットテスト済み、実際のVS Code Extension Hostでの動作確認はこの環境では未検証。

### プロンプト評価ゲート（`rig-wb eval`・v2.1.1）

persona・instruction・recipe・facet といったプロンプト面は、rig のうちコンパイラが一切検査しない部分だ。`rig_workbench/eval/` は diff がどのプロンプト面に触れたかを台帳（`evals/prompt-surfaces.json`）と突き合わせ、その変更の裏づけとして承認済み評価ケース（`evals/cases/`）を要求する：

```bash
rig-wb eval affected --base origin/master --ratchet    # この diff はどのプロンプト面に触れ、カバーされているか
rig-wb eval capture <task-id>                           # workbench task を未承認 draft として捕捉
rig-wb eval run <case> / compare / promote              # ケース実行→baseline と比較→裏づけが揃ったら昇格
rig-wb eval gate --base origin/master --evidence-dir <dir> --ratchet
rig-wb eval affected-run --base origin/master --head HEAD --ratchet --provider <p> --judge-provider <j> …
```

`--ratchet` が正直な中間解だ：**カバレッジは上がる方向にしか動かせない。** ケースがまだ無い面は `coverage_debt` として報告され exit 0、既存のカバレッジを**外す**変更と未登録の面種別は従来どおり fail。これが無いとゲートは厳格で、カバー済みの面1つと未カバーの面1つに触れた PR は、どれだけ署名済みの証拠を積んでも落ちる——誰にも通せない検査（#383/#384）になる。証拠検査自体はどちらでも不変で、存在するケースの判定は同一。CI は全 PR でこれを回す（`.github/workflows/validate.yml`）。fork PR の証拠は信頼された maintainer の実行から得る必要がある（fork に provider の資格情報を渡せないため）。実際に当たる機会は少ない——ケースを持つプロンプト面は2つで、残り約198面は未カバーなので、fork が未カバー面に触れる限り構造チェックだけで通り、それ以上は求められない。カバー済みの面（`skills/engine/SKILL.md` がその1つ）に触れた場合は、maintainer が `eval affected-run` を回して署名済み証拠をレビュー対象ブランチへ push する——貢献者側の再実行は不要。詳細は [`docs/evaluation-cases.md`](./docs/evaluation-cases.md) の「Who needs the key, and who cannot have it」を参照。

### セッション横断の継続的instinct学習層（`instincts`・#306）

`workbench.py instincts`が`.rig/instincts.jsonl`を管理する——「このプロジェクトではこう書く」「ここはこう探索すると早い」のような、confidence付きの**未検証**パターンを軽量に蓄積・再注入する層で、`facets/knowledge`の検証済みwikiとは完全に別枠。`--add`はsecret/トークン/ローカル絶対パス/`ENV_VAR=value`風の候補を却下し理由を必ず表示する。`--decay`は30日以上未使用のinstinctのconfidenceを下げ、0.2未満で失効させる——暗黙知は放置すれば腐る、という前提を設計に組み込む。競合解決は推測ではなく明示：`--supersedes <old-id>`でモデルが「この2つは矛盾する」と宣言すると旧instinctがmuteされる。次回注入対象はconfidence>=0.7のみ、合計500字まで（context-minimal）。`hooks/suggest-instincts.sh`（Stop）は「提案を検討してください」と促すのみで抽出自体は行わない——何が本当に有用かの判断はモデルの仕事。`hooks/inject-instincts.sh`（SessionStart）が選定されたinstinctを`additionalContext`として注入する。

tierは2層で、移動は1件ずつ（#418）：`--promote <id>`はinstinctをproject tier（`.rig/instincts.jsonl`）から**host tier**（`~/.rig/instincts.jsonl`・`RIG_USER_HOME`で上書き可）へ引き上げ、1つのリポジトリで学んだパターンを全リポジトリへ届かせる。`--demote <id>`はその逆で、誤った昇格は一方通行にならない。昇格を自動ではなく1件ずつ・人間がidを名指しする形にしているのは意図的だ——instinctの多くは特定のコードベースの話で他所ではノイズにしかならない一方、昇格に値するものはハーネスかマシンの話であり、その判別は本文からコードに推測させない判断だから。書き込み順はhost tierが先・project tierの書き直しが後なので、2つ目の書き込みが失敗しても記録は「両方に残る（見えて直せる）」であって「どちらからも消える」ではない。

正直な検証範囲：意味的な矛盾の自動**検知**は未実装——`--supersedes`で明示宣言された矛盾の機械的な**解決**のみ。パターン抽出自体は完全にモデルの判断に委ねている。

### 応答言語の強制（`RIG_RESPONSE_LANGUAGE`）

「日本語で答えて」と書いておいても、英語のツール出力やサブエージェントの報告が続いた後や、
文脈の圧縮の後に、応答が英語に戻ることがある。指示は文だけでは鮮度を失い、守られたかを
誰も確かめないからだ。rig はこれを指示（ガイド）と検査（センサー）の組で強制する。

- **指示**: SessionStart と UserPromptSubmit の hook が、指定した言語で応答するよう 1 行の
  指示を毎回注入する。コード・コマンド・識別子・ファイルパス・引用は原文のまま残すよう添える。
- **検査**: Stop の hook が、終わろうとしている応答の地の文を測る。コードブロック・インライン
  コード・URL・パスは数えない。指定した言語で書かれていなければ終了を 1 回だけ止め、同じ内容を
  書き直させる。`stop_hook_active` を見るので、差し戻しは 1 回までで無限ループにならない。
  測るのは `ja` と `en` だけで、それ以外の言語コードは指示の注入だけを行う。

設定は次の順に読む。どちらも無ければ何もしない。

1. 環境変数 `RIG_RESPONSE_LANGUAGE`（個人の設定）。全プロジェクトで効かせるには
   `~/.claude/settings.json` の `env` に書く。`off` で無効にできる。
2. manifest（`.claude/rig.md`）の `response_language`。他の manifest キーと同じく、同意済みの
   manifest からだけ読む。

```json
{ "env": { "RIG_RESPONSE_LANGUAGE": "ja" } }
```

Claude Code 自身にも応答言語の設定（settings.json の `"language": "japanese"`）がある。
併用すると、Claude Code の設定が既定の言語を決め、rig の hook が毎回の再指示と検査で外れを止める。
実装は `rig_workbench/response_language.py` と `hooks/enforce-response-language.sh`。
判定の閾値（英単語 10 語以上かつ日本語の文字数が英単語数を下回る）は
`tests/test_response_language.py` で固定している。

### manifest・知識層

`<repo>/.claude/rig.md` を置くと build/lint/test コマンド・branch/CI 戦略・reviewer・本番影響検知パターン・既定 recipe・既定 reviewer persona 等を設定できる（`skills/engine/manifests/_template.md` 参照）。知識層（`~/.claude/rig/knowledge/{methodology,ai-quirks}/`、`<repo>/.claude/rig/knowledge/domain/`）は全 RUN に注入され、実行を重ねるごとに蓄積される。

### 横断利用（CLI として）

決定論ランナー `scripts/orchestrate.py` は shim を1回置けばどのディレクトリからでも呼べる：

```bash
python3 scripts/orchestrate.py install-shim          # → ~/.local/bin/rig（symlink）
rig models                                           # 利用可能プロバイダ探索
rig probe --provider codex                           # 疎通テスト（read-only サンドボックス強制の実証も兼ねる）
rig run review-only --provider rig --verifier-provider codex
rig run bugfix --provider rig --step-model implement=claude-opus-4-8   # step 単位のモデル上書き（--step-model > recipe model: > --model）
rig resume run-state.json                            # verify-first 再開：現 step の checks を再実行し、世界がドリフトしていたら前進を拒否
rig-wb githooks install                              # pip 版：native pre-commit（manifest lint＋staged シークレットスキャン）/ pre-push（build＋test）フック。RIG_HOOK_SKIP*=1 で回避
rig-wb wb digest --period week                       # テレメトリの Markdown ダイジェスト（runs / gate / force-accept / ゴム印 / drill）
```

`$RIG_HOME` で install 先を上書き、`<cwd>/.rig/recipes/<name>.md` が同名 built-in recipe をプロジェクト overlay、recipe の `checks:` は呼び出し元プロジェクト（rig リポジトリではない）の cwd で実行される。

**プロジェクト recipe は初回のみ明示的な同意が必要。** プロジェクトローカルの recipe は shipped recipe を同名で overlay でき、その `checks:` 行は shell コマンドとして実行される——つまり repo を clone しただけでそのコマンドが動いてはいけない。`<cwd>/.rig/recipes/` 配下の recipe の初回ロードは拒否され、`--allow-project-recipes` フラグまたは `RIG_ALLOW_PROJECT_RECIPES=1` で明示的に同意して初めて読み込まれる。同意はコンテンツハッシュとして `~/.claude/rig/trusted-recipes.json` に記録され（保存先は `RIG_TRUST_STORE` で上書き可）、以降は黙って通る——ただしファイルを編集すると再同意が必要になる。shipped と org 層の recipe は対象外：あの置き場は作業対象のリポジトリではなく、あなた自身が設定する場所だから。

プロジェクト manifest `.claude/rig.md` も同じ trust store の背後にあり、専用の同意スイッチ（`--allow-project-manifest` / `RIG_ALLOW_PROJECT_MANIFEST=1`）を持つ。manifest は既定値を供給するだけなので、未同意でも recipe のようにハード拒否せず **soft degrade** する——警告1行を出して「manifest が無い」場合と同じ挙動に落ちる。同梱の git hook は manifest の lint/build/test コマンドを eval する前に記録済みハッシュを検証し、`rig-wb githooks install` がそのハッシュを記録する：hook のインストール＝その時点の manifest への同意であり、以後ファイルを編集すると再同意が必要になる。

## 15. opt-in extension

用途特化ワークフローは既定カタログの外で配布する。Extension Catalog から内容を確認した pack だけを導入すること。project pack の trust は内容ハッシュに紐づき、asset が変わると再同意が必要になる。command asset は明示登録を扱える host 向けの資料であり、install だけで slash command として登録されることはない。

pack の導入と確認は `rig-wb pack` で行う。

```bash
rig-wb pack install domain:sales --scope project
rig-wb pack list                             # 何が入っているか、出所は、検証は通ったか
rig-wb pack verify-sources --scope project   # 宣言済み git source に紐づく pack を突き合わせ直す
```

`verify-sources` が見るのは lock 上で git source を持つ pack である。そうした source を持たない pack——ツリー同梱の builtin など——はそもそも対象に入らないので、緑で終わってもその pack について何かを言ったことにはならない。

pack は type を問わず `knowledge:` ブロック（ちょうど `scope` / `topics` / `owner` / `evidence` / `reviewed_at`）を宣言でき、宣言した pack は**問いに対する候補**として発見できるようになる。これは記述であって権限ではない。pack の `type` も、その asset に許されることも変わらない。

```bash
rig-wb pack knowledge --topic backup --scope product
```

**選び出すが、決めない。**「バックアップは取っていますか」の正しい答えは、全社・単一プロダクト・その下の基盤で別々であり、問うた側がどれを指していたかはどの pack にも書かれていない。候補が複数の **knowledge scope** にまたがるとき、このコマンドは決めずに「またがっている」ことと候補名を返す。曖昧かどうかは scope の話であって、候補が何件一致したかではない。資料は `pack://<scope>/<id>/<relative>` の形で引き渡される。この先頭の segment は pack を**どこに導入したか**の scope（`--scope`: `project` / `user` / `org`）であって、pack が宣言する knowledge scope ではない。`evidence` が `sources` でないのは、`sources` が既に「pack をどこ**から**導入したか」を指しているためで、1つの語に2つの意味を持たせる defect を設計が避けた結果である。契約の詳細は [`docs/packs.md`](./docs/packs.md)。

## 16. Implementation notes

上記の主張の裏付けを具体的に示す——「書いてあること」と「検証されていること」が静かに乖離しないための表：

| 機能 | 根拠 |
|---|---|
| recipe 解決・RESOLVE flag・size-aware ルーティング | `scripts/orchestrate.py selftest`（resolve/RESOLVE 区分） |
| isolated worktree のライフサイクル（作成/合流/dirty時保全/エスカレーション時保全） | `scripts/orchestrate.py selftest`（isolate 区分） |
| read-only verifier のサンドボックス強制（プロバイダ別 CLI flag） | `scripts/orchestrate.py probe` / `selftest`（probe 区分） |
| queue の dispatch・状態遷移 | `scripts/orchestrate.py selftest`（queue 区分） |
| recipe/persona/command のスキーマ、ブリック目録ドリフト、バージョン同期 | `scripts/validate.py` ＋ `scripts/validate.py selftest`（全 PR で CI 強制） |
| オーケストレータの単体挙動（recipe 解決と trust gate・queueing・run-state・graph・CLI 表面） | `pytest -q -n auto` — `tests/` 配下のスイート。CPU 競合下でしか落ちないアサーションが落ちられるよう並列で回す。CI（`validate.yml`）が `ruff`（指摘0件）・validator・両 selftest とあわせて強制する |
| acceptance-gate の基準、accept/discard の機構 | `scripts/workbench.py` — リリースごとに scratch git repo で検証（詳細は `CHANGELOG.md` の各エントリ） |
| 文書化した要求と、その裏づけの対応 | `rig-wb coverage`（正本は `evals/coverage-map.json`。既定は地図とリポジトリの整合検証で CI 強制・`--run` で決定論証拠を実行） |
| ホスト側の前提（コンテナ隔離・`permissions.deny`・実行状態の除外・`gh` の認証とトークンスコープ・インストール版 `rig-wb` がチェックアウト外から import できるか） | `rig-wb hostcheck`（検出と報告のみ。rig は強制しない——強制はホストの責務。**検証できなかった軸は OK ではなく MISS**。この環境に対象が無い軸は `applicable: false` として「満たした」ではなく「検査していない」と明示する。毎回走る。全文が出るのは最初の 1 回で、判定は `.rig/hostcheck.jsonl` に残る。同じリポジトリの 2 回目以降は動いた分だけ出る。全部見るなら `--full`） |
| テストスイート側の検知力（ミューテーション） | `rig-wb mutation`（レポートの場所と形式は自分で判定する。`elements`＝Stryker / `mutmut`＝3.x の `export-cicd-stats` / `junit`＝2.x の `junitxml`。`--run` はプロジェクト側のツール実行から行う。スコアの劣化を warning-grade の基準に。ツール本体はプロジェクトが選ぶ） |
| プロンプト面の変更と、その裏づけの承認済み評価ケース | `rig-wb eval affected --ratchet`（正本は `evals/prompt-surfaces.json` ＋ `evals/cases/`。全 PR で CI 強制——ケース未整備の面は `coverage_debt` として報告、既存カバレッジを外す変更は fail） |
| ASVS の章と rig の検査面の対応 | `rig-wb asvs`（正本は `evals/asvs-map.json`。`--check` で参照先の実在を検証・CI 強制。**空の章＝rig では気づけない章**を明示する） |
| その run が実際に取った形 | Mission Control の task detail が返す `rig.assurance-graph/v1`（`rig_workbench/workbench/graph.py`）——直列 step・並列レビュー fan-out・機械ゲート・人間の判断を node/edge で区別する。`steps.json` と Assurance Receipt の投影なので、gate/RBAC/承認のロジックを複製しない。run が記録していない構造は recipe から読むが、step id が一致する間だけで、ずれていれば `recipe-drifted` と申告する |
| この変更を accept してよい理由を1枚で | `workbench.py receipt <task-id>`（`rig.assurance-receipt/v1` → `.rig/runs/<task-id>/assurance.json` と `.md`）——gate・来歴・承認の**投影**であって再判定はしない。rig が記録していないもの（producer の runtime/model、verifier の identity、両者の独立性）は空欄ではなく `{"observed": false, "reason": …}` として出る。`--verify` は投影元の digest を再計算し、変わっていれば `invalidated` を返す |
| 何を頼まれたのかを、機械が突き合わせられる形で | `rig-wb wb intent <file>`（`rig.intent-contract/v1`）——ゴール、その要件、そして各要件を**何が検証するか**。生成はしない：文章を要件に落とすのは読解と判断であり、それは別の場所でやってペイロードとしてここに届く。rig が自分で導いた要件がユーザーの要求として記録されることはなく、突き合わせる先が無い基準は `unsatisfied` ではなく `unverifiable`（**見て満たされていない**と**見られない**は別の答え）。`rig-wb wb intent-derive <file> --against <catalog> --floor\|--target` は宣言された要件から、必要なワークフローの下限、または要求している assurance target を導く |
| 要求した保証水準と、receipt が記録した実績の差 | `rig-wb wb assurance-target <task-id> <target>`（`rig.assurance-target/v1`）——receipt の「要求する側」の半分で、軸は `isolation` / `verification` / `provenance` / `approval` / `gate`。target が名指せるのは receipt が答えられる軸だけで、rig が観測できない軸は弱い `unmet` ではなく `unobservable`（`unmet` は「見た」、`unobservable` は「見られない」）。「プロダクション品質」は、渡されていない対応付けを rig が発明しないために**拒否**される。黙った格下げも無い——近似的な合格も、部分点も付けない。`rig-wb wb assurance-derive <target> --requires <map> --against <catalog>` は、あなたが宣言した対応表から target が必要とするワークフロー下限を導く。表が覆っていない軸と値の組は、飛ばさず拒否する |
| rig が作っていない変更が、rig の境界を通るか | `workbench.py import --head <commit> --producer <name>` は外部 orchestrator の変更をふつうの task として登録する——task ブランチを**その commit の位置に**作るので、isolation もセンサーも gate も governance も同じものが効き、accept の第二経路は存在しない。producer 自身の申告（`--producer-claim tests=passed`）は `gate_effect: none` として記録されるだけで、どのゲートにも届かない。`workbench.py contract <task-id> --json`（`rig.assurance-contract/v1`）が機械向けの答えで、`acceptable` / `not-acceptable` / `pending` / `execution-error` にそれぞれ別の exit code を割り当てる——**拒否と障害を取り違えないため**。ブランチ名で検証した対象は、その名前が動いた時点で fresh でなくなる |
| 次の queue タスクを始めてよいか | `queue add "…" --depends-on <id>`（`rig.queue-dependencies/v1`）——辺は**完了ではなく acceptance**。`done` になった依存は「ゲートが確定した」だけで「誰かが適用した」ではないので、workbench task が `accepted` を読むまで後続は待つ。保留は `waiting` / `blocked` として理由つきで**永続する**（フィルタにすると、`queued` が尽きるまで回る detached worker が空転する）。discarded / failed / 存在しない / cycle の依存は解放せず block する。**local backend 専用**——Issue ラベルに辺は置けず、黙って落とせば依存が無いものとして即実行されてしまう |
| 実行テレメトリ | `.rig/runs.jsonl`（`scripts/orchestrate.py runs`）と `.rig/runs/<task-id>/*.json`（workbench の run state） |
| 失敗モード分類 | ESCALATE/BLOCKED の run は `failure_mode`（`classify_failure` による MAST 系タキソノミコード）を `.rig/runs.jsonl` に記録する。コード→ゲート/ブリックの写像とダッシュボード panel は `skills/engine/patterns/failure-taxonomy.md` |

## 17. FAQ

**`/rig:go` は `/rig:dev` を置き換えるの？** いいえ——`/rig:go` は自動分類する既定の入口、`/rig:dev` は recipe/step/flag を明示したいときの同じエンジン。

**作業中、自分の作業ツリーはどうなる？** 何も起きない。全作業は隔離 worktree/branch の中で行われる。作業ツリーが触られるのは `accept` のときだけで、それも staged（未コミット）差分としてのみ。

**gate を無視して進めたい場合は？** `accept` の `--force` は判断が伴う criterion（`acceptance_gate_not_failed`/`no_unrelated_diff`）だけを上書きでき、`forced: true` として記録される＝サイレントではない。構造的な前提（`worktree_exists`/`base_branch_recorded`/`diff_summary_generated`）は上書き不可——真偽がそのまま結果になる。

**reviewer/verifier がコードを書き換えることは？** ない。verifier はプロセスレベルで read-only 制限がかかっている（`Read,Grep,Glob`・サンドボックス shell）。`scripts/orchestrate.py probe` で確認できる。

**rig の状態はどこに置かれる？** `<repo>/.rig/runs/<task-id>/`（`.gitignore` への `.rig/` 追加は `/rig:init` が提案する）と、隔離タスクの場合はリポジトリ外の兄弟ディレクトリ `../rig-worktrees/<repo>/<task-id>/`。

**reviewer persona の質はどう分かる？** `/rig:drill` が既知のバグの種に対する検出率/誤検出率/severity精度/blocking精度/説明品質を採点する。`/rig:go stats` は5run以上でREJECTゼロの reviewer をゴム印疑いとして警告する。

**複数タスクを同時に走らせたら？** それぞれ専用の worktree と branch（`rig/<task-id>`）を持つので衝突しない。`accept` はメイン作業ツリーに対して行うため、1つ accept してコミットしてから次を accept する（作業ツリーがクリーンでないと accept 自体が拒否されるので、この順序は安全側に強制される）。

**ターミナルをいくつも開かずに、1セッションで複数タスクを並行開発できる？** できる——§6「isolated worktree → 複数タスクを並行で進める」を参照。`/rig:queue add` で積んで `/rig:queue go --provider rig --max-parallel N` で並列実行（各タスクは自動的に隔離される）、そのうえで `/rig:go board`（§11）を見れば、N個のターミナルの状態を頭の中で追う代わりに一箇所で全体を確認できる。

**チームが複数ある。同じ品質基準をどう共有する？** §18。

## 18. 組織ガバナンス（v2）

ここまでの全ては1人1リポジトリ向けに作られていて、その形では完成している。壊れるのは、同じものをチーム A・B・C に配った瞬間だけ。その4つが、運用の慣習ではなく**一級概念**になった。

```
チーム A ─┐
チーム B ─┼─→ 共通ポリシー ─→ 権限管理 → 承認フロー → 例外 → 監査
チーム C ─┘        （下位層は締めることしかできない）
```

| 壊れること | 概念 | それを本物にしている性質 |
|---|---|---|
| `.rig/gates.json` はリポジトリ単位なので、A が足した基準は B に届かない | **policy**（`.rig/policy/*.json`） | **単調強化**——team/project 層は基準の追加・quorum の引き上げ・期限の短縮・role の絞り込みだけができ、削除・引き下げ・延長・権限追加はできない |
| `.rig/access.json` は権限1個の名簿でしかない | **permission** | 固定11種の権限語彙を role 単位で配る。拒否は必ず「**誰が持っているか**」まで出す |
| 「誰かがレビューした」は事後に検証できない | **approval** | quorum＋資格ロール＋**職務分離**（著者本人の承認は数えない）＋**鮮度**（**accept が squash する branch の先端**——main tree で解決したもの——に束縛。worktree の HEAD ではない。branch が動けばその承認は数えない）＋**台帳との突き合わせ**（`approvals.json` はただの書き込み可能なファイルなので、`approval.grant` が attest しない決定は数えない。効くのは `.rig/provenance.key` を持つリポジトリか、policy が `audit.chain_required` を立てたとき。鍵が無ければ、得られるのは耐性ではなく可視性である） |
| `--force` の記録だけでは、承認された判断と疲れた夜の区別がつかない | **waiver** | 名前・理由・**期限**つきの例外。`non_waivable` の基準はどんな例外でも覆せない |
| 追記型 JSONL はエディタで書き換えられる | **ledger**（`.rig/ledger.jsonl`） | ハッシュ連鎖＋HMAC 署名。編集・削除・並べ替え・偽造追記のすべてを検出 |
| 「共通ポリシーでやっています」が主張のまま | **conformance** | リポジトリごとに9検査、チーム単位でロールアップ。中でも **force 率**が、ゲートが満たされているのか回避されているのかを分ける |

```bash
rig-wb govern init --org acme --team team-a   # リポジトリを束ね、雛形ポリシーを作る
rig-wb govern policy show                     # 何層が届いているか
rig-wb govern policy lint                     # 上位を緩めている層があれば exit 3
rig-wb govern whoami                          # 自分のロールと権限
rig-wb govern approve grant <task-id>         # 承認（自分の task への自分の承認は数えない）
rig-wb govern waiver grant w-ci --criterion tests_pass_or_explained \
    --reason "CI ランナー障害・OPS-12" --expires 2026-08-20
rig-wb govern audit verify                    # 台帳が触られていれば exit 3
rig-wb govern conformance                     # このリポジトリの適合性（FAIL があれば exit 3）
rig-wb govern rollup --scan ~/work/acme       # チーム A/B/C の表
```

ポリシーは**コピーを配らず、1つを共有する**。共有チェックアウトを `$RIG_POLICY_HOME` に置き、各リポジトリの `.rig/org.json` には同じ相対パスを書く。コピーは必ずドリフトするが、参照はドリフトしない。

強制点は**増えない**。作業ツリーへの唯一の入口は元から `accept` だったので、squash merge の前に問いが4つ増えるだけ——accept 権限があるか、承認 quorum は満たされたか、force 権限はあるか、回避する各基準は生きた waiver に覆われているか。拒否されたとき作業ツリーは無傷のまま。承認は acceptance-gate の**上乗せであって代替ではない**（人間の承認で機械の検証を置き換えたら §6 の意味が消える）。

**個人開発は何も変わらない。** `.rig/org.json` が無ければこの層は完全に不活性——出力も検査もファイル生成も無い。`.rig/access.json` と `.rig/gates.json` はそのまま動き、ポリシーと**併存**する（置き換えではない）。準備ができたら `rig-wb govern migrate` がポリシー層へ畳む（原本は残る）。意図的に違うのは1点だけ：壊れた `.rig/access.json` は「無制限」に落ちる（1人なら安全側）が、**パースできないポリシー層は accept を止める**。カンマ1個で組織の規則が静かに消えるのが、この層で唯一許されない失敗だから。

`/rig:govern` は対話側の入口。上記コマンドの出力を読んで、散文で適合を宣言する代わりに**乖離を重い順に並べた適合性レポート**を返す。

### accept だけでなく、任意のステージを統治する（v2.1）

recipe スキーマは元から workflow DSL だった——`steps[]` はステージ別の `gate` と `acceptance`、リトライ上限、`needs`（DAG 並列）、`condition`、`checks`（決定論 shell センサー）を持ち、`orchestrate` がそれを状態機械として回す。できなかったのは run を**駐機**させること＝人が署名するまで名前つきのステージで止まることだけ。step の2フィールドがそれを足す。

```yaml
steps:
  - id: architecture_review
    instruction: design-vet
    actor: architect            # このステージを所有する組織ロール
    human_gate: true            # 資格ある人が署名するまでここで止まる
    gate: acceptance-gate
    acceptance: ["ADR が更新されている", "公開APIの破壊的変更が無い"]
```

```console
$ rig-wb next
▶ AWAIT_APPROVAL: step `architecture_review` passed its gate and awaits human
  sign-off (0/1, from architect). Approve with `orchestrate approve architecture_review`.
$ echo $?
3                                    # 人待ち＝失敗でも成功でもない

$ RIG_ACTOR=olivia rig-wb approve architecture_review --note "境界は妥当"
▶ DONE: step `architecture_review` passed. All steps complete.
```

駐機状態は run-state に永続するので、run はプロセスもセッションもその日も跨いで生き残る。承認の算術は accept と同一実装——quorum・資格ロール・**職務分離**（そのステージを実行した本人は署名できない）・**鮮度**（承認したコミットに束縛）——で、決定は ledger に `stage.approve` / `stage.deny` として残る。

組織側の半分はこちら。recipe が要求していないステージにも、ポリシーが承認を課せる：

```json
{ "approvals": { "stage:architecture_review": { "quorum": 1, "roles": ["architect"] } } }
```

recipe と policy は**厳しい方**に合成される（quorum は高い方・ロールは和集合・期限は短い方）ので、recipe が org を値切ることはできない。

意図的に**実装しなかった**ことが1つある：`actor` は実行をブロックしない。rig が保証できるのは「アーキテクトが署名した」ことであって「アーキテクトが打鍵した」ことではないし、実行を拒めば安全性は上がらないまま CI のパイプラインだけが壊れる。所有ロール外の実行は WARN と履歴に残し、強制はゲート側に置いた。

## 19. 終了コード

rig のコマンドを呼ぶのは、散文を読めないもの——CI のステップ・Makefile・別のエージェント——です。呼んだ側が受け取るのは終了コードが全部なので、次の3つのどれかを意味します。

| コード | 意味 |
|---|---|
| `0` | rig が走って、答えは yes。gate 通過・スキャンで検出なし |
| `1` | rig が走って判定し、答えは no。gate 未達・検出あり。**故障ではなく判定**なので、リトライではなく対処する |
| `2` | rig が答えを出せなかった。usage 誤り・設定不備・状態が読めない・想定外の例外 |

**クラッシュは `1` ではなく `2` です。** 未捕捉例外の既定は exit 1 ですが、それは「拒否」のコードであり、呼んだ側から区別できません。この曖昧さはどちらに読んでも逆向きに間違えます——`1` を拒否と読めばトレースバックが「誰も行っていないレビュー」になり、不安定さと読めば本物の拒否をリトライで踏み越えます。pyproject が install する全エントリポイントを包んで、クラッシュを `2` に落とします（`rig_workbench/exitcodes.py`）。

`124` / `126` / `127` / `128+N` には rig の意味を一切与えません。GNU `timeout`・シェル・シグナル終了が既に所有しており、rig の provider 層自身が 124 と 127 をその意味のまま返しています。`timeout 60 rig-wb ...` を曖昧にしないためです。

## 20. JSON 出力

終了コードは「rig が答えに到達したか」を、`--json` は「その答えが何だったか」を伝えます。新しい JSON 出力は**自分が何であるかを名乗る** envelope です。

```json
{"schema": "rig.gates/v1", "status": "ok", "data": {"presets": {"standard": ["build_succeeds", "…"]}}}
```

`schema` はバージョンを自分の名前に含むので、payload がコピーされても包み直されても一緒に付いていきます——兄弟フィールドの `version` は、消費側が最初に落とすものです。`/v2` を知らない読み手は、半分だけ理解する代わりに**拒否できます**。`status` は `ok` / `rejected` / `error` の3つで、終了コード（§19）と同じ表から引くため、stdout と `$?` が食い違えません。

**既存の `--json` は書き換えません。** それらには消費者がいます——このリポジトリ自身のテスト・`rig-mission-control`・`plan --json` を読む MCP アダプタ——契約を綺麗にするためにそれを壊すのは、実在するコストと見た目のコストを取り違えることです。`rig_workbench/jsonio.py` が独自形のままのコマンドを一覧し、テストがその**個数に上限**を持ちます（下げることしかできない＝prompt カバレッジのラチェットと同じ仕掛け）。最初の採用先は `rig-wb wb gates --json`——JSON 出力を**そもそも持っていなかった**ので、誰も壊しようがないためです。

## 21. rig を呼んだのは誰か

rig は人よりも**別のハーネス**から起動されることが増えています。Claude Code セッションの中から headless Claude を起動すると同じハーネスに再入し、外側が既に抱えている問いに答えるためだけに1セッションを使い切ります。rig は呼び出し元を識別してこれを断ります（`rig_workbench/caller.py`。逃げ道は従来どおり `--allow-headless-in-cc`）。

過大な hint は無い方がマシなので、性質を3つに絞っています。

- **宣言は推測に勝ち、そのどちらだったかを伝える** — `--caller` / `RIG_CALLER` は操作者が述べたこと、環境変数は rig が推測したこと。結果は `source` と `declared` の両方を持つので、消費側は重み付けを変えられます。区別できない消費者は、推測を宣言と同じだけ信じてしまいます
- **検出するのは Claude Code だけ** — その変数は実測から文書化されています（§ context 計測。Claude Code 2.1.224 / 2.1.227 で検証）。他のハーネスのマーカーは**推測しません**。誤ったセッションで発火するマーカーは悪く、カバレッジがあるように見えて黙って一度も発火しないマーカーはもっと悪い。そちらの呼び出し元は明示的に名乗ります
- **深さには答えません** — Claude Code は subagent のシェルに親と同じ変数を渡すため、rig は「どのハーネスが呼んだか」は言えても「どの深さから呼んだか」は言えません。フィールド自体を置いていません。`rig-wb wb context` が dispatch 率を報告しないのと同じ理由です

**これは hint です。** runtime と reviewer の選択には使ってよく、**品質ルールを分岐させることは決してありません**。あるハーネスに対してだけ緩むゲートはゲートではなく、しかも誰も見ていない場所で緩みます。ゲートや acceptance の経路がこれを読んでいないことを、テストが構造的に検査します。

## 3.0.0 への移行

**3.0.0 は publisher 署名の仕組みをまるごと削除しました。** `pack sign`・`pack keygen`・署名検証・
trust root・鍵生成・失効・`cryptography` 依存、そして install 時の署名必須とその逃げ道
`--allow-unverified` は、すべて無くなっています。

### この移行はあなたに影響するか

4つの状況を、推論ではなくこのブランチで実測しました。効く区別は
**大きく失敗する**（すぐ気づく）か、**黙って動く**（何も壊れず、何も知らされない）かです。

| あなたの状況 | 3.0.0 の挙動 | 大きく失敗 / 黙って動く |
|---|---|---|
| 署名済み pack が install 済みで、`pack.lock.json` が `verified-publisher` と publisher 2列の両方を持つ | 従来どおり解決も install もできる。status は読み戻され `pack list` / `pack info` に出続けるが、それを検証するものはもう無い | **黙って動く** |
| lock が `verified-publisher` なのに `publisher_key_id` と `signed_digest` が null | `PackError: pack lock drift: invalid publisher trust for <id>` が**解決経路から**上がり、`pack` 系コマンドに留まらず tier 全体が落ちる。ただし **2.x はこの組み合わせを書きません**——status と2列は一緒に作られるか、どちらも作られないかのどちらかなので、この状態の lock は手で編集されたもの | **大きく失敗する** |
| スクリプトや CI ジョブの `--allow-unverified` | exit 2、`rig-wb pack: error: unrecognized arguments: --allow-unverified` | **大きく失敗する** |
| パイプラインの `pack sign` / `pack keygen` | exit 2、`rig-wb pack: error: argument command: invalid choice: 'sign'` | **大きく失敗する** |

4つのうち3つは自分から名乗ります。名乗らない1つは、何も壊れていない場合です——pack は
install でき、解決でき、記録したラベルを報告し続ける。だからこそ「見つけてもらう」のではなく
ここに書いてあります。

**やること。** スクリプトと CI から `--allow-unverified` を消す（「それでも install する」という
意味の指定であり、それが今では唯一の挙動です）。`pack sign` / `pack keygen` の step を消す
（作るものがもうありません）。`pack.lock.json` は触らなくて構いません——移行は不要です。

### 新規 install が記録するもの

install が書く `verification_status` は `verified-local` か `unverified` の2値で、pack 自身の
証拠から決まります。prompt 資産を持たない pack はそれだけで `verified-local`。持つ pack が
`verified-local` になるのは、所有する全 eval case について attest 済みの `current` 結果が
ちょうど1本あり、その provider が `mock` / `command` ではない実 provider で、case に対する
failure が無いときだけです。それ以外は `unverified`。3段目が無いのは、3段目が署名だったからです。

`verification_status` と、受け付ける3値（`verified-publisher` を含む）と、publisher 2列は、
**意図して** `pack.lock.json` に残してあります。解決経路は **fail-closed** です：`verified-publisher`
を受理集合から外すと古い lock が `invalid metadata` で拒否され、2列のどちらかを落とすと
**すべての** lock が `invalid entry` で拒否される。しかもその失敗は `pack` 系コマンドに留まらず、
persona・recipe・wiki の解決が通る経路から出ます。死んだフィールドを3つ抱えるコストはゼロで、
消せば pack と無関係な run で既存ユーザーが壊れます。

### 何を手放したのか

pack のバイトを著者に結びつけるものは、もう何もありません。その結びつきは、**最初の入手時**——
見たことのない pack を手にして、走らせてよいか決める瞬間——に効く唯一の保護でした。ハッシュ鎖は
その代わりにはなりません。ハッシュ鎖が証明するのは install の**あと**に何も変わっていないことで、
問いが別だからです。最初に何を install したかについては何も言いません。失効に至っては、
仕組みそのものが残っていません——失効させる鍵も、失効リストを参照する経路もありません。

残っているものは、あった頃より少ないからこそ正確に名指しておきます。

- **trust-on-first-use（初回使用時の同意）** — project / user tier の資産は、その command / recipe
  の本文が走る前に同意される。資産ごと・tier ごと・内容ハッシュに紐づけて記録される
  （`--allow-project-packs`、`RIG_ALLOW_PROJECT_PACKS=1`）。検証する署名ではなく、読める素材に対して
  あなたが下す判断です
- **ハッシュ鎖** — 各資産のハッシュを install 時に記録し解決時に再検査するので、承認したあとに
  編集された pack は拒否される（`hash mismatch` / `lock drift`）
- **宣言ドリフトの検証** — lock の構造・pack の同一性・manifest digest・宣言された資産ハッシュを、
  解決のたびに構造的に検査する

### そのほかの利用者から見える変更

- **`rig-wb ja-lint` と `rig-wb wb scan-ja-prose` が増えました。** 前者は stdlib のみの
  textlint-ja 相当センサーで日本語の散文を検査し、後者は acceptance gate が追加行に対して
  見ている所見を表示します
- **workbench の失敗は exit 1 ではなく exit 2 になりました。** `exitcodes.py` は以前から
  `1 = rig が判定して否と言った` / `2 = rig が答えを出せなかった` と約束していましたが、
  `wb …` の失敗はすべて 1 を返していました。実測：`wb route --type <未知>` と、壊れた
  `.rig/gates.json` に対する `wb gates` が、いずれも 1 → 2 へ動いています。exit 1 は
  **判定**（acceptance gate 不合格・ガバナンスのブロック・スキャナの所見）だけになりました。
  **exit 1 を「rig が拒否した」として分岐していた CI ジョブは 2 を期待し直す必要があります。**
  （壊れた `pack.yaml` に対する `rig-wb pack validate` は本リリース以前から exit 2 で、
  これは動いていません）
- **`govern policy show --json` に `schema` フィールドが増えました**（値は `rig.effective-policy/v1`）
- **consent フラグは、本当にそのプロセス自身のオプションである場所でしか効かなくなりました。**
  以前の判定は `"--allow-project-packs" in sys.argv` で、argv にはタスク題名・`--goal` の本文・
  pack へ転送される引数までが載ります。`--allow-project-packs` を含むタスク題名は——裸の `--` の
  後ろに置かれた同じフラグや、自由記述オプションの値として現れた同じフラグも——project tier の
  資産に信頼を与えなくなりました

## ドキュメント

- [`skills/engine/SKILL.md`](./skills/engine/SKILL.md) — エンジン本体（PARSE/RESOLVE/COMPOSE/RUN の全仕様・rationalization 表・red flags）
- [`skills/engine/patterns/isolated-worktree.md`](./skills/engine/patterns/isolated-worktree.md) — worktree・run state の設計
- [`docs/architecture.md`](./docs/architecture.md) — アーキテクチャの実証ポイント
- [`docs/testing-scenarios.md`](./docs/testing-scenarios.md) — ディシプリン圧力シナリオ集
- [`docs/remote-mcp.md`](./docs/remote-mcp.md) — client-neutralなremote/stdio MCP adapterと安全境界
- [`docs/chatgpt-mcp.md`](./docs/chatgpt-mcp.md) — remote adapterをChatGPTへ接続する手順
- [`docs/evidence-mission-control.md`](./docs/evidence-mission-control.md) — `rig-evidence`（実プロジェクトでのRIG-vs-bare実地エビデンス・本番アウトカム網羅率・Quality/Costフロンティア）と`rig-mission-control`（複数リポジトリ横断のfleetガバナンス集計とread-onlyのHTML/JSONダッシュボード）
- [`docs/landscape.md`](./docs/landscape.md) — 機能ランドスケープと Architectural Non-goals。rig が意図的に競わない領域と、roadmap の項目を採る前に通す判断基準
- [`docs/byo-orchestrator.md`](./docs/byo-orchestrator.md) — rig が作っていない変更の import と、外部 orchestrator が分岐するための機械契約（`acceptable` / `not-acceptable` / `pending` / `execution-error`）
- [`docs/interactive-mission-control.md`](./docs/interactive-mission-control.md) — `rig-mission-control-live`：Mission Control v2のlocalhost限定インタラクティブUI（ブラウザ側はacceptance/ガバナンス/承認/queue/providerの規則を一切自前で実装しない）
- [`docs/evaluation-cases.md`](./docs/evaluation-cases.md) — プロンプト評価ゲートの土台となる評価ケースのcapture/実行/比較/昇格の境界
- [`docs/deterministic-gate-foundation.md`](./docs/deterministic-gate-foundation.md) — 機械証拠の評価と回数制限付き復旧ポリシーのAPI
- [`docs/deterministic-runtime.md`](./docs/deterministic-runtime.md) — opt-inのstrict実行、task連動acceptance、再開手順と隔離の限界
- [`docs/autopilot.ja.md`](./docs/autopilot.ja.md) — autopilot（試験的な機能）の設計: 積んだ仕事を選んで並列に走らせ、検査に通ったものを 1 件ずつ取り込む。3 つの mode、自動では入れないもの、止まる条件、クラウドでの実行
- [`docs/lifecycle-modes.md`](./docs/lifecycle-modes.md) — waterfall/iterativeの明示選択、計画版に結び付く判断、変更要求と再開
- [`docs/packs.md`](./docs/packs.md) — packの作り方（`pack.yaml`/`compatibility.yaml`）とinit/validate/doctor/install/testコマンド
- [`docs/pack-migration.md`](./docs/pack-migration.md) — 同梱packを独自リポジトリへ切り出し、named source 経由で installし直すまでの移行手順（送り手・受け手の両側）
- [`docs/v3-architecture-design-brief.ja.md`](./docs/v3-architecture-design-brief.ja.md) — V3 アーキテクチャ設計ブリーフ。合意済みの内部再構成（能力レジストリ・ポート化・来歴の型付け）と移行順序
- [`docs/t3-code.ja.md`](./docs/t3-code.ja.md) — T3 Code で rig を使う手順。作業中の `rig-wb wb precheck`、Claude と Codex への読み取り専用の `rig-mcp`、PR の `import` と `contract`、`wb flow` による計測
- [`docs/frontier-engineering-principles.ja.md`](./docs/frontier-engineering-principles.ja.md) — フロンティアエンジニアリングの 10 原則と rig。原則ごとに、出典の要旨・rig の受け持ち・今の状態
- [`docs/frontier-engineering-design-brief.ja.md`](./docs/frontier-engineering-design-brief.ja.md) — フロンティアエンジニアリング設計ブリーフ（提案・未合意）。Kiro の 10 原則に合わせ、実行は T3 Code に任せ、rig は作業中の検証・受け入れの判定・境界の層に絞る方針・比較試行・段取り
- [`docs/facet-order-measurement-plan.ja.md`](./docs/facet-order-measurement-plan.ja.md) — facet 配置順が効くのかを `/rig:drill` で測る計画。アーム・ベンチ既存の検出力法から導いたサンプルサイズ・事前宣言した帰無結果・実行を塞いでいるもの
- [README.md](./README.md) — English version

## License

[MIT](./LICENSE) © 2026 itoh-shun
