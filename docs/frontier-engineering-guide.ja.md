# フロンティアエンジニアリングの手引き

[フロンティアエンジニアリングの 10 原則と rig](./frontier-engineering-principles.ja.md) の原則を、
rig の道具で毎週の運用にする手順を書く。原則の説明はそちらに任せ、ここでは「いつ・何を打ち・人が何を決めるか」だけを書く。

運用は次の 6 段を 1 周とし、6 段目の結果を 1 段目へ戻す。

| 段 | やること | 道具 | 主な原則 |
|---|---|---|---|
| 1 | 着手できる Issue を補充する | `/rig:dev --recipe issue-supply`、`rig-wb wb issue-candidates` | 2・9 |
| 2 | 1 つのセッションから並列に実装させる | `rig-wb queue`、`rig-wb wb precheck` | 2・4・8 |
| 3 | 判断を受け箱で受ける | ルール 1（迷ったら推奨で進める）、`rig-wb wb decision`、`rig-mission-control-live` | 2・5・8 |
| 4 | 受け入れを判定する | `rig-wb wb import`、`contract` | 7・8 |
| 5 | 流れを測る | `rig-wb wb flow` | 10 |
| 6 | 環境を直す候補を出す | `rig-wb wb tune` | 10 |

以下の出力例は、練習用のリポジトリで実際に取ったものである。

## 0. 用意するもの

- `rig-wb` を入れる。手順は `/rig:setup` にある。
- 対象のリポジトリに `.rig/` があること。最初の `queue add` か `wb import` で作られる。
- 1 段目・5 段目・6 段目は GitHub から PR を読むため、`gh` が使えること。

## 1. 着手できる Issue を補充する（issue-supply）

**いつ使うか**: 毎日の開発では使わない。次のときに回す。

- 週に 1 回の棚卸し、リリースの直後、計画の前
- 「着手できる Issue」が数件まで減ったとき
- 6 段目の `wb tune` を回した直後（繰り返す介入を Issue にする）

材料を集めるのは決定的なコマンドで、下書きと確認はレシピが行う。

```bash
rig-wb wb issue-candidates --tune tune.json   # 6 段目の結果も材料にする
/rig:dev --recipe issue-supply                 # 集める → 下書く → 既存 Issue と突き合わせる
```

出力の例（抜粋）。

```text
unchecked 2

### Recurring unsigned commit in features/order (3 PRs)
- kind: recurring_intervention; key: tune:features/order:unsigned_commit
- PR #101
- PR #102
- PR #103

### 3 TODO/FIXME markers with no issue in features/order
- kind: untracked_marker; key: marker:features/order
- features/order/calc.py:1: x=1  # TODO: 端数処理

decides: a person — rig drafts nothing here and files nothing; ...
```

`--repo` を付けると、開いている Issue と照合する。

各候補は `new`（新規）・`related`（既存 Issue に近い）・`duplicate`（重複）・`unchecked`（未照合）に分かれる。
Issue の本文には `rig-issue-candidate: <key>` の行が入り、次回の照合に使う。

**人が決めること**: どの下書きを Issue にするか。rig は Issue を作らない。

## 2. 1 つのセッションから並列に実装させる（queue）

オーケストレーターのセッションは、自分では実装しない。タスクを積み、並列に流し、結果を集める。

```bash
rig-wb queue add "注文 API に配送日を足す"
rig-wb queue add "在庫画面の文言を直す"
rig-wb queue go --max-parallel 2
rig-wb queue list
```

```text
queued [local]: #1 注文 API に配送日を足す
queued [local]: #2 在庫画面の文言を直す
```

各タスクのエージェントは、渡す前に `rig-wb wb precheck` を自分で回し、fail を直す（原則 4）。
precheck は秘密情報・破壊的なコマンド・注入の印を差分から見る決定的な検査で、通っても受け入れではない。

**人が決めること**: 何を積むか、並列数。積んだ後は待たない。

## 3. 判断を受け箱で受ける（decision inbox）

並列で動かすと、各タスクから判断の問いが上がる。それをオーケストレーターの会話で受けると、
会話が流れて問いが埋もれる。問いは受け箱（`.rig/decisions.jsonl`）に置き、人は都合のよいときにまとめて答える。

### 3-1. 問いを分ける（ルール 1）

エージェントは、問いを上げる前に種類を決める。

- **reversible**（後から戻せる）: 推奨の選択肢で進め、受け箱には記録だけを残す。ルール 1「迷ったら推奨で進める」の対象である。
- **direction / irreversible / policy_reserved**（方向・戻せない・方針で人に留保）: 受け箱で人を待つ。
  そのタスクは止まり、他のタスクは進む。

```bash
rig-wb wb decision raise --question "配送日は既存の API に足すか、v2 を切るか" \
  --option v1=既存に足す --option v2=v2を切る --recommend v1 \
  --class direction --blocks-queue 1
```

