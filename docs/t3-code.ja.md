# T3 Code で rig を使う

T3 Code で Claude や Codex に実装を任せ、rig は検証と受け入れの判定を受け持つ。その組み方の手順を書く。
方針は [フロンティアエンジニアリングの 10 原則と rig](./frontier-engineering-principles.ja.md) と、
[設計ブリーフ](./frontier-engineering-design-brief.ja.md) の段 2 にある。

流れは次の 4 段である。

1. T3 Code のスレッドで、エージェントが作業ブランチに実装する。
2. エージェントは渡す前に `rig-wb wb precheck` を自分で回し、fail を直す。
3. PR が出たら、rig が `import` と `contract` で受け入れてよいかを判定する。
4. 人は判定と論点を見てマージする。マージを自動に移すのは、実績を見てからにする（ブリーフ §9 の 3）。

## 1. 用意するもの

- `rig-wb` と `rig-mcp`。MCP を使う場合は extra を付けて入れる。
  ```bash
  pipx install 'rig-workbench[mcp]'
  ```
- 対象のリポジトリに `.rig/` があること。`.rig/` は、rig が最初の task を記録したとき
  （たとえば最初の `rig-wb wb import`）に作られる。`rig-mcp` は `.rig/` が無いリポジトリでは起動しない。
- T3 Code から Claude と Codex を使えること。どちらも、各自の今のログインをそのまま使う。

## 2. 作業中に呼ぶ軽いゲート（`rig-wb wb precheck`）

作業ブランチの中で、エージェントが自分で呼ぶ。rig の task は要らず、何も書き換えない。

```bash
rig-wb wb precheck              # origin/HEAD などとの merge-base 以降の変更を検査する
rig-wb wb precheck --base main  # 比べる相手を明示する
rig-wb wb precheck --json       # rig.precheck/v1
```

- 検査するのは、受け入れゲートと同じ決定的なセンサー 3 つ（秘密情報・破壊的なコマンド・注入の印）と、
  本番の認証情報の参照と、契約テストを弱める差分である。後の 2 つは、`govern` のポリシーが
  `production_credentials` と `contract_tests` を宣言しているときだけ検査する。宣言が無ければ `skipped` と表示し、
  検査しなかったことを `not_checked` に書く。
- 対象は、merge-base 以降に加わった行（コミット済みと未コミットの両方）と、未追跡のファイルである。
- fail が 1 つでもあれば exit 1 になる。warn だけなら exit 0 で、一覧を表示する。
- 通っても受け入れではない。レビュアー・recipe の検査・受け入れ基準はゲートが見て、判定は `contract` が出す。

T3 Code が作る worktree でもそのまま動く。`rig-mcp` は起動時に 1 つのリポジトリへ固定されるので、
worktree の中の作業を検査するのは、MCP ではなくこの CLI の役目とする。

## 3. エージェントへの指示（ステアリング）

リポジトリの `CLAUDE.md`（Claude 用）と `AGENTS.md`（Codex 用）に、同じ文を入れる。
両方に同じ指示を置くと、どちらのエージェントでも振る舞いがそろう（原則 9）。

```markdown
## rig との約束

- 作業を渡す前（PR を作る前・完了を宣言する前）に `rig-wb wb precheck` を実行する。
  exit 1 なら、表示された fail を直してから渡す。warn は内容を確かめ、PR の本文に残す。
- コミットには、作業したエージェントの署名を付ける
  （`Co-Authored-By: Claude ...` か `Co-Authored-By: Codex ...`）。
  署名の無いコミットは、人が直したコミットとして数えられる。
- PR の本文には、対応する Issue を `Closes #<番号>` か `Refs #<番号>` で書く。
- 本番の認証情報、デプロイ、マージには触れない。
```

コミットの署名と Issue の書き方は、`rig-wb wb flow` がリードタイムと介入を正しく数えるために要る。

## 4. エージェントに rig の状態を見せる（`rig-mcp`）

`rig-mcp` を登録すると、エージェントが rig の task の状態・差分・recipe の計画を読めるようになる。
既定は読み取り専用で、書き込みの道具（`rig_run`・`rig_accept`・`rig_discard`）は出さない。
エージェントに受け入れをさせないため、`--allow-write` は付けない（原則 8）。

Claude（Claude Code）:

```bash
claude mcp add rig -- rig-mcp --repo /path/to/project --transport stdio
```

Codex（`~/.codex/config.toml`）:

```toml
[mcp_servers.rig]
command = "rig-mcp"
args = ["--repo", "/path/to/project", "--transport", "stdio"]
```

出す道具は `rig_status`・`rig_board`・`rig_diff`・`rig_plan` の 4 つである。詳しくは
[remote-mcp.md](./remote-mcp.md) を参照する。

## 5. PR を判定する（`import` と `contract`）

PR のブランチを rig の task として取り込み、受け入れてよいかを判定する。

```bash
rig-wb wb import --head <PR のブランチ> --base master --type feature \
  --producer t3code --producer-runtime claude --producer-url <PR の URL>
