---
name: engine
description: Use when you need dev-flow orchestration in Codex or Claude Code — implementing a feature, clearing an issue, reviewing current changes, completing a PR, going design-to-implementation, TDD, quality-gated workbench runs, or composing a flow. 開発フローのオーケストレーション（Codex / Claude Code での実装着手 / Issue 対応 / 変更レビュー / PR 完了 / 設計→実装 / TDD / workbench / フロー組み立て）が要るとき、または `$rig` / `/rig:go` / `/rig:dev` が呼ばれたとき。
---

# rig

<NON-INTERACTIVE-STOP>
非対話の実行では、会話フロー `rig:talk` は適用されない。非対話の実行とは `codex exec` /
`claude -p` / CI ジョブ / `orchestrate.py` の provider 呼び出しを指す。stdout を読んで
答える人間が接続していないあらゆる起動も同じ。**実行前の確認を求めてはならない。** 答える相手がいないため、確認を求めた時点で
run は何も行わないまま終わる。与えられたタスクを、それが名指す範囲の中で実行し、変更した内容を
報告すること。Task/Agent で特定タスクのために起動されたサブエージェントも同じ。

`talk-loop` の確認ルールは、あなたを起動した**対話型オーケストレーターの層**を統べるもので、
その層で既に満たされている。実行層で繰り返すと run が停止する。これは権限の拡大ではない——
タスクが名指していない作業は、従来どおり実行せずに報告して止まること。

</NON-INTERACTIVE-STOP>

## 1. Overview

### 入口——まず、やりたいことを言う

rig の入口は1文である。**`/rig:go "<やりたいこと>"`**（Codex では `$rig "<やりたいこと>"`）。
会話からの起動が base であり、CLI はその下にある実行系であって入口ではない。

自然文を受け取ったら、まずこの経路に載せる。**`rig-wb` のインストールや `/rig:setup` を
先に要求してはならない**。CLI が要るのは Claude Code の外（CI・スクリプト・別アシスタント）から
同じ recipe とゲートに届く必要が出たときである。最初の1回ではない。manifest
（`.claude/rig.md`・`/rig:init`）と pack 信頼の承認も同じく後から足す opt-in である。

最初の1回に要るのは **git リポジトリであることと `python3` があること**の2つだけ。これは主張では
なく測定で、`tests/test_first_run_cost.py` が固定している。測るのは素の `git init` リポジトリ
（manifest なし・PATH に `rig-wb` なし・`RIG_ALLOW_*` なし・stdin は `/dev/null`）。そこで
`python3 scripts/workbench.py new "<task>" --type bugfix` が exit 0 を返し、人に何も聞かず、
run をディスクに残すこと。併せて、既定 `bugfix` ルートが同梱 `core` tier で
解決することも固定されている（承認すべき pack 信頼が無い）。`hostcheck` が助言的でゲートでは
ないこと・未承認 manifest が警告1行に縮退することも固定されている。**測っているのは run を作るコマンドであって、
後続の全 step ではない**——後段が別のものを要求することはあり得る。

### 仕組み

ブリック（facet / pattern / step / agent / recipe）を**起動時に組み合わせて**タスク専用のエージェント・ハーネスを engineering する。レゴ式ハーネス・コンポーザである。固定ワークフローではなく **PARSE → RESOLVE → COMPOSE → RUN** の4段で都度ハーネスを合成する。intake→design→implement→verify→review→pr→merge の「3-Stage フルフロー」は数ある recipe の1つにすぎない。

**determinism-by-gate**: 非決定的な agent 実行を決定的な受け入れゲート（`patterns/acceptance-gate`）で挟み、経路は変動しても**毎回同じ品質**へ収束させる。これが rig の品質保証の核。

### Codex 入口

Codex では `$rig` が Claude Code の `/rig:go` に相当する入口。slash command や `Agent` ツールが無い環境では、本文中の `/rig:*` は「この skill の該当 pack / instruction を使う」と読み替える。subagent dispatch は Codex の並列作業、`codex exec` provider、決定論 runner のいずれかで代替する。決定論 runner は `scripts/orchestrate.py` / `scripts/workbench.py`。

- 自然文タスク: `$rig "fix the login bug"` として扱い、§2 の workbench pack と `facets/instructions/workbench` を読む。
- 低レベル指定: `$rig --recipe review-only --only review` のように、§3 の flag / recipe 解決規則をそのまま使う。
- runner を使える場合: `python3 scripts/orchestrate.py ...` または `rig-wb ...` を優先する。Codex verifier は `codex exec --sandbox read-only` で読み取り専用にする。正本は `scripts/orchestrate.py build_argv`。
- Claude Code 固有の文言（`/rig:*`, `Agent`, `Task`, plugin command）は互換表現として扱う。Codex で同じ安全条件（隔離 worktree・acceptance-gate・明示 accept/discard）を満たす形に置き換える。