```text
d-45f832f4: open — waits for a person; holds #1. Stop the work that depends on it and end this run; do not wait here.
```

reversible で上げた問いは、その場で推奨に進む。

```text
d-df358a06: reversible — proceed on the recommendation (a); it stays in the inbox for review
```

### 3-2. 待っているタスクは止まり、他は進む

```bash
rig-wb queue go --max-parallel 2
```

#2 は完了し、#1 は失敗ではなく待ちになる。

```text
waiting on decision d-45f832f4: … answer it with `rig-wb wb decision answer d-45f832f4 --choose KEY` or in Mission Control
```

### 3-3. まとめて答える

CLI でも Web でも答えられる。Web の Mission Control は、受け箱を「Decisions waiting on you」の欄に出す。

```bash
rig-mission-control-live          # localhost で開く。--port、--no-open、--repo がある
```

推奨の選択肢には ★ が付き、「Take all N recommendations」で推奨をまとめて採れる。
CLI では次のとおりである。

```bash
rig-wb wb decision list
rig-wb wb decision answer d-45f832f4 --choose v1 --note "互換を優先する"
rig-wb wb decision answer d-aaaa d-bbbb --recommended   # 推奨をまとめて採る
rig-wb wb decision ack d-df358a06                       # 推奨で進んだ分を確認済みにする
```

```text
d-45f832f4: answered → v1
released (queued for the next `queue go`): #1
```

答えると、止まっていたタスクは `queued` に戻る。次の `queue go` で、答えた内容を受け取って再開する。
Mission Control から答えた場合は、ワーカーが自動で再開する。

**人が決めること**: 受け箱の open な問いへの答えと、推奨で進んだ分を見て、戻すかどうか。

## 4. 受け入れを判定する（import / contract）

PR が出たら、rig が受け入れてよいかを判定する。手順の詳細は [T3 Code で rig を使う](./t3-code.ja.md) の 4〜6 にある。

```bash
rig-wb wb import --head <PR のブランチ> --base master --type feature
rig-wb wb contract <task-id> --json
```

**人が決めること**: 判定と論点を見てマージする。マージを自動に移すのは、実績を見てからにする（原則 7）。

## 5. 流れを測る（wb flow）

マージ済みの PR から、時間がどこで溜まっているかと、人の介入の回数を測る。

```bash
rig-wb wb flow --repo OWNER/NAME
```

```text
merged pull requests: 3 (agent 3, human 0)
lead time (first commit -> merged): median 6h, p90 6h
- review (PR opened -> first approval, else merge): 30h / 30h / 3  <- bottleneck
- overall: 1.0 per PR (changes_requested 0, unsigned_commit 3); 0/3 PRs had none
```

この例では、待ちの大半がレビューにあり、全 PR で人が手でコミットを直している。

## 6. 環境を直す候補を出す（wb tune）

5 段目で見えた介入を、場所ごとに束ね、環境を直す候補にする。原則 10「環境を調整し続ける」の道具である。

```bash
rig-wb wb tune --repo OWNER/NAME --since-days 28
rig-wb wb tune --from flow.json --json > tune.json   # 1 段目の材料にする
```

```text
### features/order — unsigned_commit on 3 PRs, 100% of the 3 PRs touching it
- evidence: #101, #102, #103 (charged by commit)
- candidate fix — test: pin the behaviour people keep correcting by hand in a test the agent runs, ... (principle 4)
- candidate fix — steering: write the correction down as a rule in the steering the agent reads (principle 3)

decides: a person — rig names where to look; it does not write the fix
```

候補は、テストを足す（原則 4）か、エージェントへの指示を足す（原則 3）かの形で出る。
CLI・MCP・権限の候補は差分からは導けないため、`not_derived` に回る。

**人が決めること**: どの候補を採るか。採ったものは `--tune tune.json` で 1 段目に戻し、Issue にする。

## 回す頻度の目安

- 2〜4 段: 毎日。オーケストレーターのセッション 1 つで回す。
- 受け箱: 1 日に数回まとめて見る。問いが来るたびに見ない。
- 5・6・1 段: 週に 1 回、またはリリースの直後。

## 測定の限界

- `wb flow` と `wb tune` が見るのは、PR とコミットに残った介入だけである。
  セッションの中で人がエージェントを待った時間は、まだ測っていない。
- 受け箱が測れるのは、エージェントが問いとして上げた判断だけである。上げずに決めた判断は残らない。
- reversible の分類はエージェントが行う。分類の誤りは、推奨で進んだ分を人が `ack` の前に見て拾う。
- `wb issue-candidates` の重複判定は、`rig-issue-candidate` の行と題名の近さによる。言い換えた重複は見逃しうる。