rig-wb wb contract <task-id> --json
```

`contract` の `status` が `acceptable` のときだけ、人はマージを検討する。
`not-acceptable` なら、理由をスレッドへ戻して直させる。読み方は [byo-orchestrator.md](./byo-orchestrator.md) にある。

### CI の必須チェックにする（`judge` アクション）

同じ判定を PR ごとに CI で回すには、`judge` アクションを使う。PR の head に対して
`precheck` を回し、head を task として取り込み、`contract` の答えを終了コードにする。何も push しない。

```yaml
name: rig judge
on: pull_request
jobs:
  judge:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: itoh-shun/rig/judge@v3
        with:
          type: feature
          # require_acceptable: 'true'  # pending も落とす。人がマージを決める間は既定の false のままにする
```

| 終了コード | 意味 |
|---|---|
| 0 | `precheck` が fail ではなく、`contract` が `acceptable`。`require_acceptable` が false なら `pending` も 0 |
| 1 | `precheck` が fail、`contract` が `not-acceptable`、または `require_acceptable` が true で `pending` |
| 2 | rig が答えられなかった（`execution-error`、または取り込みの拒否） |

このジョブを、リポジトリのブランチ保護で必須のステータスチェックにする。設定はリポジトリの管理者が行う。
導入時は `require_acceptable` を false にしておく。CI で取り込んだ task のゲートはまだ誰も判定していないので、
`contract` は `pending` を返す。この段階で止まるのは、決定的なセンサーの失敗と `not-acceptable` だけである。
マージを人が決める段階（ブリーフ §9 の 3）では、これで足りる。

### 人が読む要約（`rig-wb wb summary`）

`contract` の答えに添えて、人が読む要約を出す。

```bash
rig-wb wb summary <task-id>                 # ポリシーの summary_stage が決めた段階で出す
rig-wb wb summary <task-id> --stage mature  # 段階を上書きする
```

導入期（intro）は、差分の全文とレビュアーの指摘の全文を出す。成熟期（mature）は、設計・上流と下流への影響・
セキュリティ境界・元に戻しにくい操作の 4 つの論点だけを、根拠と一緒に出す。モジュールを成熟期へ移すのは人で、
判断の材料は `rig-wb wb flow` の介入の記録である。

```json
"summary_stage": {"default": "intro", "paths": {"docs/**": "mature"}}
```

### マージ後に観測したことを記録する

マージ後の CI・デプロイ後の検査・監視で分かったことを、元の変更の task に積む。
マージ後のジョブは task id を知らないので、コミットから引く。

```bash
rig-wb wb record-outcome --commit <sha> --status ok --source ci --url <CI の実行の URL>
rig-wb wb record-outcome --commit <sha> --status incident --source monitor --note "エラー率の上昇"
rig-wb wb record-outcome <task-id> --status incident --fixed-by <修正の task-id>
rig-wb wb trace-commit <sha>   # 観測の履歴と、修正の結び付きを表示する
```

リグレッションの修正も、ほかの変更と同じく `import` → `contract` を通す。自動の修正でもゲートは省かない。

### 本番の認証情報を宣言する

本番の認証情報の名前と、本番の設定を置くパスを、`govern` のポリシーに書く。

```json
"production_credentials": {
  "names": ["PROD_DATABASE_URL", "PAYMENTS_LIVE_KEY"],
  "paths": ["config/production/**", "*.prod.env"]
}
```

`names` は、加わった行の中で単語として一致するものを探す。`paths` は、変更したファイルのパスに glob で当てる。
上位の層が宣言した名前やパスを、下位の層は消せない。見つけたときに表示するのは名前とパスだけで、値は表示しない。

### 契約テストに印を付ける

書き直しても残すテスト（E2E・プロパティ・負荷など）のパスを、`govern` のポリシーに書く。

```json
"contract_tests": {"paths": ["tests/e2e/**", "tests/contract/**"]}
```

印の付いたファイルについて、次の差分を fail にする。エージェントはコードを作り直してよいが、
作り直しの正しさを測るテストは、人が変える。

- ファイルを消す
- テストの定義や assert の行を、足した数より多く消す
- skip や無効化の印を足す

## 6. 測る（`rig-wb wb flow`）

マージした PR から、リードタイムの内訳と人の介入を数える。

```bash
rig-wb wb flow --repo <owner/name> --since-days 14 --tags-from /path/to/project
```

着手待ち・実装・レビュー・マージ待ち・リリース待ちのどこで時間がかかっているかを見て、
次にどこを速くするかを決める（ブリーフ §12）。

## 測定の限界

- この手順は、rig の CLI と `rig-mcp` を、このリポジトリのテストで確かめた範囲で書いた。
  T3 Code の画面から実際にスレッドを走らせて、通しで確かめてはいない。
- Claude Code と Codex への MCP の登録方法は、それぞれが公開する設定方法に従った。
  書き方は版によって変わりうる。登録できないときは、各ツールの説明書を正とする。
- `precheck` は、受け入れゲートの決定的なセンサーだけを掛ける。レビュアーの指摘や受け入れ基準の判定は含まない。