## 2. ブリック目録

**目録の正本は `BRICKS.md`。** engine / dev-core 在庫と pack 追加分のブリック名・1行要旨・
Extension Catalog はすべてそこにある。ブリックを引くとき・足すときに読む。

## 3. PARSE — 起動文字列の解釈

起動文字列（`$ARGUMENTS`）を **flag** と **自由記述**（レビュー対象・Issue 内容など）に分解する。

### flag 一覧

**フラグの正本は `FLAGS.md`。** 起動文字列に `--` で始まる語が 1 つでもあれば、解釈する前に読む。
自由文だけの起動では読まなくてよい。知らないフラグを推測で解釈しない。

- `--list` / `--validate` は表示・点検だけで**停止**する（解決も実行もしない）。
- `--plan` は合成ハーネスを提示して**停止**する（実行しない）。
- `--autonomous` が外すのは step ゲートだけ。acceptance-gate と capture の承認は外れない。

### `--compose` / 引数なし / 曖昧な場合 → 対話 composition

`--autonomous` でなければ `facets/instructions/compose` に従う。task_type 確定後、
`rig-wb wb compose-options --type <task_type> [--diff <n>] --json` を呼ぶ。返ってくる5軸の
候補・推薦・根拠を一度に提示して選ばせる。instruction facet は判定を再実装しない。合成結果は
`facets/instructions/plan` の `--plan` 正準形式で提示し、確認後 RUN する。

## 3.5. Recipe スキーマ（正規定義）

**スキーマの正本は `RECIPE-SCHEMA.md`。** recipe frontmatter のトップレベルキーと step
オブジェクトのキーの全量がそこにある。recipe を書く・読む・`extends` を辿るときに読む。

## 4. RESOLVE — 解決順（manifest＋recipe＋flag＋size-aware 既定）

最終ハーネスを **manifest → recipe → flag → size-aware 既定** の順で確定する。後の段が前の段を
override する。**各段の規定の正本は `RESOLVE.md`。** manifest ロード・recipe の tier 検索と
`extends` を持つ。flag override・size-aware 既定・autonomy も同じファイル。RESOLVE に入るときに読む。

### 上流モードの明示選択

ユーザーが「要件定義からwaterfallで」「機能単位のiterativeで」と明示した場合は、
通常recipeをそのまま実行せず `patterns/computational-orchestration` の「明示した上流モード」
と `docs/lifecycle-modes.md` に従う。`scripts/orchestrate.py lifecycle template` で案を作り、
`lifecycle init` で保存し、shared／requirements／designごとの内容・revision・digestを
提示する。提示済みの具体案へのユーザー判断だけを `lifecycle decide` に記録し、
AIの自己判断で承認しない。状態と不足理由は `lifecycle status --json`、実行は同じstateの
`resume --progress`、変更要求は `lifecycle revise` を使う。明示選択がない既存recipeは
従来動作を維持する。モード名を未対応のCLI flagへ変換しない。

## 5. COMPOSE — ハーネス合成

RESOLVE で確定した各 step を `step ＋ pattern ＋ facet ＋ native 委譲先` として subagent prompt に
組み上げる。**合成規則の正本は `COMPOSE.md`。** facet 配置順・知識層の注入・native 委譲を持つ。
persona facet の tier 解決・`default_personas` の自動投入・`--plan` の停止も同じファイル。
合成に入るときに読む。

## 6. RUN — 実行（context-minimal が絶対条件）

Claude Code primitive（`Agent` ツール＝subagent dispatch、`Task`、skill 呼び出し）でハーネスを実行する。

### 実行バックエンド

RUN フェーズは2つのバックエンドを持つ。**既定は manual**。

| バックエンド | 起動条件 | 実行手段 | 使いどき |
|---|---|---|---|
| **manual**（既定・軽量） | 常に（`--workflow` なし） | 親が `Agent` ツールで subagent を手 dispatch | S / M サイズ変更・通常の fan-out |
| **workflow**（opt-in） | `--workflow` フラグ**または** ultracode on | ultracode Workflow ツール（CC ネイティブ） | 重い多段 fan-out / 網羅レビュー / 大規模 migration |

