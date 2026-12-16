# instruction: workbench-ops

**`/rig status` / `/rig diff` / `/rig accept` / `/rig confidence` / `/rig discard` / `/rig log` / `/rig board` / `/rig cockpit` / `/rig stats` / `/rig review` / `/rig note` / `/rig gc` / `/rig audit` / `/rig scan-secrets` / `/rig scan-injection` / `/rig scan-ja-prose` / `/rig digest` / `/rig context` / `/rig stream-checks` / `/rig stale-refs` / `/rig scan-destructive` / `/rig scan-anchors` / `/rig instincts` / `/rig gates` / `/rig receipt` / `/rig import` / `/rig contract` / `/rig intent` / `/rig intent-derive` / `/rig assurance-target` / `/rig assurance-derive` / `/rig synthesise` / `/rig dev-loop` / `/rig route-team` / `/rig budget-plan` / `/rig provenance` / `/rig expected-outcome` / `/rig effectiveness` / `/rig flow` / `/rig tune` / `/rig issue-candidates` / `/rig precheck` / `/rig operation` / `/rig decision` / `/rig summary` / `/rig knowledge-candidate` / `/rig compose-options` / `/rig change-graph` / `/rig anomaly-trigger`**

上に挙げたサブコマンドの手順。実体は全て `scripts/workbench.py`（`patterns/isolated-worktree` 参照）への薄い委譲で、本ファイルは**表示の整形と安全確認の追加**だけを担う。判定・状態管理をここで再実装しない（§8 Native-first）。

`/rig wakeups`（3.4.0）もこの instruction が扱う。

## 共通ルール

- task 作成時の `--runtime auto|native|orca` は worktree backend の選択であり provider
  選択ではない。`auto` の native fallback は理由を表示する。明示 `orca` は CLI が応答
  しなければ停止し、path を Orca identity の代用にしない。`import` も同じ flag を持つ。

- サブコマンドの引数に `task_id` が省略された場合、`workbench.py` は `.rig/runs/` 内の**最新 task**を自動選択する。複数 task が並行している可能性がある場合（`workbench.py log --limit 5` で確認）は、曖昧さを避けるため task_id を明示するようユーザーに促す。
- どのサブコマンドも**親 context に長い diff 本文を引き込まない**（context-minimal）。`workbench.py diff` の出力（ファイル一覧＋shortstat）はそのまま見せてよいが、個々のコード片の要約は `diff.md`（RUN 中にモデルが書いた散文）を参照する。

## `/rig note [<task_id>] "<text>" [--about <path>]...`

```
python3 scripts/workbench.py note [<task_id>] "<text>" [--about <path>]...
```

run に **hand-off note** を付ける（#548 slice 5）。chat ではない。自由記述のパネルは未計測の
主張の置き場になり、board の情報密度を下げる。session を跨いで役に立つのは「**書き手が run、
主題が artifact**」の note——「この run は pack lock の形式を変えた。`pack.lock.json` に触る
後続 run は `diff.md` を読め」——なので、`--about` で主題の artifact を task 内の相対パスで名指し
し、書いた run の `.rig/runs/<task_id>/handoff.json` に追記で残す（編集不可＝書いた時点の
認識の記録）。Mission Control の task detail と `status` が表示する。絶対パス・`..`・2000 字超
は拒否。

## `/rig knowledge-candidate <candidate> [--json]`

```
python3 scripts/workbench.py knowledge-candidate <candidate> [--json]
```

呼び出し側が書いた `rig.knowledge-candidate/v1` を、その `triggering_evidence` が指す
`rig.knowledge-candidate-evidence/v1` の記録と突き合わせる。候補を生成・補完しない。
rule と expected benefit は各引用記録に明記され、context と scope は各記録の範囲内でなければ
`unsupported`。記録を読めない／record id を解決できない場合は `unobservable` とし、両者を
混ぜない。`confidence` は候補の自己申告なので、出力でも `claimed` と `verified: null` を並べる。

この判定が保証するのは「引用記録が実在し、候補が主張する範囲を明示的に支える」ことだけ。
候補の正しさ、因果性、完全性、一般適用可能性、将来の効果は保証しない。

**昇格ライフサイクル（#440 第2段）**は同じサブコマンドのフラグで扱う（新サブコマンドを足さない）。
`--register <candidate>` は **`supported` と判定された候補だけ**を `candidate` 状態で
`.rig/org-knowledge.jsonl`（追記のみ）に登録する。`--promote <id> --to <state>` は
`candidate → evaluated → approved → active → deprecated`（`approved`/`active` から `rolled_back`）
を**1段ずつ**だけ進め、拒否時は到達可能な状態を名指しする。`approved` 以降は `--actor` と
`--reason` が必須＝記名された人間の行為で、rig は生成しない（モデルは `evaluated` まで進めてよく、
承認はできない）。同一 rule × 重複 scope に `active` な記録があれば `active` 化を両 id つきで拒否し、
解消は旧記録の明示的 `deprecated` 化だけ（文言の違う rule の矛盾判定は人が行う）。`--list [--state]`
/ `--history <id>` は台帳の再生で現在状態を導く。`--active` は workflow synthesis が読む形＝active な
rule と引用だけ。instinct 層（`.rig/instincts*`）とは別層で、相互に書き込まない。

## `/rig anomaly-trigger <event> [--json]`

```
python3 scripts/workbench.py anomaly-trigger <event> [--json]
```

外部 monitoring / incident source が書いた `rig.production-anomaly-event/v1` を、その
`evidence` が指す `rig.production-anomaly-evidence/v1` の記録と突き合わせる。event を生成・補完
せず、anomaly を検出しない。全引用が source、時間窓、observation、comparison、environment、
components を明示的に支えた場合だけ `ready`。読めた不一致は `unmet`、読めない／不正／record id
を exact-once で解決できない引用は `unobservable` とし、併存時も両理由を残す。

`signal.kind`、`severity`、`confidence` は外部 source の claim であり、出力では
`claimed` と `verified: null` を分ける。この判定は、その event が本物の anomaly / regression
であること、因果、repository / change との相関、再現可能性、fix の存在を保証しない。

## `/rig compose-options --type <task_type> [--diff <n>] [--json]`

`python3 scripts/workbench.py compose-options --type <task_type> [--diff <n>] --json` を呼ぶ。
5軸の候補・推薦・根拠を返す read-only コマンドであり、描画と質問は
`facets/instructions/compose`、合成後の表示は `facets/instructions/plan` に委ねる。

## `/rig change-graph <graph> [--json]`

```
python3 scripts/workbench.py change-graph <graph> [--json]
```

呼び出し側が書いた閉じた `rig.change-graph/v1` を検査する。各 node は repository / component、
immutable な `base` / `target`、required change、assurance target、status を持つ。各 dependency は
`must-accept-before` / `migration-before` / `blocks`（先行→後続）、`deploy-together`（同一 stage）、
`compatible-with`（順序を増やさない互換制約）のいずれかと、必須の `compatibility` を持つ。
compatibility は呼び出し側が書いた `requirement`、`satisfied` / `unmet` / `unobservable` の status、
判定済みなら evidence reference を要求する。status だけで requirement を作ることはできない。

存在しない endpoint は解決不能な文書として拒否する。endpoint は存在するが compatibility をまだ
判定できない場合は `unobservable`（exit 2）、判定して満たさない場合は `unmet` を伴う
`not-executable`（exit 1）であり、両者を混ぜない。循環は `cycles` に列挙して拒否する。
node 自身の status も同じ扱いで、`rejected` な node は `rejected_nodes` を伴う `not-executable`、
`unobservable` な node は `unobservable_nodes` を伴う `unobservable` になる。却下された変更が
実行順序に載ったまま executable と報告されることはない。

このコマンドが保証するのは、宣言された依存と satisfied な互換制約が許す execution stage が
存在し、その中に `rejected` / `unobservable` な node が無いことだけ。その順序での実行が安全で
あること、影響 repository の網羅、変更の生成・実行、各 node の正しさ、cross-repo integration
verification、feature assurance は保証しない。

## MCPサーバ経由での操作（`scripts/mcp_server.py`・#263）

Claude Codeセッションの外（別エージェント・CI・別プロセス）からこれらの操作を叩きたい場合は`python3 scripts/mcp_server.py`を起動する。stdlibのみでMCP stdio transport（JSON-RPC 2.0）を実装した薄いアダプタで、`rig_task_*`/`rig_orchestrate_*`ツールは本ファイルが説明する各`workbench.py`/`orchestrate.py`サブコマンドをサブプロセスでそのまま呼ぶ。**新しい判定ロジックは持たない**——accept/discardの安全要件は本ファイル記載のものとMCP経由で完全に同一。opt-in（起動しなければ何も変わらない）。詳細はREADME「MCPサーバ」節を参照。

### MCP自己脅威分析（`orchestrate.py mcp-scan`・#303）

```
python3 scripts/orchestrate.py mcp-scan [--json]
```

`scripts/mcp_server.py`が公開するツール定義を対象に、shell/network権限過剰・secret平文露出・hookインジェクションの3観点を3層対抗推論（攻撃者→防御者→監査者）で静的分析する。**実行しない**（`TOOLS`辞書とソーステキストを読むだけ・決定論・副作用なし）。`validate.py`の`check_mcp_scan()`から自動的に呼ばれ、総合判定HIGHはCI FAIL、MEDIUMはWARNとして扱われる（現状はLOW）。判定は断定ではなくソースからの読み取りで出る——たとえば`rig_orchestrate_run`の隔離既定は`scripts/mcp_server.py`の該当行を読んで決まり、既定が「明示的な`isolate: false`のときだけ非隔離」でなくなればMEDIUMに戻る（#419）。

## `/rig status [<task_id>]`

```
python3 scripts/workbench.py status [<task_id>]
```