**size-aware との関係**：S / M サイズでは `--workflow` を指定しても重い処理は不要。バックエンド選択と無関係に軽量ハーネスを組む。workflow バックエンドが本領を発揮するのは変更規模 L 以上かつ多段並列が必要な場合のみ。

> `patterns/workflow-backend` — ブリック→Workflow 構文の対応表を参照。ガード（opt-in 必須 / 重厚なワークフローエンジン化の回避 / 既定 manual の維持）も参照。

### context-minimal（ハードルール）

- **実作業（実装・レビュー・調査・デバッグ・検証）は必ず subagent に dispatch する。** 親（オーケストレーター）は **dispatch ＋ structured-report の集約 ＋ ゲート判断**だけを行う。
- 親コンテキストに**長い tool 出力やコード本文を引き込まない**。subagent には `output-contracts/review-verdict` 等の機械抽出可能な structured-report を返させ、親は判定行だけ読む。
- 並列可能な独立観点は `patterns/parallel-fanout` で**1メッセージ多 dispatch**。集約は `patterns/review-gate`。

**計測（`workbench.py context`）** — この規律はこれまで**一度も計測されていなかった**。`harness-taxonomy` が名指しする穴のうち2つ（散文で止まる強制・計測なしで出荷された規則）を同時に踏んでいる状態であり、誰も数えない規律は誰にも気づかれずに劣化する。rig が印字した1バイトは tool result として親コンテキストに戻る。だから**rig の stdout こそが rig の親コンテキスト消費そのもの**である。これは rig が責任を負い、かつ観測できる唯一の部分である。そこだけを invocation 単位で `.rig/context.jsonl` に記録する（`RIG_NO_CONTEXT_METER=1` で無効化）。

計測**しない**もの——セッション全体の context、会話、親が自分で読んだファイル、そして「親が本当に subagent に dispatch したか」——はレポート自身に明記される。rig は subprocess であり、それらは見えない。「あなたの context 使用量」を名乗る数字は捏造になるが、「rig があなたに向けて印字した量」は検証可能で、しかも rig が動かせるレバーそのものである。出力を増やす変更（step バナー・flow map）は、この数字が動くことを前提に予算を決める。

### run-continuity（可視マーカー＋再アンカー）— 中断後も駆動を切らさない

RUN 規律は SKILL.md 指示の recency に依存する。**途中で質疑・脱線が挟まると親が静かに red flag（直接実装・ゲート省略）へ逸れる**。しかもそれが画面に出ず user が「rig が駆動中か」を見分けられない。これを常時 ON の規律で防ぐ。**opt-in ではない。** 出力増は1行ヘッダ＋ step 境界に限定し、軽さ既定・context-minimal を壊さない。

**① run-status ヘッダ** — RUN がアクティブな**各ターンの冒頭**に現在のハーネス状態を1行で再掲する。

```
▸ rig | recipe: <name[tier]|ad-hoc> | step: <id> (<n>/<N>) | gate: <none|pending [(try N/K)]|passed|REJECT> [| stuck: N/2] | backend: <manual|workflow> [| orch: <on|auto>] | mode: <gated|autonomous> [| iter: X/N]
```

- `recipe`：`--recipe`/manifest 由来名。対話合成なら `ad-hoc`。**tier 表示ルールは `--plan`（#25）と統一する（#125）**。`project`/`user` tier の recipe は `recipe: <name> [project]` / `recipe: <name> [user]` と明示。`shipped` のみは省略可（`recipe: <name>` のまま——新規ユーザーへの静かな既定）。対話合成は tier なし（`recipe: ad-hoc`）。これにより `--plan`（事前）→ run-status（実行中）の全フェーズで tier 情報が追跡可能になる。`step`：現 step の id と位置（`--only`/`--from` スライス時はスライス後の N）。`gate`：現 step のゲート状態。
- **`gate: pending` の acceptance-gate 試行位置（#32）**。`gate: acceptance-gate` の step が収束ループ中（基準未達で retry に入った）は `pending (try N/K)` と試行回数を付す。`K` は当該 step の `max_retries`・RESOLVE 確定値である。`--plan` の `（max_retries: N）` と同じ出所。`step: (n/N)` が「全フロー中の位置」を示すのと対称に、`(try N/K)` は「この step 内の収束ループの位置」を示す。**初回実行（まだ retry に入っていない 0 回目）は `(try …)` を付けない**（素の `pending`。retry 1 回目から `(try 1/K)`）。`K 超`で `## rig acceptance-gate: K 超エスカレーション`（§6）へ。`gate: none|passed|REJECT` は確定状態のため `(try …)` を付けない（既存表記を維持）。
- **`orch:` フィールド（計算的オーケストレーション）**：この RUN が orchestrate を通るときだけ `backend:` の直後に付す。**明示時 `orch: on` / 自動有効化時 `orch: auto`**。自動有効化の条件は §4.3 の recipe の `checks:`/`needs:` か manifest `default_orchestrate`。オフ（従来の散文エンジン）なら**省略**（ヘッダ長を増やさない）。これで「今このフローは舵をコードが握っているか」が毎ターン一目で分かる。
- **自動有効化の一言通知**：orchestrate が**自動で**ON になった最初のターンに、run-status の直後へ1行で理由と戻し方を示す。文面は次のとおり。

  ```
  🧭 計算的オーケストレーションで回します（理由: <recipe に needs 宣言 | recipe に checks 宣言 | manifest default_orchestrate>）。対話的な散文エンジンに戻すには --no-orchestrate。
  ```

  明示 `--orchestrate` 時は既に意図的なので通知しない。
- **`stuck: N/2` フィールド（#117）**：stuck-guard カウンタが **1 以上**になったとき、`mode:` フィールドの直前に `| stuck: N/2` を追加する。カウンタは §6「step ゲートと詰まりガード」が定める。`2` は stuck-guard の固定上限。カウンタ = 0 のとき（通常時）は**省略する**（ヘッダ長を増やさない）。カウンタが #36 規則でリセットされたら `stuck:` フィールドも消える。`acceptance-gate` の `(try N/K)` が「収束ループの深さ」を示すのと対称に、`stuck: N/2` は「同一エラー反復の深さ」を示す（2つの独立カウンタが両方可視化される）。例：`gate: pending (try 1/2) | stuck: 1/2` は「acceptance-gate も stuck-guard も次でエスカレーション直前」を一目で示す。
- **`iter:` フィールド（`loop` レシピ専用・#176）**：`loop` レシピの RUN 中のみ `mode:` フィールドの後に付す。`loop` レシピは `facets/instructions/loop-driver` 経由。他のレシピでは**省略**する。各 tick 開始時に更新する。フォーマットはループ設定によって変わる：`--times N` 指定時は `iter: X/N`（X = 現在の実行回数。例: `iter: 3/5`）、`--until <condition>` 単独時（回数上限なし）は `iter: X`（分母なし。例: `iter: 3`）、`--times N` + `--until` 併用時は `iter: X/N (監視中)`（例: `iter: 3/5 (監視中)`）。`--plan` の `### Loop Config:` ブロック（§5）が「予定」を示すのと対称に、`iter:` は「実行中の現在 tick」を示す。コンテキスト圧縮後の再開時（② 再アンカー）も `iter:` フィールドを含めて run-status ヘッダを再掲する。`loop-driver.md` ④「次 tick 予約の正準状態に経過 tick を含める」と対応し、圧縮をまたいでも tick 数が失われない。
- これにより「**rig が今ここを駆動中**」と「次でエスカレーションが来るか」が常に可視化される。
- **情報のない起床は例外（ヘッダもナレーションも出さない）**：対象は、ターンの入力が `<task-notification>` だけのターンに限る。その `<status>` が `completed` で、`<result>` の中身が「報告はメッセージとして届け済みで、ここでは繰り返さない」というハーネスの一文だけのときに限り、例外になる。このときは run-status ヘッダを出さず、「先ほど伝えたとおり」の類の説明もしない。保留中の作業があれば黙って続け、なければ何も出さずにターンを終える。この一文を引用しただけの `<result>` や、`failed`・`killed`・`stopped` の通知は例外にしない。failed 系の通知は、途中で出力を読んでいた場合も含め、ヘッダを出して結果を報告する。
- **handback 済みの subagent を追加質問のために再開（`SendMessage`）しない**。再開すると完了通知がもう一度届くようになり、また情報のない起床を生む。問いは新しい subagent に dispatch するか、次の step に畳み込む。

**② 再アンカー規則** — 質疑・脱線で**1ターン抜けた直後の作業ターン**は、作業に入る前に必ず3つを行う。(1) ① のヘッダを再掲する。(2) アクティブなハーネス状態を1行で再宣言する（どの recipe のどの step を、どの委譲先で再開するか）。(3) **現 step から再開**する。**素の直接作業・ゲート省略へ静かに切り替えない**（下記 red flag に明示適用）。