出力（task-id・作業ブランチ/worktree path・Steps チェックリスト・Gate チェックリスト・未反映の差分・Next）をそのままユーザーに提示する。整形の追加は不要（スクリプトの出力が正準フォーマット。各 step/criterion は ✓/✗/⚠/…/- の記号つきで1行ずつ表示される）。

## `/rig diff [<task_id>]`

```
python3 scripts/workbench.py diff [<task_id>]
```

出力は `Changed files:` / `Summary:` / `Risk:` / `Tests:` / `Unrelated diff:` / `Recommended:` の構造化フォーマット。`Summary`/`Risk`/`Tests`/`Unrelated diff` は `.rig/runs/<task_id>/diff.md` の `## Summary` / `## Risk` / `## Tests` / `## Unrelated diff` 見出しから抽出される（`Recommended` は gate 状態からスクリプトが機械的に導出する行なので、モデルは書かない）。

`diff.md` が未作成の場合、`diff` コマンドは `[NOTE]` で作成を促すだけで停止しない——**このタイミングで初めて diff.md を書く**（RUN 中に implement/verify step が書いていない場合はここで1回だけ生成してよい＝承認不要のログ扱い。§6 run テレメトリと同格）。テンプレート:

```markdown
## Summary
（何を変えたか。1〜3行）

## Risk
（既存挙動への影響。後方互換か破壊的か。無ければ「低い」等の評価と根拠）

## Tests
（テスト追加・変更の有無）

## Unrelated diff
（依頼にない変更が混ざっていないかの確認結果。無ければ「None detected.」）
```

`diff.md` が無いまま accept を試みると `scripts/workbench.py accept` が `diff_summary_generated` 要件で機械的に拒否する（§ accept 参照）。

### セマンティックdiff（`scripts/ast_diff.py`・#280）

`diff`は`Changed files:`の直後に`Semantic diff (Python, #280):`section を自動挿入する。base からの変更で **Modified な `*.py` ファイル**だけを対象に、Python標準の`ast`モジュールでtop-level/class内のdef/class単位を比較し：

- シグネチャ変更（引数追加・削除・デフォルト変更）
- 本体変更（シグネチャは同じだがロジックが変わった）
- 追加/削除されたdef・class
- **意味的変更なし**（フォーマット・コメントのみでASTが完全一致）

を機械的に区別して1行ずつ表示する。これは`diff.md`の`Summary`（人/AIが書く散文）を**置き換えるのではなく補強する**——「AST上は意味的変更なし」と出ていても、意図的なフォーマット変更でない限りSummaryは省略しない。

対応言語はPythonのみ（stdlibの`ast`で完結するため）。非Pythonファイル・parse失敗ファイルはこのsection自体に現れず（Modified `*.py`のみを対象にする設計）、テキストdiff（`Changed files:`のname-status）にそのままフォールバックする。

## `/rig accept [<task_id>] [--force]`

```
python3 scripts/workbench.py accept [<task_id>]
```

`accept` はまず **accept_requirements チェックリスト**を表示する。項目は7件:

- `worktree_exists`
- `base_branch_recorded`
- `diff_summary_generated`
- `acceptance_gate_not_failed`
- `no_unrelated_diff`
- `gate_judged_this_head`
- `no_rejected_reviews`

**accept 前に必ず**:
1. `workbench.py diff <task_id>` の内容（Summary/Risk/Tests/Unrelated diff）をユーザーに要約提示する。
2. `worktree_exists`/`base_branch_recorded`/`diff_summary_generated` は**構造的な前提**であり `--force` でも上書きできない（diff.md が無ければ先に書く以外に道はない）。
3. 後半の4件が未達なら、スクリプトはエラーで拒否する（exit 1）。
   `acceptance_gate_not_failed` の未達とは、gate が `pending`／`failed`／全 criterion `skipped` のいずれかであることを指す。
   `gate_judged_this_head` の未達とは、3つの commit が一致しないことを指す。
   3つとは `evaluated_head`・squash 対象 branch の先端・worktree の HEAD である。
   head を記録していない run も未達になる。この1件だけが未達なら、`gate` を評価し直す。
   `no_rejected_reviews` は、記録済みの reviewer verdict に `REJECT` が残っていると未達になる。
   gate の再実行や別の reviewer の承認では解除されない。指摘を修正し、却下した reviewer の再判定を記録する。
   レビュー記録が無い場合は、この要件を満たす。既存の `review.json` が壊れて読めない場合は exit 2 で止まる。
   `gate` 自身の終了コードは、決着した gate が 0、`failed` が 1、センサーと食い違う `--set` が 2 になる。
   `pending` が残るか全件が `skipped` のときは、未判定を示す 3 を返す。`wb contract` の `pending` と同じコードである。
   **`--force` は安全側のガードレールを外す明示操作**であり、以下を満たさない限り提案しない：
   - ユーザーが未達基準を確認した上で明示的にリスクを許容している
   - `--force` 使用は `task.json.forced: true` として記録される旨を伝える
4. gate が `passed_with_warnings` の場合も accept 自体はスクリプトが許可する。ただし**未解決の項目を要約提示してから**実行する。この状態になるのは `warning` の criterion が残っているときである。`skipped` の criterion が1件でもあるときも同じ状態になる（判定していないものを `passed` にはしない）。`accept` は「N criteria nobody judged」の行で skip した criterion 名を出す。同じ名前が provenance.json の `skipped_criteria` にも残る。

REJECT を `--force` で越える場合、`no_rejected_reviews` が governance の免除審査の対象になる。
却下した persona・verdict・記録日時は `.rig/audit.jsonl` と署名済みの `provenance.json` に残る。
壊れたレビュー記録は `--force` でも無視できない。記録を復旧してから実行する。

accept 成功後（squash merge → **staged**・コミットはしない）:
- `git diff --staged` で確認できる旨と、コミットは人（またはユーザーの明示指示）が行う旨を案内する。
- 後片付け（`/rig discard <task_id>`）が worktree/branch のみを消し run log を残すことを案内する。
- ユーザーが`git commit`した後は、`workbench.py record-commit <task_id>`を案内する（後で本番アウトカムを逆引きできるようにするための紐付け。#289/#300。下記参照）。

### RBAC（`.rig/access.json`・#282）

`.rig/access.json` が存在する場合のみ効く（無ければ従来通り無制限）。形式は `{"default": ["alice","bob"], "<task_type>": [...]}`。accept 操作者は `RIG_USER` 環境変数 → `git config user.name` の順で解決され、該当 task_type（無ければ `default`）の許可リストに無ければ `accept` は拒否される。チーム/組織で「誰でもacceptできる」を避けたい場合にのみ導入する。

### 署名付き来歴（`verify-provenance`・#299）

`accept` は成功のたびに `.rig/runs/<task_id>/provenance.json`（task_type/recipe/base/gate結果/checks を含むレコード＋署名）を書く。鍵は `.rig/provenance.key`（初回accept時に自動生成・gitignore済み・第三者と共有しない）で HMAC-SHA256 署名する。`workbench.py verify-provenance <task_id>` で署名検証でき、レコードまたは鍵が事後に改変されていれば `✗ INVALID` で exit 1 になる。

**スコープの誠実な明示**：これは非対称鍵（Ed25519/SLSA）による第三者公開検証ではない——鍵を持つ**同一環境内での事後改ざん検知**にとどまる（stdlib-onlyのworkbench.py依存原則を保つための意図的な選択）。SLSA相当の公開検証が要る場合は別途の仕組みが必要と案内する。

#### 鍵として使えないファイルの扱い

HMAC は鍵が空でも署名できてしまう。そのため16バイト未満のファイルは鍵として拒否する。空ファイル、`echo >` が残す改行1バイト、切り詰められたコピーなどが該当する。rig 自身が生成する鍵は常に32バイトなので、この下限で拒否されることはない。

署名する側（`accept`）は、使えないファイルを退避してから新しい鍵を生成する。退避先は `.rig/provenance.key.unusable` で、既にあれば `.unusable-2`, `.unusable-3` と続く。番号は既存の最大値の次を使うため、途中を削除しても名前は再利用されない。上書きはしないので旧バイト列は消えない。シンボリックリンクの先にも書き込まない（リンク自体を退避する）。

鍵の取得は squash の**前**に行う。退避や生成は失敗しうる操作なので、何も適用されていない位置で止める。退避そのものができないときも拒否する。いずれも exit 2 で、`--force` 時は `accept_refused`（reason: `provenance_key_unavailable`）として記録する。

退避したときに出る警告は 3 種類あり、どれが出たかが後の判断を決める。パスは実際には絶対パスで出る。

```
[WARN] /path/to/repo/.rig/provenance.key held 8 byte(s) when this process read it, below the 16 a signing key must have. It has been moved to provenance.key.unusable and a new key generated; anything signed with the moved file no longer verifies
[WARN] /path/to/repo/.rig/provenance.key could not be read as a key by this process (the permissions may not allow it). It has been moved to provenance.key.unusable and a new key generated; its contents are unread, so whether anything signed with it still verifies is unknown — read it before deleting it
[WARN] /path/to/repo/.rig/provenance.key could not be read as a key by this process (it is not a regular file, such as a FIFO, a directory, a device, or a symlink that resolves to nothing). It has been moved to provenance.key.unusable and a new key generated; a path of that kind is never read as a key, so nothing was signed with what was moved; identify it rather than opening it, because reading a FIFO blocks until something writes
```

3 行は末尾が違う。`anything signed with the moved file no longer verifies` で終わるのは `held N byte(s)` の側だけで、長さを測れた側にしかこの断定の根拠がないからである。`the permissions` の側は、中身を読めていないので検証できるかどうかも分からない、と言うにとどまる。`it is not a regular file` の側は、そもそも鍵として読まれない種類のパスなので、それで署名されたレコードは無い。種類を `stat` できなかったときは、読めていないものを「署名に使われていない」と言い切る方が危険なので、`the permissions` の側に出る。退避したファイルを消してよいかも、3 種のどれが出たかで決まる。

- `held N byte(s)` の側：消してよい。16 バイト未満であり、`verify-provenance` も `govern audit verify` も同じ規則で拒む。そのファイルで署名済みのレコードは、以後検証できないままになる。
- `the permissions` の側：消してはいけない。この行は中身を読めなかったと言っているだけで、中身が本物の鍵でないとは言っていない。権限やパスの途中のディレクトリだけが問題で、バイト列は無傷という場合がある。本物の鍵であれば、そのファイルで署名済みのレコードを検証できるのはそのファイルだけである。行自体も、消す前に読めと言っている。権限を直して `.rig/provenance.key` に戻せば、そのファイルで署名済みのレコードは再び検証できる。その代わり、新しい鍵で署名したレコードの側が検証できなくなる。
- `it is not a regular file` の側：正体を確かめてから消す。FIFO・ディレクトリ・デバイス・解決先の無いシンボリックリンク（自分を指すものを含む）など、通常ファイルでないものは鍵として読まれたことがないので、失われるレコードは無い。ただし FIFO を `cat` すると書き込み側が現れるまで止まるので、中身は見ずに種類だけを確かめる。見るのは退避先の `.rig/provenance.key.unusable` であり、`ls -l` もそちらに向ける。`.rig/provenance.key` は新しい鍵に置き換わっていて、そちらを見ると通常ファイルに見える。鍵のパスにそれがあった理由の方が、退避したもの自体より重要である。

検証する側（`verify-provenance`）は鍵を**読むだけ**で、生成も置換もしない。鍵が無い場合も、鍵として使えない場合も、`verify-provenance` はどちらも「検証できない」として扱う。出力は `signature: ✗ INVALID (record or key may have changed)` で exit 1 である。つまりレコードに一切触れていなくても、鍵が入れ替わっていれば INVALID になる。この点をユーザーに伝えると、原因の切り分けが早い。`govern audit verify` と共有しているのは、何を鍵と見なすかの規則（16 バイトの下限）である。鍵のパスを読む関数（`ledger.observe_key_file`）も共有する。`verify-provenance` も、退避する側も、`govern audit verify` も、いまはこの 1 つを呼ぶ。以前は 3 か所に同じ処理が手書きされていて、片方だけが直ると食い違った。ただしこの関数は `stat` と読み取りの 2 回の呼び出しで、両者の間は不可分ではない。その間に別プロセスが種類を変えると、先に見えた種類で報告される。`govern audit verify` の側は、鍵が存在するのに使えない場合に、署名検査が落ちたことを問題として報告する。鍵が無い場合は、署名付きのエントリがあるときにだけ問題として報告する。

鍵が存在するのに使えないときの問題文は 3 種類ある。どれが出たかで、鍵を直して再実行するのか、そのファイルで署名済みのエントリの検証を諦めるのかが決まる。`govern audit verify` は読むだけなので、退避は起きない。鍵は `.rig/provenance.key` に置かれたままである。退避と鍵の生成をするのは `accept` の側だけである。

```
.rig/provenance.key exists but could not be read as a key (it holds 8 byte(s), below the 16 bytes a signing key must have), so no signature was checked; the hash chain was still checked. There is nothing to repair on that file — every reader refuses it and entries signed with it can never be verified again. The next `accept` sets it aside under .rig/provenance.key.unusable, numbered past any already there, and then generates a key, or refuses without generating one if it cannot move it; this problem is then replaced by `signature does not verify` on every entry signed before it, or by `unsigned, but this repository has a provenance key` where there were none, and neither goes away
.rig/provenance.key exists but could not be read as a key (the permissions may not allow it), so no signature was checked; the hash chain was still checked. Fix the permissions on it and on the directories above it, then re-run; its contents are unread, so whether these entries still verify is unknown until something can read it
.rig/provenance.key exists but could not be read as a key (it is not a regular file, such as a FIFO, a directory, a device, or a symlink that resolves to nothing), so no signature was checked; the hash chain was still checked. Find out what is at the key path — no entry in this ledger was signed with it, because a path of that kind is never read as a key, so there is no key to recover. Identify it rather than opening it, because reading a FIFO blocks until something writes. The next `accept` sets it aside under .rig/provenance.key.unusable, numbered past any already there, and then generates a key, or refuses without generating one if it cannot move it; this problem is then replaced by `signature does not verify` on every entry signed before it, or by `unsigned, but this repository has a provenance key` where there were none, and neither goes away
```

3 行は冒頭の 59 文字が同じである。丸括弧が開くところまで、どの行も区別がつかない。`so no signature was checked; the hash chain was still checked` も 3 行に共通である。この 1 文はどの行でも成り立つので消していない。違うのは丸括弧の中と、末尾の 1 文である。読み分けるならその 2 か所を見る。

- `it holds N byte(s)` の側：直すものは無い。長さを測れていて 16 バイト未満なので、そのファイルで署名済みのエントリは以後検証できない。次の `accept` が `.rig/provenance.key.unusable` へ退避して鍵を作る。退避名は既にある最大の番号の次になるので、`.unusable-2`・`.unusable-3` のこともある。実際の名前は `accept` 側の警告に出る。`govern audit verify` はこの名前を出さない。退避に失敗すれば、鍵を作らずに `accept` が拒否する。**その後この問題は消えるが、代わりに `signature does not verify` が既存の署名付きエントリすべてに出る。**これは改竄と同じ見た目の行である。消えたことを直ったと読まない。署名付きエントリが 1 つも無い台帳では、代わりに `unsigned, but this repository has a provenance key` が出る。どちらも消えない。
- `the permissions` の側：そのファイルと上位ディレクトリの権限を直して、もう一度実行する。何も測れていないので、本物の鍵が無傷で残っている場合がある。読めるようになるまで、署名の正否を決めない。種類を `stat` できなかった場合もここに出る。
- `it is not a regular file` の側：何がそこにあるのかを、開かずに調べる。FIFO を `cat` すると書き込み側が現れるまで止まるので、`ls -l .rig/provenance.key` で種類だけを見る。この行が示すのは FIFO・ディレクトリ・デバイス・解決先の無いシンボリックリンク（自分を指すものを含む）の 4 種。ただし、これが全部ではない。`observe_key_file` は通常ファイル以外を読まないので、そこにあるもので署名されたエントリは無く、復旧できる鍵も無い。次の `accept` が `.rig/provenance.key.unusable` へ退避して鍵を作る。退避名は既にある最大の番号の次になるので、`.unusable-2`・`.unusable-3` のこともある。実際の名前は `accept` 側の警告に出る。`govern audit verify` はこの名前を出さない。退避に失敗すれば、鍵を作らずに `accept` が拒否する。**その後は `signature does not verify` が既存の署名付きエントリすべてに出る。**そこにあったもののせいではなく、鍵が入れ替わったからである。署名付きエントリが 1 つも無い台帳では、代わりに `unsigned, but this repository has a provenance key` が出る。どちらも消えない。

この 4 種がどれもこの行に届くのは、`FileStore.presence` の答え方による。リンクを辿らず、パスそのもの（ディレクトリ内の名前）を見て present / absent / unknown を答える。リンク先を見る問いなら、壊れたシンボリックリンクは「無い」と報告されてしまう。以前は `is_file` と `is_dir` しか無く、どちらも「はい」と言わない種類は `is absent` の側に回っていた。`accept` の側は同じパスを退避していたので、2 つのコマンドが同じ状態について違うことを言っていた。`stat` そのものが拒まれた場合は unknown になり、「ある」側として扱う。読めなかったことを「鍵が消えた」と報告しないためである。

### Assurance Receipt（`receipt`・#428）

```
python3 scripts/workbench.py receipt [<task_id>] [--json|--markdown]
python3 scripts/workbench.py receipt [<task_id>] --verify
```

「なぜこの変更を accept してよいのか」を1枚にまとめた `rig.assurance-receipt/v1` を
`.rig/runs/<task_id>/assurance.json` と `assurance.md` に書く。**投影であって判定ではない**——
gate も来歴も承認もすでに決まったものを写すだけで、receipt 側で acceptance を再判定しない。

3点だけ注意して読む：

- **未記録は成功ではない**。producer の runtime/model、verifier の identity、両者の独立性は
  rig が現状**記録していない**。これらは `{"observed": false, "reason": "..."}` として出る。
  独立性の verdict は `independent` ではなく `unrecorded`——記録が無いことを
  「独立していた」と読み替えない。
- **worktree はサンドボックスではない**。isolation は `git-worktree` / `main-tree` であって、
  eval 側の `none/agent-policy/os-enforced` ランクは使わない。OS が保証していない境界を
  同じ語で呼ばない。
- **陳腐化を検出できる**。receipt は投影元ファイルの sha256 を持つ。`--verify` は内容を
  再計算し、gate を後から override した等で変わっていれば `invalidated` として exit 1 する
  （mtime ではなく内容で判定する）。

`final_status` は task 状態（`running`/`accepted`/`discarded`）と gate 状態
（`passed`/`passed_with_warnings`/`pending`/`skipped`/`failed`）の**写像**で、判定ではない。
`accepted-over-failed-gate` / `accepted-over-unresolved-gate` / `accepted-without-gate` は
「accept されたが、その根拠はこれだけだった」を隠さないための語。
`waiting-approval` だけは記録済みの承認判断から導くが、**quorum を満たすかの再評価はしない**
——それは `govern` の判断であり、2つ目の意見はここに置かない。

署名は増やさない。`accept` が書く `provenance.json` の HMAC 署名を**参照**し、
それが今も検証できるかを報告するだけ——同じ事実に対する2つ目の署名は、食い違ったときに
どちらが正かを説明できなくなる。

### Bring Your Own Orchestrator（`import` / `contract`・#429）

```
python3 scripts/workbench.py import --head <commit|ref> --base <branch> --type <task_type> \
    --producer <name> [--producer-runtime <name>] [--producer-run-id <id>] [--producer-url <url>] \
    [--producer-claim <name>=<value>] [--summary <file>]
python3 scripts/workbench.py contract [<task_id>] [--json]
```