**③ step 境界バナー** — step の開始/委譲/ゲート/完了で印を1行出し、subagent dispatch とゲートが実際に起きていることを可視化する。

```
── step <id> ▸ dispatch → <agent|subagent>
── step <id> ▸ gate: <acceptance-gate|review-gate> [<pending→passed|REJECT>]
── step <id> ▸ done
```

**acceptance-gate criterion 単位の合否表示（#159）**。`gate: acceptance-gate` を持つ step で基準が未達（`pending`）のとき、step 境界バナーの直下に追記する。追記するのは各 criterion の合否（`✓`/`✗`）と未達の簡潔な根拠。根拠は1行以内で、サブエージェントの structured-report から抽出したサマリ。合格（`passed`）時は1行バナーのみ維持する（全件 ✓ のため列挙を省略し冗長を避ける）。`acceptance[]` が空配列の step では `（基準未設定 — WARN: ゲートが常時通過）` のみ表示する（`--validate ③` WARN と同義）。`--autonomous` 時も同様に表示する（オーケストレーターが状態を把握できるように）。

```
── step verify ▸ gate: acceptance-gate pending (try 1/2)
   ✓ build が成功
   ✗ lint 0 件 （3 errors found）
   ✓ 全テストが green
   → lint エラーを修正して再試行
── step verify ▸ done
```

> **会話モード（talk）の例外**：talk 自身の地の会話ターンにはヘッダを出さない（短い話し言葉を保つ）。talk が委譲した先のフローが RUN に入ったら、その RUN に①〜③が適用される。

**④ 圧縮境界（compaction）— 最大の中断を生き延びる** — コンテキスト自動圧縮（ハーネスの `autoCompactEnabled`、既定 ON）は **rig 規律にとって最強の中断**。圧縮そのものはハーネス制御で rig は置換しないが、圧縮を**跨いで状態を失わない**ために二重で備える。

- **保存（プラグイン同梱フック）**：rig は `PreCompact` フック（`hooks/hooks.json` → `hooks/preserve-rig-state.sh`）を同梱する。圧縮直前に発火し、stdout が**追加の圧縮指示**として効く。run-status（recipe/現 step/gate/mode）・受け入れ契約・残 step・主要決定・context-minimal 規律を要約に残させる。`/rig:init` は同等の保全文を `CLAUDE.md` の "Compact Instructions" 節にも置ける（毎回自動適用される第2経路）。
- **復帰（再アンカーの適用）**：**圧縮直後の最初の作業ターンは ② 再アンカー規則を必ず適用**する。ヘッダ再掲＋ハーネス状態の再宣言→現 step に委譲で復帰する。`SessionStart(source=compact)` での自動再注入は既知の不具合があるため当てにせず、② の再アンカーで確実に戻す。

### **red flags（STOP→委譲）**

- 親が**直接コードを書き始める** / **再実装する**（**中断・質疑の直後に素の作業へ静かに戻る**場合を含む）。
- 親が長い diff・ログ・ファイル全文を**自分の context に読み込む**。
- 軽い変更を**過剰に重く**（不要な design/review/tdd を）回す。
- `--only` / `--from` を無視して**部分実行せず全部やる**。
- agent / subagent を使わず**親が全部書く**。
- 親が `--workflow` / ultracode なしに Workflow を**無断起動する**。
- 親が承認なしに memory / knowledge layer に**サイレント書き込みする**。
- 中断後に **run-status ヘッダの再掲・ハーネス状態の再宣言を省いて**作業を再開する（① の情報のない起床は例外）。

### step ゲートと詰まりガード

- `--autonomous` でない限り、各 step 後に結果を提示し**次へ進む確認**を取る（step ゲート）。
- **同じ所で2回詰まったら**（同じエラー・同じレビュー REJECT を2巡）勝手に試行を続けず、**正準フォーマットで user に判断を仰ぐ（#12）**：