rig が**作っていない**変更——外部 orchestrator・CI ジョブ・他人のブランチ——を、
ふつうの workbench task として登録する。仕掛けは1行だけ：**task ブランチを
imported commit の位置に作る**。以降 `base..branch` が外部の変更そのものになるので、
`diff` も7本のセンサーも gate も governance も `accept` も署名付き来歴も receipt も、
何も区別せずに動く。「imported task は検証を省略できない」は方針ではなく**構造**で成り立つ
——accept の第二経路が存在しないから。

読むときの4点：

- **producer の自己申告はゲートに届かない**。`--producer-claim tests=passed` は task と
  receipt に `gate_effect: "none"` 付きで記録されるだけで、`acceptance.json` へ至る経路が
  コード上に無い。自分の仕事を自分で採点した orchestrator は、rig の判定の**隣**に
  何かを置いただけ。
- **caller ごとに規則を変えない**。gate/accept/governance のソースに producer 名が
  出てこないことをテストが構造的に検査する。特定の orchestrator にだけ緩いゲートは
  ゲートではない。
- **名前は commit ではない**。`--head refs/heads/foo` は動きうる名前、`--head <sha>` は
  動かないオブジェクト。両方受けるが、どちらだったかを記録し、`immutable` と
  陳腐化判定に反映する。**ずれうる ref は2本**——producer の ref（名前を渡した場合）と、
  rig が持つ task ブランチ（誰かが worktree に commit した場合）。後者の方が危険で、
  `accept` が squash-merge するのはそちらだから、receipt が名指しした commit と
  実際に入る commit が食い違う。どちらかが動けば `contract` は `not-acceptable`、
  `receipt --verify` は stale。digest では検出できない変化なので ref を引き直して判定する。
  ブランチが消えている場合は `moved: false` ではなく `applicable: false` と理由を返す
  ——「測っていない」を「動いていない」と書かない。
- **diff summary は導出だと明記する**。`accept` は diff summary の欠落を
  **`--force` でも越えられない**構造条件として扱う。headless な producer は書かないので、
  `import` が commit message から導出し、「**No reviewer wrote this**」と本文に書く。
  `--summary <file>` で人が書いたものを渡せば `authored` として記録される。

`contract` は外部 caller が分岐するための答えで、**`die()` を一切呼ばない**。
workbench の停止は 2 種類ある：`state.die` は「答えを出せなかった」で exit 2
（タスク ID の誤り、壊れた state、git の失敗）、`state.reject` は「rig が見て否と判断した」
で exit 1（未達ゲート、governance のブロック、accept 権限なし）。`contract` は
`die` の SystemExit も捕まえて、exit だけでなく `execution-error` の結果ごと返す。

| status | exit | 意味 |
|---|---|---|
| `acceptable` | 0 | rig のゲートが通した |
| `not-acceptable` | 1 | rig が見て、通らなかった |
| `execution-error` | 2 | rig が答えられなかった（未判定） |
| `pending` | 3 | まだ決まっていない |

`pending` を隣に畳まないのは意図的：`not-acceptable` に畳むと poller が「実行中」を
「拒否」と読み、`acceptable` に畳むとゲートが何も言っていない変更をマージする。
人が failed gate を `--force` で越えた場合は `not-acceptable` ＋
`final_status: accepted-over-failed-gate`——適用はされたが、rig は保証していない。

詳細と統合例は `docs/byo-orchestrator.md`。

## 本番アウトカムへのフィードバックループ（`record-commit`/`record-outcome`/`trace-commit`・#289/#300）

acceptance-gateはmerge時点の**予測**にすぎない。以下の3コマンドで、実際に何が起きたかを事後に突き合わせられるようにする：

1. `python3 scripts/workbench.py record-commit <task_id> [<sha>]` — ユーザーが`git commit`した後、最終commit SHAをtaskに紐付ける（省略時は現在のHEAD）。`accept`はstagedで止まるため、このリンクが無いと後から逆引きできない。
2. `python3 scripts/workbench.py record-outcome <task_id> --status ok|incident --note "<詳細>"` — 本番で実際に何が起きたかを記録する（drillが合成バグで検出率を測るのに対し、こちらは実世界での的中率の実測データ）。
3. `python3 scripts/workbench.py trace-commit <sha>` — commit SHAからtask-idを逆引きし、gate予測（accept時のgate状態）と記録済みアウトカムを突き合わせる。`incident`が記録されている場合、`git revert`の計画（コマンド・PRタイトル/本文案）を下書きとして提示する——**自動でrevertやPR作成はしない**。実行はユーザーまたはGitHub連携ツール（`gh pr`系）に委ねる。

「gateが通したものは本当に安全だったか」を継続的に較正する材料として使う。

マージ後の観測（ブリーフ段 9）:

- `record-outcome` は記録のたびに `observations.jsonl` へ追記し、履歴として残す。`outcome.json` は最新の 1 件である。
- `--source person|ci|deploy-check|monitor` で、どこで観測したかを書く。`--url` で、観測した元へのリンクを残す。
- `--commit <sha>` は、task id の代わりにコミットから task を引く。対象は `record-commit` で結び付けたコミットか、`import` した head である。マージ後のジョブは task id を知らないため、こちらを使う。
- `--fixed-by <task_id>` は、直した task と双方向に結び付ける。修正の task の `task.json` には `fixes` が付く。修正もほかの変更と同じく `import` → `contract` を通す。

## `/rig confidence [<task_id>]`

```
python3 scripts/workbench.py confidence [<task_id>]
```

drill実測の検出率(persona別)を、二値のpass/failに加えた**補助情報**として提示する。`<task_id>`を指定すると、その task の`review.json`に記録済みのreviewer全員について確信度を`acceptance.json`の`reviewer_confidence`に記録する(既存のgate判定ロジックは変えない)。閾値(既定70%)未満は「⚠ 低確信」と表示され、追加レビュアー投入を**提案**する——自動では投入しない(判断は人/AIに委ねる)。drill未実施のpersona/問題種別は「未計測」のまま扱い、確信度を捏造しない。

## `/rig discard [<task_id>] [--yes]`

```
python3 scripts/workbench.py discard <task_id>
```

**task_id を省略してはならない**（最新 task の自動選択は誤爆リスクが高いため discard だけは明示必須。スクリプト側も `--yes` なしの1回目呼び出しでは変更ファイル一覧を表示するだけで実際には削除しない＝プレビュー）。

1. 1回目は `--yes` なしで呼び、破棄対象の変更ファイル一覧を提示する。
2. ユーザーに確認を取ってから `--yes` を付けて再実行する。
3. 完了後、「worktree/branch は削除したが run log（`.rig/runs/<task_id>/`）は残る」旨を明示する。

## `/rig log [--limit N] [--json]`

```
python3 scripts/workbench.py log --limit <N>
```

出力（task id・実行日時・入力タスク・recipe・gate 結果）をそのまま提示する。「選択された recipe」「実行 step」「最終状態」「変更ファイル一覧」のうち log 一覧に出ない詳細（実行 step 一覧・変更ファイル一覧）が要る場合は、該当 task の `status <task_id>` / `diff <task_id>` を続けて呼ぶよう案内する（1コマンドに詰め込みすぎない・既存サブコマンドの再利用）。

## `/rig board [--all]`

```
python3 scripts/workbench.py board [--all]
```

**複数タスクを並行で進めているときの単一の確認場所**。`/rig:go` を何度も直接叩いた場合でも、`/rig:queue go --provider rig` で並列 dispatch した場合でも同じ一覧に出る。全ての task が `.rig/runs/` に集約されるためだ。既定は非終端状態（`running`/`gate_passed`/`gate_failed`）のみ表示——`accepted`/`discarded` まで含めたい場合は `--all`。出力（task_id・input・type/recipe/mode/最終 step/gate）をそのまま提示する。整形の追加は不要。

「ターミナルをいくつも開いていて何をしていたか忘れる」状況は、このコマンド1つに集約することで解消する——ユーザーが並行タスクの状態を尋ねたら、まず `board` を提案する。

## `/rig cockpit`

```
python3 scripts/workbench.py cockpit
```

**board・gate・drill・cost・auditを一画面に集約するMission Control（read-only・#307）**。新しい常駐サービスやDBは持たない——既存の`.rig/runs/`・`drill-results.jsonl`・`runs.jsonl`・`audit.jsonl`を読むだけで完結し、`board`/`stats`/`audit`/`confidence`が既に持つ集計関数をそのまま再利用する（二重実装しない）。出力は6段構成：

1. **Run timeline** — アクティブtaskの一覧（`board`と同じ非終端状態のみ）
2. **Gate radar** — 全taskのgate状態別集計（`stats`と同じ`gate_status_counts`）
3. **Reviewer confidence** — drill実測の検出率（`/rig confidence`と同じ`aggregate_drill_confidence`。未計測は「Unmeasured」と明示——空欄を健全と誤読させない）
4. **Cost meter** — `.rig/runs.jsonl`のtoken_usage合計（`orchestrate.py runs --cost`と同じデータソース。詳細な recipe/provider別内訳は`runs --cost`側を案内する）
5. **Safety strip** — force-bypass件数（`audit`と同じ`force_bypass_counter`）
6. **Next action rail** — `gate_passed`（diff/accept待ち）・`gate_failed`（要修正 or discard）のtask_idを直接案内

**v1は完全にread-only**——accept/discard等の破壊的操作はここでは一切行わず、次に打つべき既存コマンドを案内するだけ。出力はそのままユーザーに提示してよい（整形の追加は不要）。ユーザーが「全体を一目で見たい」「今何をすればいいか教えて」と言ったら、`board`より先にこのコマンドを提案する。

## `/rig review <task_id> --set <persona>=<verdict> [--body <persona>=@<path>]`

```
python3 scripts/workbench.py review <task_id> --set security-reviewer=APPROVE --set design-reviewer=REJECT
python3 scripts/workbench.py review <task_id> --set design-reviewer=REJECT --body design-reviewer=@/tmp/design.md
```

review 系 step（`review-diff`/`parallel-review`/`pr-review`）で reviewer persona の verdict が確定したら記録する。verdict は `APPROVE`/`REJECT`/`APPROVE_WITH_CONDITIONS`。gate の合否そのものには影響しない**観測専用**の記録で、`/rig stats` の「Verifier behavior」（ゴム印検知）に使われる。review 系タスクの RUN では、review-gate の集約結果が出た時点でこのコマンドを呼ぶ運用にする。

`--body <persona>=@<path>` は任意で、その reviewer の本文全文を PATH から読んで `.rig/runs/<task_id>/reviews/<persona>.md` に永続化する（`--set` で verdict を出した persona にのみ付けられる・繰り返し可）。verdict ラベルは `file:line` の証拠アンカーを捨ててしまうので、後から `/rig scan-anchors --diff <task_id>` で検査したいなら本文ごと残す。`review.json` の形は変わらない。

ホスト組み込みのレビューskillをネイティブ・レーンとして使った場合（`parallel-review` ②参照）、その票も **`native-code-review`**／**`native-security-review`** という persona 名で同様に記録する——組み込み skill も persona と同じくゴム印検知・履歴集計の対象にする（測れないレビュアーを増やさない）。

## `/rig stats [--recipe R] [--verifier P] [--last Nd]`

```
python3 scripts/workbench.py stats [--recipe bugfix] [--verifier security-reviewer] [--last 30d]
```

`.rig/runs/` 配下の全 task を集計し、そのまま提示する（Runs/Accepted/Discarded/Failed gate のサマリ→Most used recipes→Gate results→Verifier behavior）。**`Warning:` 行が出た場合は必ずそのまま伝える**——`<persona> has 0 rejects across N runs. Possible rubber-stamp behavior.` は N≥5 かつ REJECT 0 件の reviewer に対する自動検知であり、ゴム印化（何でも通す reviewer）の疑いを人に気づかせるための唯一のシグナル。黙って握りつぶさない。verdict が一件も記録されていない場合は「未記録」の旨を伝え、`/rig review` での記録を促す。

## `/rig gc [--older-than <N>d] [--dry-run]`

```
python3 scripts/workbench.py gc [--older-than 14d] [--dry-run]
```

視覚検証成果物（`.rig/runs/<task_id>/visual/` と `.rig/visual/adhoc/*`、`patterns/visual-artifacts` が正本）の age-based 処分。閾値は既定14日（`--older-than <N>d` で変更、例 `7d`）。task の status（accepted/discarded/running）は問わない——画像は再生成可能な検証手段であって恒久記録ではない。**ソース・worktree・branch には一切触れない**。

同じ実行で、**消えた rig worktree に残った Codex の仲介役**（Codex プラグインの `app-server-broker.mjs` と、その下の `codex app-server`・MCP サーバー）も止める。対象は、作業ディレクトリがこのリポジトリの rig worktree 置き場（`default_worktree_path` の親と `.rig/worktrees/`）の下にあり、そのディレクトリが消えているか、もう worktree でないものだけ。生きている worktree や rig の外のディレクトリを作業場所にしている仲介役は止めない。止め方はプラグインの `SessionEnd` フックと同じ（`broker/shutdown` → 終わらなければプロセスグループに SIGTERM → 状態ファイル削除。`rig_workbench/codex_broker.py`）。`discard` など worktree を消す経路では、削除の直前に同じ処理が自動で走る。

1. まず `--dry-run` で呼び、`[dry-run] remove: <path>/ (<age> days old)` と `[dry-run] stop Codex broker: pid <N> cwd <path> (<理由>)` の候補一覧をそのままユーザーに提示する。
2. ユーザーの確認を得てから `--dry-run` なしで再実行する（discard と同じプレビュー→実行の二段。スクリプト自体は `--dry-run` なしで即削除するため、確認はこの instruction 側の責務）。
3. `Nothing to remove.` の場合はそのまま伝えて終了する。

## `/rig audit [--limit N] [--action A] [--since YYYY-MM-DD]`

```
python3 scripts/workbench.py audit [--limit 10] [--action accept_force] [--since 2026-07-01]
```

`accept --force` の恒久記録（`.rig/audit.jsonl`）の一覧。action は 2 種あり、持つ欄が違う。`accept_force` は squash が適用された force である。欄は ts・action・task_id・bypassed 基準・gate 状態・failed checks。`accept_refused` は accept が拒んだ force である。経路は 8 本あり、`reason` の値で区別する。`branch_unresolvable` は task の branch が解決しない場合である。`governance` は定足数・権限・waiver による拒否である。`worktree_missing` は worktree が無い場合、`worktree_dirty` は worktree が汚れている場合である。`branch_empty` は base の上に commit が無い場合である。`main_tree_dirty` は main tree が汚れている場合である。`provenance_key_unavailable` は署名鍵を用意できなかった場合である。`squash_failed` は衝突、または git が merge 自体を拒んだ場合である。**8 本のいずれでも、作業ツリーには何も残らない。** 前の 7 本は squash の前に拒む。`squash_failed` は失敗した squash を `git reset --hard HEAD` で巻き戻す。欄は bypassed 基準も gate 状態も無く、代わりに reason・detail・実行者（actor）を持つ。`workbench.py audit` は 2 行目をこの 2 種で書き分ける。出力はそのまま提示する——整形の追加は不要。**ただし件数は上限つきである。** 同じ事象は 1 日あたり 4 行までしか書かれない。4 行目は `collapsed` を持つ。一覧では `(+3 more like it that day; further repeats that day were not recorded)` と出る。この行がある日の件数は「4 件」ではなく「4 件以上」である。実測では、拒まれた force を 50 回起こしても 4 行しか残らない。件数を答えるときはこの但し書きを付ける。絞り込みは `--limit`（最新 N 件）・`--action`（例 `accept_force`。拒まれた側は `accept_refused`）・`--since`（YYYY-MM-DD 以降）。

``No records (entries are appended by `accept --force`).`` の場合は「force-bypass の履歴が無い＝gate を押し切った accept が一度も無い」ことを意味するので、その旨をそのまま伝える。ユーザーが「force で通した履歴を見たい」「gate を無視した accept が無いか確認したい」と言ったらこのコマンドを提案する（**読み取り専用**——記録の追記は `workbench.py accept --force` 側が自動で行い、ここからは書き込まない）。

## `/rig scan-secrets [paths…] [--diff <task_id>]`

```
python3 scripts/workbench.py scan-secrets [paths…]
python3 scripts/workbench.py scan-secrets --diff <task_id>
```

決定論シークレットスキャン（gate 基準 `no_secret_leak` の機械センサーと同一実装）。引数なしはカレントディレクトリ全体、paths 指定でファイル/ディレクトリ、`--diff <task_id>` は該当 task worktree の base commit からの差分（追加行＋未追跡ファイル）だけを走査する（paths と `--diff` の同時指定は不可）。検出対象は既知クレデンシャル形式（AWS/GitHub/Slack/Anthropic/OpenAI/Google のキー・PEM 秘密鍵・JWT）＋汎用の高エントロピー検出（lockfile・`node_modules/` 等はエントロピー検出のみ許容リストで除外——名前つきパターンはそこでも走る）。

1. 出力の抜粋は**常にマスク済み**（先頭4文字＋末尾2文字のみ残る）——秘密の生値は findings に含まれないため、出力はそのままユーザーに提示してよい。検出ありは exit 1。
2. `workbench.py gate` は評価のたびにこの scanner を task diff に自動適用し、findings があれば `no_secret_leak` を **failed** にする（warning ではない＝accept を機械的に止める。schema センサーと違い fail-grade）。
3. **この criterion に `--set` の逃がし方は無い**。`gate <task_id> --set no_secret_leak=passed` はセンサーの測定と食い違うので拒否され（exit 2＝使い方の誤りで、gate 失敗の 1 とは別）、記録に残るのはセンサーの `failed` のほうである。diff から findings を取り除いて `gate` を評価し直せば、`--set no_secret_leak=passed` は測定と一致するので受け付けられる。センサーが自分で書くのは findings の有無までで、pass そのものは書かない。人が偽陽性と確認した上で進めるなら `accept --force` だけが道で、`.rig/audit.jsonl` と provenance に残る。判断せず黙って通さない——必ずユーザーに findings を見せてから提案する。

## `/rig scan-ja-prose [<task_id>]`

`python3 scripts/workbench.py scan-ja-prose <task_id>` に委譲する。gate の `ja_lint_clean` センサーと同じ検査を、task の worktree の diff（base からの追加行と未追跡 file）に限って走らせ、`file:line:col: severity [rule] message` で出す。error があれば exit 1、warning だけなら 0。diff に日本語の散文が無ければその旨を出して 0。

- 検査は `rig_workbench/ja_textlint.py`（`rig-wb ja-lint`）で、規則の正本は `facets/policies/japanese-textlint-rules`。project の `.claude/ja-textlint.json` があればそれを読む。
- **判定は書き換えない。** 表示だけ。gate の状態を動かすのは `gate` の評価で、`ja_lint_clean` はセンサーが毎回書き直すため `--set ja_lint_clean=passed` は次の評価で上書きされる。人の手が残るのはセンサーより厳しい側だけ。`--set ja_lint_clean=failed` は lint が clean でも維持される。
- 相方の `ja_prose_ai_smell_reviewed` はこのコマンドの対象ではない。あれは `ai-smell-reviewer` の verdict（`review --set ai-smell-reviewer=…`）を写す criterion で、`scripts/prose_rhythm.py` の数値は読まない。

## `/rig scan-injection [paths…] [--diff <task_id>]`

```
python3 scripts/workbench.py scan-injection [paths…]
python3 scripts/workbench.py scan-injection --diff <task_id>
```