```
## rig stuck-guard: エスカレーション

step: <id> (<n>/<total>) | gate: <none|acceptance-gate|review-gate> | 同一エラー繰り返し: 2回
エラー要約: <1行。テスト失敗なら「テスト N 件失敗」、REJECT なら「reviewer REJECT: <観点>」>

判断してください：
  a) 別のアプローチで再試行する（新しい指示を入力）
  b) この step をスキップして次の step へ進む
  c) このフローを終了する

入力: [a / b / c]
```

  - **エスカレーション後の stuck カウンタ規則（#36）**：user が a「別のアプローチで再試行」を選んだら stuck カウンタを **0 にリセット**する。新しい指示による再試行は実質的に新しい試みなので、再び同一エラーが**2 回**続いた時にのみ次のエスカレーションを発動する。「2 回」は a 選択をまたいで累算しない。何度でも a→retry を繰り返せるが、2 回同一失敗が無ければエスカレーションしない品質フィルタは維持される。b「スキップ」・c「終了」選択時は step／flow が終了するためカウンタは irrelevant（リセット規則は適用しない）。なお acceptance-gate K 超の d「max_retries を増やす」は acceptance-gate 側の K カウンタに作用する。この d は stuck カウンタと独立（本 §の「独立カウンタ」定義のとおり）。
  - **acceptance-gate の K 超エスカレーション**（独立カウンタ）は**別ヘッダの専用フォーマット**で出す（#28・どちらが発動したか一目で判別できるように）：

```
## rig acceptance-gate: K 超エスカレーション

step: <id> (<n>/<total>) | gate: acceptance-gate | 試行: <K>/<max_retries> 回超過
未達基準: <最後の試行で満たされなかった受け入れ基準>

判断してください：
  a) 別のアプローチで再試行する（新しい指示を入力）
  b) この step をスキップして次の step へ進む
  c) このフローを終了する
  d) max_retries を増やす / 受け入れ基準を見直す
```

   stuck-guard（同一エラー反復）と acceptance-gate K 超（毎回違う理由でも K 回未達）は**発動条件が違う独立カウンタ**。`同一エラー繰り返し:` フィールドは前者専用・後者では使わない（意味の誤用を避ける）。
  - **acceptance-gate K 超エスカレーション後も capture 提案（§7.1 `stuck-twice`）を自動提示する（#46）**。K 超は「受け入れ基準を K 回試みたが一度も満たせなかった」最も根の深い詰まりケース。stuck-guard と同様に `stuck-twice` capture を提案する。§7.3 の承認ゲートは維持される（`--capture` フラグで省略可）。
  - エスカレーション後は **capture 提案（§7.1 `stuck-twice`）を自動提示**する。詰まりの学びを次回 RUN に残す。a 選択後の再エスカレーションを含め、**エスカレーションが発生するたびに**提示する＝acceptance-gate K 超を含む。同じ根本原因が繰り返すほど学びの蓄積が重要。
- reviewer は agent 優先（subagent_type 名で起動）・persona facet フォールバック。`review-gate` で REJECT があれば停止して user へ。

### フロー完了レポートと実行テレメトリ

全 step が完了（または escalation/skip で終了）した後、フロー全体のサマリを正準フォーマットで出力する。**同じサマリを1行 JSON として `<cwd>/.rig/runs.jsonl` に追記**する。orchestrate バックエンドは `telemetry_append` が自動追記する。だから**manual / workflow バックエンドの RUN のみ**この規則で追記する。`autonomy: autonomous` では完了レポートが**必須**（step ゲートがなくフローが一気に走るため、事後確認できる唯一の集約情報）。`interactive` でも同じフォーマットで集約サマリを出す。

```
## rig フロー完了

recipe: <name[tier]> | autonomy: <interactive|autonomous> | backend: <manual|workflow>[| <モード修飾子…>]
[slice: <範囲>] [skip: <step-id(s)>]
steps: <N> 完了 / <M> スキップ / <K> エスカレーション

| step | outcome | gate |
```

**フィールド定義・モード修飾子の条件・スライス/`--skip` 時の変形の正本は `facets/instructions/run-report`**。テレメトリ JSON のスキーマ（`failure_mode` の型付けを含む）も同じ。RUN を締めるときは必ずこれを読んで従う。テレメトリは capture（§7）ではなく run-state.json と同格の実行ログ。だから**承認不要**（`--no-capture` の影響も受けない・`.rig/` は gitignore 済み）。集計は `orchestrate runs [--limit N] [--recipe R]`、検証者別の票と剪定ヒントは `runs --personas`。書き込めない環境ではサイレントにスキップし、レポート自体は通常どおり出す（best-effort）。

## 7. 知識層への蓄積（capture）— RUN 後の学習サイクル

RUN が完了したら、次回に効く学び（落とし穴・決定・規約・2回詰まりの原因・AI の失敗パターン）を
蒸留して**提案する**。**捕捉対象・書き込み先・提案と報告の書式の正本は `CAPTURE.md`。** 提案を
作る前に読む。

- **承認なしに memory store にも knowledge layer にも書かない。** `--autonomous` でも同じ。
- `--capture` が省くのは確認ダイアログだけ。書く前の提案表示と、書いた後の報告は省かない。
- `--no-capture`（recipe の `no_capture: true`）は提案ごと出さない。`--capture` より優先する。