決定論プロンプトインジェクション・マーカースキャン（gate 基準 `no_injection_markers` の機械センサーと同一実装）。引数なしは repo の **prose 面**（エージェントが指示として読み込む repo 管理下のファイル＝`.claude/rig.md`・`.claude/rig/knowledge/**`・`.claude/rig/personas/**`・`.rig/recipes/*.md`）、paths 指定でファイル/ディレクトリ、`--diff <task_id>` は該当 task worktree の base commit からの差分（追加行＋未追跡ファイル）**＋その worktree の prose 面全文**を走査する＝gate センサーが見るものと同一（paths と `--diff` の同時指定は不可）。検出クラスは2種：**不可視/bidi Unicode**（zero-width・bidi 制御 U+200B–200F / U+202A–202E / U+2060–2064 / U+FEFF。ソースにも散文にも正当な用途がない＝**fail-grade**）と**指示上書きフレーズ**（"ignore previous instructions" 等。プロンプトについて書かれたドキュメントが正当に含みうる＝**warning-grade**）。

1. 出力の抜粋では不可視文字が `<U+XXXX>` エスケープとして描画される（生の不可視文字は findings に含まれない）ため、出力はそのままユーザーに提示してよい。検出ありは exit 1。
2. `workbench.py gate` は評価のたびにこの scanner を自動適用し、不可視 Unicode 検出で `no_injection_markers` を **failed** に（accept を機械的に止める）、フレーズのみなら **warning** にする。同様に、gate 評価ごとに anti-tamper センサー（`no_gate_tampering`）も走る——task diff 中の `.rig/gates.json`・`.rig/recipes/`・CI workflow の編集は fail-grade、bugfix/feature task での既存テスト改変・assert 削除・skip マーカー追加は warning-grade（こちらは gate 内蔵センサーのみで単独 scan コマンドは持たない）。
3. 偽陽性だと人が確認しても、`--set no_injection_markers=passed`（`no_gate_tampering` も同じ）は拒否される（exit 2）。findings を diff から消して評価し直せば、`--set no_injection_markers=passed` は測定と一致するので受け付けられる。センサーが自分で書くのは findings の有無までで、pass そのものは書かない。そのまま進めるなら `accept --force` だけが道で、`.rig/audit.jsonl` と provenance に残る。判断せず黙って通さない——必ずユーザーに findings を見せてから提案する。
4. **`--deps`（#320・明示opt-in）**：依存ツリー（`node_modules`/`vendor`/`third_party`）配下の**prose面のみ**（`*.md`/`*.rst`/`*.txt`——ソースコードは対象外）を走査する。サードパーティ依存のドキュメントにエージェント向けの隠し指示を仕込むサプライチェーン攻撃（依存のREADMEがエージェントに出力削除を指示していた実例）への対抗。既定面には**決して含めない**（巨大ツリーの常時走査はコストが見合わない＋AI系ライブラリのREADMEはプロンプト例を正当に含むためフレーズ検出の偽陽性が多い）。検出時の推奨アクション（文脈確認→本物ならピン止め/隔離/上流報告。不可視Unicodeは正当な用途ゼロなので即隔離）は出力自体に含まれる。

## `/rig stream-checks [<task_id>] [--watch --interval N --max-passes M]`

```
python3 scripts/workbench.py stream-checks <task_id>
python3 scripts/workbench.py stream-checks <task_id> --watch --interval 5
```

**実装中の軽量ストリーミングチェック（#302）**。高速な機械センサー4種（secret/injection/destructive——diffスコープ／evidence-anchor——`.rig/runs/<task_id>/reviews/*.md`スコープ。いずれもLLM不要・数十ms）をその場で走らせ、findingsを**ヒントとして**表示する。長い実装stepで「verifyまで待って指摘をまとめて食らう」手戻りを減らすための、gateの**プレビュー**。

- **構造的にgateをブロックできない**: このコマンドはacceptance.jsonを読みも書きもせず、常にexit 0。合否は従来通りgate評価（同じ検出器がそこでもう一度走る）が決める。
- **opt-in**: 何も自動では呼ばない。`implement.md`が「実装の節目で呼んでよい」と案内するのみ（小さい変更では不要）。
- `--watch --interval N`はポーリング監視（diff・untrackedファイル名・記録済みreview本文のhashが変わったときだけ再表示——静かなworktreeでは黙る）。review本文はworktreeの外（`.rig/runs/`配下）にあるため、diffだけを見るhashではanchorセンサーが再発火しない。hashは4センサー共通なので、本文の変更で他3センサーのヒントも再表示される（常にexit 0・書き込みなしなので再表示は無害。取りこぼしのほうが危険という判断）。`--max-passes M`で回数を制限（テスト/CI用）。

## `/rig stale-refs [paths…]`

```
python3 scripts/workbench.py stale-refs [paths…]
```

manifest・知識層の**経年劣化検知**（#316）。引数なしは `.claude/rig.md`＋`.claude/rig/knowledge/**/*.md`、paths指定でファイル/ディレクトリを走査し、**バッククォートで引用された相対パス参照のうち、実在しなくなったもの**をWARNとして列挙する。ルールファイルに残った死んだパスは後続タスクの探索を汚染し続ける——鮮度スタンプ（wikiの`reviewed_at`）が時間の代理指標なのに対し、これは「参照先がまだ在るか」の直接シグナル。

- **保守的な抽出**（誤検知を出さないことを最優先）: バッククォート引用・2セグメント以上・拡張子か末尾`/`つきのトークンのみ。URL・絶対パス・`~`・プレースホルダ（`<>`・`{}`・`*`・`$`・`path/to`・`...`）・コードフェンス内は対象外。**地の文のパスは意図的にスコープ外**（パースなしでは誤検知工場になる）。
- **解決は祖先ディレクトリ歩き**: 参照元ファイルのディレクトリからルートまでのどこかで実在すればOK（SKILL.mdはskillディレクトリ相対で語る、という文書の習慣に合わせる）。
- **WARNのみ・exit 0**（検出があってもブロックしない）: 消すか直すか「これから作るパスだから残す」かは人/モデルの判断。`.rig/`（実行後にのみ存在するランタイム状態）は既定で除外。
- rig自身のリポジトリではvalidate.pyの`check_stale_refs`が同じロジックをshipped docs 201ファイルに適用している（他文脈の構造例——ユーザープロジェクトの`video/`や`src/`等——は明示除外リストで管理）。

## `/rig scan-destructive [paths…] [--diff <task_id>]`

```
python3 scripts/workbench.py scan-destructive [paths…]
python3 scripts/workbench.py scan-destructive --diff <task_id>
```

決定論の破壊的コマンドスキャン（gate 基準 `no_destructive_operation` の機械センサーと同一実装・#315）。引数なしはカレントディレクトリ、paths 指定でファイル/ディレクトリ、`--diff <task_id>` は該当 task worktree の base commit からの差分（追加行＋未追跡ファイル）＋**大量削除カウント**を走査する。検出は2段階：

- **fail-grade**（文脈によらず危険）：`rm -rf /`（ルート/`/*`）・`mkfs`・`dd of=/dev/…`・`DROP DATABASE`
- **warning-grade**（文脈依存・要レビュー）：絶対パス/変数展開/`~` への `rm -rf`・`git clean -f…`・`git reset --hard`・`--force-with-lease` なしの `git push --force`・`DROP TABLE`/`TRUNCATE`・`chmod -R 777`・base 比 20 ファイル以上の削除

相対パスの `rm -rf build/` は**意図的に検出しない**（Makefile の clean target 等で日常的に正当。このセンサーが守りたいのは絶対パスと空変数展開の事故）。

1. `workbench.py gate` は評価のたびにこの scanner を task diff に自動適用し、fail-grade 検出で `no_destructive_operation` を **failed** に、warning のみなら **warning** にする。
2. 人がレビューして問題なしと確認しても、`gate <task_id> --set no_destructive_operation=passed` は拒否される（exit 2）。diff から該当行を消して `gate` を評価し直すか、そのまま進めるなら `accept --force`（`.rig/audit.jsonl` と provenance に残る）。必ずユーザーに findings を見せてから提案する。
3. **スコープの正直な明示**：これは**差分に書き込まれた**破壊的コマンド（スクリプト・CI設定・マイグレーション）の検出であり、エージェントが実行時に打つコマンドの傍受ではない（それはホストのパーミッション機構の責務）。rig が完全に管理できる成果物＝diff の中の時限爆弾を人に見せるのがこのセンサーの仕事。

## `/rig scan-anchors [paths…] [--diff <task_id>]`

```
python3 scripts/workbench.py scan-anchors [paths…]
python3 scripts/workbench.py scan-anchors --diff <task_id>
```

決定論の証拠アンカー検査（**opt-in** gate 基準 `evidence_anchors_resolve` の機械センサーと同一実装）。reviewer 本文中の `path/to/file.ext:42`（`:10-18` の範囲も可）が**実在する行を指すか**だけを見る。paths 指定で本文ファイル／その `*.md` を含むディレクトリを走査（アンカーは repo root 基準で解決・base commit なし）、`--diff <task_id>` は `review --body` が記録した `.rig/runs/<task_id>/reviews/*.md` を、その worktree→base commit の順で解決する＝gate センサーが見るものと同一。検出ありは exit 1。