## 8. Native-first 非対称ルール

- **instruction facet は薄く、既存の skill / command / agent に委譲する。** エンジンは **routing ＋ gating** であり、機能の**再実装ではない**。
- **起動時に利用可能な skill / agent / command を確認**し、該当するものがあればそれを使う。無い場合に限り手動ステップへフォールバックする。
- **ホスト組み込み（Claude Code built-in）の skill も在庫に含める**。セッションが `/code-review`・`/security-review`・`/verify` 等を公開していれば、rig の対応フローが**補助レーン**として使う。review 系は `parallel-review` ②のネイティブ・レーン、verify は ②-b。2つの規律を必ず守る——(1) **測定に服させる**。ネイティブ skill の票も persona 名（`native-code-review` 等）で記録し、stats/drill の計測対象にする（測れないレビュアーを使わない）。(2) **代替にしない**：セッションと同じモデルで走るため、独立検証（採点者≠生成者）の主クォーラムは persona/クロスプロバイダ側に残す。headless 実行には組み込み skill が無いので黙って省く（構造は不変）。
- **エージェント型も同様**：read-only のコードベース探索 dispatch は、ホストが **Explore エージェント型**を公開していればそれを使う。構造的に書き込み不能＝調査段階として安全で、汎用 subagent より速く安い（`intake` ①参照）。無ければ通常の subagent へフォールバック。
- この非対称（在庫があれば委譲、無ければ最小限の自前手順）が context とメンテコストを抑える。

## 9. アンチパターン

| アンチパターン | 正しい挙動 |
|---|---|
| 親が直接作業し context を浪費する | 実作業は subagent へ dispatch、親は集約のみ |
| 既存 skill/agent を再実装する | native を確認して委譲する（§8） |
| 軽い変更を過剰に重く回す | size-aware 既定（S/M は design/review/tdd OFF）に従う |
| `--only`/`--from` を無視して全部やる | 指定範囲だけ実行する |
| agent を使わず親が全部書く | parallel-fanout で subagent 群に dispatch |
| 同じ所で粘り続ける | 2回詰まったら user に判断を仰ぐ |
| 自由文で subagent に投げ集約困難にする | output-contract で structured-report を縛る |

いずれも **STOP して subagent 委譲（または該当ブリックの正規手順）へ**戻る。

## 9.1 rationalization 表（これを考えたら STOP）

プレッシャー下で rationalize（言い訳）しやすいパターンと現実を対比する。

| 言い訳 | 現実 | 正しい応答 |
|---|---|---|
| 「急いでるから review 飛ばしていい」 | pr-hygiene ルールは緊急を理由に解除されない。L超は分割必須、push 前レビューは常に必須。 | review を省かず、user に判断を委ねる |
| 「reviewer 立てると遅くなる」 | parallel-fanout で並列 dispatch すれば直列インラインより速い。親が直接やると context 汚染が残る。 | agent/subagent に dispatch、親は集約のみ |
| 「今回は小さいから自分でやる」 | サイズは context-minimal ルールの免除条件ではない。小さくても親が実装すると context は汚れる。 | 規模に関わらず implementer subagent に dispatch |
| 「ultracode 指定ないけど Workflow が便利」 | --workflow フラグまたは ultracode on が明示されない限り、Workflow バックエンドを起動してはならない。opt-in 必須。 | manual バックエンドで実行する |
| 「--autonomous だから capture も自動でいい」 | --autonomous は step ゲートを解除するだけ。capture ゲートは常に承認が必要（--capture フラグ明示の場合のみ確認ダイアログ省略）。 | capture 提案を表示し、承認を待つ |
| 「--autonomous だから acceptance-gate も飛ばせる」 | --autonomous は step ゲート（確認ダイアログ）を解除するだけ。acceptance-gate の品質収束ループと K 超エスカレーションは --autonomous でも動く（capture ゲートと同様）。 | acceptance-gate は外さず、K 回以内で受け入れ基準を満たすよう改善するか、エスカレーション後に user へ委ねる |
| 「1ファイルだけだから直接 review する方が早い」 | 親が直接 review しても結果は同じに見えるが、context を汚染し structured-report が欠けるため、gate 判断の一貫性が失われる。 | reviewer subagent に dispatch して structured-report を受け取る |
| 「さっき質問に答えたし、流れで自分で直していい」 | 質疑で recency が奪われた直後こそ red flag（直接実装・ゲート省略）へ逸れやすい。中断は規律解除の理由にならない。 | run-status ヘッダを再掲しハーネス状態を再宣言してから、現 step に委譲で戻る（§6 run-continuity） |