1. 解決は **worktree が先・base commit が後**。diff が削除／改名したファイルへの引用を fail にしないための必須の2段目であり、抜けると正当な引用が偽陽性になる。
2. 判定は3値で、**SKIPPED を黙って合格にしない**（バイナリ・生成物・symlink・読めないファイルは理由つきで別枠に出す）。grade は2段階——参照先を特定できたのにアンカーが誤り（行数超過・行 0・範囲逆転・ディレクトリ指定）は **fail-grade**、ファイル自体を特定できなかった（`streaming.py:67` のような裸の basename 等）は **warning-grade**。
3. gate 側は **既定では走らない**。`evidence_anchors_resolve` はどのプリセットにも入っておらず、プロジェクトが `.rig/gates.json` の `extra_criteria` で追加したときだけ有効になる（未導入のうちは no-op）。有効時は fail-grade 検出で **failed**、warning のみなら **warning**。`--set evidence_anchors_resolve=passed` は測定と食い違えば拒否される（exit 2）。アンカーを直して評価し直すのが筋で、そのまま進めるなら `accept --force`（記録に残る）。必ずユーザーに findings を見せてから提案する。
4. **どこに入れるか**：アンカーは **task の worktree を基準に解決する**ので、worktree を持つ task 種別のプリセットに入れる。既定は `standard`（`bugfix`/`feature`/`refactor`/`test`/`performance`/`documentation`/`design`/`investigation`/`release_support` が合成する土台）＝

   ```json
   {"extra_criteria": {"standard": ["evidence_anchors_resolve"]}}
   ```

   逆に **`review`／`security` プリセットに入れても永久に発火しない**。`review`/`security_review` の task は route が worktree を作らないためで（`rig_workbench/workbench/capabilities.py`）、名前が対になっているぶん間違えやすい。センサーはこの状況で黙らず「worktree が無いので評価していない」と明示する。
5. **このセンサーが見るのは「実装 task に対して記録された review 本文」**。`/rig:go` の review fan-out は実装 task の worktree に対して走り、その verdict と本文を `review <task_id> --body` で同じ task に記録する——そこがこのセンサーの対象。単体の `review` task（worktree 無し）ではない。

## `/rig digest [--period week|month] [--out PATH]`

```
python3 scripts/workbench.py digest [--period week|month] [--out <path>]
```

`.rig/` に蓄積されたテレメトリのローリング集計ダイジェスト（`week`=直近7日・既定／`month`=直近30日）を Markdown で出力する：orchestrate run 件数（final 別）・workbench task 状態・gate 合否率と落ちやすい基準・ゴム印疑い reviewer・force-accept（`accept --force`）件数・drill 検出率（記録がある場合のみ）。`--out <path>` で stdout の代わりにファイルへ書く。

- **読み取り専用**（集計のみ・状態を変更しない）。出力 Markdown はそのままユーザーに提示してよい（整形の追加は不要）。
- 集計は `stats` と同じ helper を再利用しており数字が食い違わない。個別の深掘り（`--recipe`/`--verifier` 絞り込み）は `/rig stats`、期間の定点観測は `digest` と使い分ける。`stats` 同様、ゴム印警告が出た場合は必ずそのまま伝える。

## `/rig context [--since-days N]`

```
python3 scripts/workbench.py context [--since-days N]
```

`context-minimal` の実測。rig が親セッションへ印字した stdout は tool result としてそのまま親 context に戻るので、**rig の stdout こそが rig の context 消費**——そこだけを invocation 単位で `.rig/context.jsonl`（gitignore 済み・`runs.jsonl` と同格）に記録し、コマンド別に集計して出す。既定は全期間、`--since-days N` で期間を絞る。`RIG_NO_CONTEXT_METER=1` で記録自体を止められる。

- **読み取り専用**（集計のみ）。出力はそのまま提示してよい。
- **計測していないものを計測したことにしない**：セッション全体の context・会話・親が自分で読んだファイル・「親が本当に subagent に dispatch したか」は rig からは見えない。レポート自身がその旨を明記するので、その断り書きを削って「あなたの context 使用量」として提示しない。
- 使いどころは「出力を増やす変更（step バナー・flow map 等）の予算を決めるとき」。`digest` が実行の質を、`context` が実行の重さを見る。

## `/rig wakeups --transcripts PATH… [--since-days N] [--json] [--ratchet FILE [--init|--tighten]]`

```
python3 scripts/workbench.py wakeups --transcripts PATH… [--since-days N] [--json] [--ratchet FILE [--init|--tighten]]
```

情報のない起床（stale wake-up）の実測。Claude Code のセッション transcript（`*.jsonl`）を読む。ディレクトリは直下だけを見て、`subagents/` は含めない。各 `<task-notification>` は status から先に、次のように分類する。

- `failed`（status failed）と `killed`（killed/stopped）：**決して stale にしない**。
- `event`：`Monitor` のイベント通知と、task-id や status の無い通知。分母から外して別に数える。
- `handback-dup`：status completed の通知のうち、`<result>` の全体がハーネス自身の一文「報告はメッセージとして届け済みで、ここでは繰り返さない」であるものだけ。その文中の id は通知の `<task-id>` と一致していなければならない。この文を引用しただけの報告は含めない。
- `fresh`：残りすべて。知らない status も含む。
- stale = handback-dup のみ。`stale_bp` は整数の basis point。通知が0件なら `unmeasured` であって 0 ではない。
- `<result>` の範囲：最初の `<result>` から、`</task-notification>` より前の最後の `</result>` までとする。task-id・tool-use-id・出力ファイル・status・`<event>` の各タグは、その外だけを読む。結果が別 task のタグや `</result>` を引用しても、通知の分類も、通知と polls の帰属も変わらない。
- 入力の重複は数えない。パスは解決してから集めるので、`../` や symlink 経由の同一ファイルは1回だけ読む。resume したセッションは前の行を同じ uuid で繰り返すため、行は `uuid` で全ファイル横断に重複除去する。除いた行数は `duplicate_rows_skipped`。同じ uuid で `type`・`origin`・`message` が違う行は重複ではなく矛盾として `uuid_conflicts` に数え、判定しない。uuid の無い通知行は読めない行として数える。
- `polls` は stale の判定に使わない。起動から通知までに、その task-id か出力ファイルを名指しした tool_use の数で、`patterns/monitor` が禁じる振る舞いを数える。起動した tool_use と `SendMessage` は除く。glob・`ls -t`・変数・ディレクトリ経由の読みは見えない。ratchet の対象にしない。
- `--since-days N` は**ファイルの mtime** で絞る（記録の時刻ではない）。
- `--ratchet FILE`（`rig.wakeups-ceiling/v1`。推奨の置き場所は `.rig/wakeups-ceiling.json`）：`stale_bp_max` を超えたら exit 1。次のときは**判定しない**（exit 3、何も書かない）：通知0件、読めない行、uuid の矛盾、`min_notifications` 未満の通知数。当てはまる理由はすべて表示する。未計測を成功扱いしない。ファイルが無い・壊れている・値が非負整数でない・`stale_bp_max` が 10000 超・キーの重複、のときは exit 2。
- `--init`：ファイルが無いときだけ、判定できる標本の実測値で作る。既存ファイルは上書きしない。`--tighten`：既存の天井を実測値まで**下げる**だけで、上げない・作らない。
- 天井はローカルファイルにすぎない。消して `--init` し直せば高い値で作り直せるので、改ざん防止ではなく「気づかない悪化」を止める仕組みとして扱う。
- 見えるのは渡した transcript に記録された通知だけ。レポート自身がそう明記するので、その断り書きを削らない。

## `/rig flow (--repo OWNER/NAME | --from FILE) [--json]`

```
python3 scripts/workbench.py flow --repo <owner/name> [--since-days N] [--tags-from <clone>] [--dump <file>] [--json]
python3 scripts/workbench.py flow --from <file> [--json]
```

マージ済みの PR から、リードタイムの内訳と人の介入を数える。区間は着手待ち・実装・レビュー・
マージ待ち・リリース待ちの 5 つ。どの実行環境が作った PR でも同じ物差しで測る。

- `--repo` は `gh api` で読む（通信あり）。`--from` は `--dump` で保存した `rig.flow-input/v1` を読み、通信しない。
- リリース待ちは `--tags-from` に手元のクローンを渡したときだけ測る。渡さなければ未計測と表示する。
- 「署名のないコミット」は人のコミットの上限であり、人のコミット数として言い換えない。
- 表示の末尾の「not measured yet」を削らない。未計測を 0 として伝えない。

## `/rig tune (--repo OWNER/NAME | --from FILE) [--json]`

```
python3 scripts/workbench.py tune --repo <owner/name> [--since-days N] [--min-prs N] [--depth N] [--dump <file>] [--json]
python3 scripts/workbench.py tune --from <file> [--json]
```

`wb flow` と同じ介入（エージェントの PR 上の署名のないコミット、変更要求のレビュー）を、変更したパスでモジュールに振り分け、
`--min-prs`（既定 2）件以上の PR で繰り返したモジュールを挙げる。原則 10 の「同じことを防ぐにはどうするか」の手がかりである。

- 振り分けは、署名のないコミットはそのコミットが変えたパス、変更要求はインラインコメントのパスで行う。どちらも無いときは PR 全体のパスに振り、`attribution: pull_request` と表示する。
- モジュールは `features/`・`packages/`・`apps/`・`modules/`・`services/` の直下のディレクトリ、無ければ先頭から `--depth` 階層。
- 直す場所の候補は、署名のないコミットなら test と steering、変更要求なら gate と steering。人がテストだけを直していたときは test を出さない。
- CLI・MCP・権限の候補は PR から導けないので `not_derived` に出す。省かない。
- rig は場所と候補を出すだけで、直す作業はしない。対策を作るのは人である（`decides`）。
- `--repo` は `gh api` で PR ごとに変更パス、署名のないコミットごとにそのパス、変更要求がある PR だけインラインコメントを読む。`--dump` で保存した記録は `--from` で通信せずに読み直せる。

## `/rig issue-candidates [--tune FILE] [--repo OWNER/NAME] [--json]`

```
python3 scripts/workbench.py issue-candidates [--tune <wb tune --json の出力>] [--repo <owner/name>] [--path <dir>] [--min-markers N] [--no-markers] [--no-incidents] [--json]
```

`issue-supply` recipe の collect step が使う。Issue の下書きの材料を決定的に集める。