## 10. 参照表（どのブリックをいつ読むか）

| 局面 | 読むブリック |
|---|---|
| review step を合成する | `facets/instructions/parallel-review` |
| 並列 dispatch する | `patterns/parallel-fanout` |
| 並列結果を集約・着手判断 | `patterns/review-gate` |
| subagent 出力を縛る | `patterns/structured-report` ＋ `facets/output-contracts/review-verdict` |
| reviewer を起動する | agent: security-reviewer / design-reviewer / test-reviewer（無ければ facet: `facets/personas/{security,design,test}-reviewer` にフォールバック） |
| PR / push 時のガード | `facets/policies/pr-hygiene` |
| 判断に迷ったとき（推奨で進めるか、推奨案を添えて尋ねるか） | `facets/policies/proceed-on-recommendation` |
| review だけ固定で回す | `recipes/review-only` |
| 品質を毎回一定にする（非決定→決定品質） | `patterns/acceptance-gate` |
| AI の癖排除・可読性を厳しく見る（敵対レビュー） | `facets/instructions/adversarial-review` ＋ `recipes/adversarial-review` |
| 親の越権（直接実装・無断 Workflow・サイレント書込）を止める | §6 red flags ＋ §9 アンチパターン表／§9.1 rationalization 表 |
| 中断・質疑の後も rig 駆動を切らさない（可視化・再アンカー） | §6 run-continuity（run-status ヘッダ／再アンカー規則／step 境界バナー） |
| `--list` を実行する（badge・`steps:`・tier グルーピングの表示仕様） | `facets/instructions/list` |
| `--plan` を実行する（ヘッダ・step テーブル・Gate/Knowledge 等の表示仕様） | `facets/instructions/plan` |
| `--validate` を実行する（検査項目・severity・エラーフォーマット） | `facets/instructions/validate` |
| RESOLVE を自力で回す（manifest キー・tier 検索・extends・flag⇔キー等価・スライス・save-recipe） | `facets/instructions/resolve` |
| RUN を締める（フロー完了レポート・`.rig/runs.jsonl` テレメトリの出力仕様） | `facets/instructions/run-report` |
| ブリックを引く・足す（engine / dev-core 在庫と pack 追加分の全量） | `BRICKS.md` |
| recipe frontmatter のキーを確認する（トップレベル／step） | `RECIPE-SCHEMA.md` |
| 解決順の規定を確認する（manifest・tier 検索・flag override・size-aware） | `RESOLVE.md` |
| 合成規則を確認する（facet 配置順・知識層の注入・persona tier） | `COMPOSE.md` |
| フラグを解釈する・`--list` / `--validate` を実行する | `FLAGS.md` |
| RUN 後の学びを提案・記録する（capture） | `CAPTURE.md` |
| `/rig:go` のサブコマンドの引数と意味を確認する | `WORKBENCH-COMMANDS.md` |
| pack が何をするか調べる（追加ブリックの詳細説明） | `PACKS.md` |
| `/rig:go "<task>"` 統一入口を駆動する（分類・recipe 自動選択・隔離 worktree RUN・gate 判定） | `facets/instructions/workbench` ＋ `patterns/isolated-worktree` |
| `/rig:go status`\|`diff`\|`accept`\|`discard`\|`log`\|`board`\|`stats`\|`review`\|`gc`\|`audit`\|`scan-secrets`\|`scan-injection`\|`digest`\|`stream-checks`\|`stale-refs`\|`scan-destructive`\|`scan-anchors`\|`instincts` を実行する | `facets/instructions/workbench-ops` ＋ `scripts/workbench.py` |
| 複数タスクを並行で進める（ターミナルを増やさず一括把握） | `/rig:queue add`→`go --provider rig`（`patterns/isolated-worktree` で自動隔離）＋ `/rig:go board`（単一ダッシュボード） |
| 視覚検証（スクリーンショット等）の置き場・処分ルールを確認する | `patterns/visual-artifacts` ＋ `scripts/workbench.py gc` |
| `/rig:go gh issue`\|`pr review`\|`pr fix`\|`ci` を実行する | `facets/instructions/gh-flow` |
| acceptance-gate の基準 ID・プリセット定義の正本を確認する | `scripts/workbench.py gates`（`standard`/`implementation`/`review`/`security`。project 独自基準は `.rig/gates.json`＝加算のみ） |