- 材料は 3 つ。`--tune` の候補（介入が繰り返すモジュール）、`record-outcome` で incident と記録され修正が結び付いていない task、Issue 番号を含まない TODO/FIXME/HACK/XXX（モジュールごとに `--min-markers` 件以上）。
- `--repo` を付けたときだけ、開いている Issue を `gh api` で読む。本文に `rig-issue-candidate: <key>` があれば `duplicate`、3 階層以上の場所か task id がパスとして出てくれば `related`（同じ場所の Issue。重複とは限らない）。広い場所はキーだけで照合し、`compared_by` に示す。付けなければすべて `unchecked` と表示し、新規とは言わない。
- lint・既定ブランチの CI・依存の脆弱性情報は集めない（`not_collected`）。
- Issue は作らない。起票は人が決める。

## `/rig precheck [--base REF] [--json]`

```
python3 scripts/workbench.py precheck [--base <ref>] [--path <dir>] [--json]
```

作業中の変更に、受け入れゲートと同じ決定的なセンサーを掛ける。対象は、今の作業ツリーで
base との merge-base 以降に加わった行と、未追跡のファイル。rig の task は要らない。

- 秘密情報はすべて fail。破壊的なコマンドと注入の印は、紛れのないものが fail、文脈しだいのものが warn。
- fail が 1 つでもあれば exit 1。warn だけなら exit 0 で、一覧は表示する。
- 通っても受け入れではない。レビュアー・recipe の検査・受け入れ基準はゲートが見て、判定は `contract` が出す。
- 何も書かない。`.rig/` が無いリポジトリや worktree でも動く。

## `/rig operation [kind] [--no-record] [--json]`

```
python3 scripts/workbench.py operation [<kind>] [--no-record] [--json]
```

操作が元に戻せるかを 3 段で判定する。既定は rig が持ち、govern のポリシーの `operations` で段を上げられる。下げることはできない。

- reversible（作業ブランチへの push など）、hard-to-reverse（既定ブランチへのマージなど）、irreversible（本番デプロイなど）。
- 分類されていない操作は irreversible として扱う。
- 操作名を渡すと、判定を `.rig/audit.jsonl` に記録する。`--no-record` なら記録しない。操作名を省くと、知っている操作を段ごとに一覧する。
- `would_require` は、その段で将来求めるもの。今の段階では何も止めない（`enforced: false`）。

## `/rig decision <raise|list|answer|ack|withdraw> [ids…] [--json]`

```
python3 scripts/workbench.py decision raise --question "..." --option A=... --option B=... \
    --recommend A --class <reversible|direction|irreversible|policy_reserved|unclassified> \
    [--evidence "..."] [--blocks-queue <queue id>] [--task <task_id>]
python3 scripts/workbench.py decision list [--all] [--json]
python3 scripts/workbench.py decision answer <id> --choose KEY
python3 scripts/workbench.py decision answer <id> [<id> ...] --recommended
python3 scripts/workbench.py decision ack <id> | withdraw <id>
```

判断の受け箱。並列で動く run が人の判断を要するときに、その問いを会話ではなく `.rig/decisions.jsonl` に残す。オーケストレーターは id だけを持てばよく、文脈の圧縮で問いを失わない。

- 依頼には選択肢を 2 つ以上と推奨を必ず付ける。白紙の問いは受け付けない。
- `reversible`（取り消せて方向を変えない）だけは、推奨で進んだと記録して受け箱に残す。人は後から確かめ（`ack`）、別の選択肢で上書きもできる。
- それ以外（`direction`・`irreversible`・`policy_reserved`・`unclassified`）は回答を待つ。分類できない判断は待つ側に倒す。
- 回答を待つ判断は、`--blocks-queue` で名指しした queue の項目だけを止める。関係の無い項目は並列のまま進む。
- `answer` と `withdraw` は、止めていた項目をすぐに再判定する。次の `queue go` で、その項目は回答を添えて再開する。
- 回答は早い者勝ち。後から来た回答は拒否し、上書きしない。回答・確認・取り下げは `.rig/audit.jsonl` にも残す。
- Mission Control（`rig-mission-control-live`）の「Decisions waiting on you」でも、同じ回答ができる。

queue の項目として動く run は、自分の queue 番号と依頼の出し方をプロンプトで受け取る。人に聞くべき判断に行き当たったら、会話で尋ねずに `decision raise` で記録し、その判断に依る作業を残して run を終える。

## `/rig summary [task_id] [--stage intro|mature] [--json]`

```
python3 scripts/workbench.py summary [<task_id>] [--stage intro|mature] [--json]
```

`contract` の結果に、人向けの要約を添えて表示する（`rig.human-summary/v1`）。

- 導入期（intro）は、差分の全文とレビュアーの指摘の全文を添える。
- 成熟期（mature）は、設計・上流と下流への影響・セキュリティ境界・元に戻しにくい操作の 4 つの論点だけを添える。各論点には rig が持つ根拠と `needs_judgement` を付ける。`needs_judgement: false` は「rig が指す根拠が無い」という意味で、人が見なくてよいという意味ではない。
- 段階は govern のポリシーの `summary_stage` で決まる。変更が触れるファイルのどれかが intro なら intro にする。`--stage` で上書きできる。
- `contract` と同じく、受領記録を書き直す。

## `/rig effectiveness --query <json> [--json]`

```
python3 scripts/workbench.py effectiveness --query <query.json> [--json]
```

`.rig/runs.jsonl` と `.rig/runs/*/{task,acceptance}.json` を読み、記録済みの repair
cycle、停止 step、task type 別 gate 状態、成功 gate までの時間、実測 token だけを集計する。
pattern は query が定義したものだけを数える。query は閉じた
`rig.workflow-effectiveness-query/v1` で、例は次の通り：

```json
{
  "schema": "rig.workflow-effectiveness-query/v1",
  "patterns": [
    {"kind": "late-stage-failure", "minimum_occurrences": 3,
     "late_steps": ["review", "acceptance"]},
    {"kind": "excessive-repair-loops", "minimum_occurrences": 2,
     "repair_cycles_above": 1},
    {"kind": "task-gate-failure", "minimum_occurrences": 2,
     "gate_statuses": ["failed"]}
  ]
}
```

- `minimum_occurrences` と各 kind の `late_steps`、`repair_cycles_above`、`gate_statuses` は必須。省略・空・型違い・
  未対応 kind は拒否し、コマンドが「後段」「反復」「過剰」の基準を発明しない。
- 空の `token_usage` は 0 token ではなく未計測。finding 件数/棄却、drill、cost、run
  runtime、production rework、risk class は現行の入力記録から答えられないため
  `unobservable` とする。読めない記録は件数から黙って落とさずパスを列挙する。
- 出力は記録の view であり、失敗原因の判定、改善候補の生成、replay/offline evaluation、
  policy 判定、promotion、rollback を行わない。pattern が出ても workflow を変更しない。

## `/rig instincts [--add TEXT --evidence E --confidence C] [--mute ID|--expire ID|--decay|--inject-preview]`

```
python3 scripts/workbench.py instincts
python3 scripts/workbench.py instincts --add "<短い独立した文>" --evidence "<根拠>" [--task-id <id>] [--confidence 0.0-1.0] [--supersedes <old-id>]
python3 scripts/workbench.py instincts --mute <id> | --expire <id> | --decay | --inject-preview [--json]
```

**セッション横断の継続的instinct学習層（#306）**。`facets/knowledge`（検証済み知識のwiki）とは完全に別枠——ここに書くのは「このプロジェクトではこう書く」「ここはこう探索すると早い」のような、confidence つきの**未検証パターン**であり、知識層と混同しない。

- **`--add`**：新しいinstinct候補を`.rig/instincts.jsonl`に記録する。secret・トークン・ローカル絶対パス（`/home/…`/`/Users/…`）・`ENV_VAR=value`風の代入・300字超のテキストは**却下**され、理由がそのまま表示される（黙って捨てない）。自動のStopリマインダーは廃止済み。ユーザーが明示的に記録を依頼した際に、今回のセッションで再利用価値のあるパターンかを確認して手動で記録する。`hooks/suggest-instincts.sh`は古い登録向けの無音互換shimで、終了をブロックしない。起動時の既存instinct注入は継続する。
- **`--supersedes <old-id>`**：2つのinstinctが矛盾するという判断自体は人/モデルの仕事——このコマンドは**明示された**supersede関係を機械的にmuteするだけで、意味的な矛盾を自動検知しない。既存instinctが古くなった/誤りだったと判断したら必ずこれを使う。
- **`--decay`**：`last_seen`が30日以上更新されていないactive instinctのconfidenceを0.1下げる。0.2を下回ればstatus=expired。暗黙知は放置すれば腐る、という前提を機械的に扱う——定期実行（例: digest やcron相当）が望ましいが必須ではない。
- **`--inject-preview [--json]`**：次回セッション開始時に実際に注入される内容をプレビューする。confidence>=0.7のactive instinctのみ、合計500字までに収まる分だけ選ばれる（context-minimal原則）。`--json`は`hooks/inject-instincts.sh`（SessionStart hook）が機械的に読む形式で、人向けには使わない。
- **既定（引数なし）**：全instinctを一覧表示する（status記号 ●active/○muted/×expired、confidence、hit_count、根拠）。

`--mute`/`--expire`はユーザーが明示的に「このinstinctはもう要らない」「間違っていた」と判断した場合の手動操作。

### チャット通知（`scripts/notify.py`・#287）

accept待ち・gate REJECT・エスカレーション等のイベントをSlack/Teamsに通知したい場合、opt-inで`scripts/notify.py`を使う：

```
python3 scripts/notify.py --webhook <incoming webhook URL> --format slack --message "task <id> がaccept待ちです"
python3 scripts/notify.py --format teams --title rig --message "gate REJECT: <詳細>" --dry-run   # 送信前にpayload確認
```

webhook URLは`RIG_NOTIFY_WEBHOOK`環境変数でも指定できる。専用SDKは使わずurllibのみで完結する。通知の要否・タイミングの判断はこのスクリプト自身は行わない——呼び出し側(instruction層)が「このイベントは通知に値するか」を判断してから呼ぶ。
