# rig autopilot の設計

> **試験的な機能。** `claude` / `codex` コマンドを rig が自分で起動する経路は、まだ確かめていない（8 章）。
> 人が `autopilot init` で設定を書き、`autopilot run` で始めるまで何も動かず、既定のブランチへ入れるには
> 期限つきの許可（`autopilot grant`）が要る。コマンドと設定の形は、今後の版で変わることがある。

積んだ仕事から次を選び、並列に走らせ、検査を通ったものを 1 件ずつ取り込む。これを、止める理由が出るまで繰り返す。
この文書は `rig_workbench/autopilot/` の設計と、分かっている限界を書く。取り込む先は既定のブランチ（`main` など）とする
（2027-01-01 決定）。`rig/` で始まるブランチに集め、人がまとめて既定のブランチへ入れる形も選べる。

## 1. 何が足りなかったか

比べた相手は Noodle と TAKT。どちらも公式の文書を読んだだけで、動かしてはいない（2026-12-31 に確認）。

| 働き | Noodle | TAKT | rig（これまで） | autopilot |
|---|---|---|---|---|
| 次の仕事選び | 予定係のエージェントが状況のまとめを読み、orders を書く | `takt watch` が積まれた順に取る。`auto-improvement-loop` は issue と PR から選ぶ | 人が `queue go` を押す | 予定係。古い順か、モデルの並べ替え |
| 並列の実装 | worktree ごと。既定 4 | worktree ごと。既定 1、最大 10 | `queue go`。既定 3 | `queue go` をそのまま使う |
| 独立した検証 | 段（stage）として書けば走る | workflow の段として書く | 常に走る | 常に走る |
| 取り込み | 1 件ずつ。`auto` は待たない、`supervised` は人が承認 | `merge_pr`。CI のあと head の一致を確かめる | 人が `accept` し、commit する | 取り込みの列 |
| 依存する仕事 | 予定係が見る | workflow で書く | `accept` 待ち。1 回の GO の中では進まない | 取り込めたら、同じ走行の中で続きが始まる |
| 自律の度合い | `auto` / `supervised` / `manual`。既定は `supervised` | 使う workflow で決まる | なし | Noodle と同じ 3 つ。既定も同じ |
| 費用の上限 | 設定の文書に無い | `max_steps` | なし | 走らせる回数、時間、取り込み数 |

出典: Noodle の [Modes](https://poteto.github.io/noodle/concepts/modes)、[Scheduling](https://poteto.github.io/noodle/concepts/scheduling)、
[Configuration](https://poteto.github.io/noodle/reference/configuration.html)、[Events](https://poteto.github.io/noodle/concepts/events.html)。
TAKT の [Workflow Guide](https://github.com/nrslib/takt/blob/main/docs/workflows.md)、[Task Management](https://github.com/nrslib/takt/blob/main/docs/task-management.md)。

**作り直していないもの**: 実行と検証（`queue go`）、worktree の分離（`wb new`）、門と検査（`wb gate`）、
取り込みの判定（`wb accept`）、人への質問（`wb decision`）、よそで作られた変更の受け入れ（`wb import`）。

## 2. 役割

| 役 | 担い手 | すること | しないこと |
|---|---|---|---|
| 予定係 | コード。並べ替えだけモデルに任せられる | 走れる仕事から選ぶ | コードを書く、仕事を足す |
| 実装と検証 | `queue go` の 2 つの別プロセス | これまでどおり | 取り込む |
| 取り込み係 | コードだけ | 合流、測り直し、`accept`、commit | `--force` を使う |
| 人 | — | 仕事を積む、質問に答える、許可を出す | 1 件ごとの `accept`（`auto` のとき） |

poteto さんの組織図と対応させると、Engineering Manager が予定係と取り込み係、Executor が `queue go`、
Researcher と Formalizer が既存の `issue-supply` recipe にあたる。
予定係の答えは状況のまとめと突き合わせ、走れない番号が 1 つでも混じれば全部捨てて古い順に戻す。

## 3. 取り込みの列

1. 変更したファイルが、範囲に入っているかと、守るファイルに触れていないかを見る。
2. いまの先頭を仕事のブランチへ合流する。
3. 合流で変更の中身が変わったら、独立した検証役がもう一度見る（`git patch-id` で比べる）。
4. rig の検査をかけ直す。
5. プロジェクトの検査コマンドを、合流した commit から新しく作った checkout で走らせ、終わったら捨てる。作業に使った
   worktree や手元の clone に残った、git に入らないファイルのおかげで通ることを防ぐためである。依存の導入は検査コマンドに含める。リモートへ送る設定なら、その間に誰かが push していないかを
   確かめ、していれば 2 からやり直す。
6. `wb accept`。拒まれたら従う。
7. commit し、できた commit の木が 5 で検査した木と同じであることを確かめる。設定されていれば force なしで push する。
   木が違えば（commit の hook が書き足したときなど）commit を取り消して止める。push を断られたときも止める。

**途中で落ちたとき**、次の起動がひとりでにすることは 3 つだけである。もう届いていれば記録する。取り込みの列が作った
とおりの commit で、許可と規則が今も同じで、誰も先に push していなければ、その commit だけを送る。作ったとおりでも
送れなければ、取り下げてその仕事をやり直す。それ以外（人が直した、別の commit が乗っているなど）は、触らずに止まる。
人は、残したいものを push するか、ブランチを元へ戻す。`resume --keep` は、ブランチをそのままにして、その 1 件を閉じる。
push が誰かの push に負けたときも、取り下げて、相手の変更の上でやり直す。
実行の結果には何回目の試行かの名前が付き、古い試行や、人が手で付けた状態は取り込まない。

だめだった理由は 3 つに分ける。**やり直し**（衝突、検査の失敗。理由を付けてキューへ戻す）、
**人待ち**（範囲の外、守るファイル、警告つきの門）、**停止**（ブランチが想定と違う）。

**守るファイル**は、どの範囲でも自動では入れない。rig の設定と方針、CI、hook、エージェントへの指示、migration、
インフラの定義、鍵。自分の権限を自分で広げられるものと、revert で戻らないものである。
人が受信箱で `LAND` と答えれば、見せたとおりの変更だけが入る。

**変更の無い部分の再検査**は、木がまったく同じときだけ省く。どのテストが何を読むかを当てる必要が無いのは、
この形だけである。部分ごとに省くには、プロジェクトの側に依存の分かるビルドの道具が要るので、rig では作らない。

## 4. 止まる条件

人が `stop` した、設定ファイルが途中で変わった、許可が切れた、時間・取り込み数・走らせる回数の上限、
続けて取り込めない（既定 3 件）、ほかの誰かがブランチを動かした、始める前から検査が通らない、することが無い。
止まるときは新しい仕事を始めず、走っている分は終わらせる。上限に「無制限」は無い。

**費用**: `claude` と `codex` の CLI は使った量を返さないので、金額では止められない。
セッションの数で止める（1 件は実装と検証で 2）。

**戻し方**: 1 件が 1 commit なので、`autopilot revert <番号>` が打ち消しの commit を作る。
戻す必要があったということなので、同時に止まり、人が `resume` するまで動かない。

## 5. 書き換えた rig の方針

| これまでの方針 | ぶつかった点 | どう書き換えたか |
|---|---|---|
| `docs/architecture.md`「全自動を既定にしない。確認ゲートは `--autonomous` でも外れない」 | `auto` は 1 件ごとの確認を待たない | 「全自動を既定にしない。1 件ごとの確認を外せるのは、人が範囲・ブランチ・期限を決めて前もって許可したときだけで、`accept` の判定は外れない。学びの昇格と import の確認は外れない」 |
| `docs/architecture.md`「agent fleet scheduler は主戦場にしない」、`docs/landscape.md` の非目標 1 | 予定係と、複数の機械での実行を持つ | 「1 つのリポジトリの仕事を順に取り込むための予定係は持つ。機械への割り付け、資源の配分、複数リポジトリの調停はしない」 |
| `docs/landscape.md` の表 9「複数の機械での実行は non-goal」 | 6 章 | `partial`。1 台が 1 件を取りに来る形だけ |
| `govern/operations.py`「既定のブランチへのマージは人が承認」 | 既定のブランチへ自動で入れる形 | 段は変えない。人の承認を、期限つき（最長 30 日）の前もっての許可（`autopilot grant`）でも満たせるようにする |

学びを自動で知識に入れること（Noodle の reflect と meditate）は入れていない。「判定の甘い自己改善ループは、
間違いを高速に学習する装置になる」という方針の理由が、ここにはそのまま当てはまるためである。

## 6. どこで実行するか

重い実装と検証を Claude Code のクラウドのセッションへ移し、手元の機械の負荷を下げる。

| | 手元から配る（TAKT の remote worker） | GitHub へ取りに行く（こちらを勧める） |
|---|---|---|
| 外への口 | 手元のポートを Tailscale Funnel で公開する。守りはトークンだけ | 開けない |
| 秘密 | ワーカー用のトークン。クラウドの環境変数は、その環境を使う人なら読める | 増えない。push できる人の範囲のまま |
| 手元の機械 | 起きている必要がある | 寝ていてよい。取り込みは起きたときに進む |
| VM の停止 | つなぎっぱなしなので、数分動きが無いと止まるのが響く | 1 件ごとに終わる。失うのは 1 件の貸し出しだけ |
| 二重取り | 配る側が 1 つなので起きない | git の push で決める（下） |
| 進み具合 | ほぼその場で見える | 取った、届いた、取り込んだ、の節目だけ |
| 費用 | プランの利用枠 | 同じ |

出典: [TAKT の remote worker をクラウドで動かす記事](https://zenn.dev/kanae_chaika/articles/takt-remote-worker-claude-cloud)、
Claude Code の [Cloud environments](https://code.claude.com/docs/en/cloud-environments.md) と
[Scheduled tasks](https://code.claude.com/docs/en/routines.md)。

**いまの `queue --backend github` はクラウドのセッションで動かない。** `gh issue` を使うが、クラウドの GitHub の中継は
GraphQL を通さず、`gh issue` は 403 になる。ほかに、依存と取り消しを持てない、2 台が同じ Issue を取れる、という不足もある。

そこで、キューを `rig/queue` ブランチの 1 つの JSON に置く。変更は「先頭を読む、その上に commit する、force なしで push する」
だけで行う。先に push した方が勝ち、負けた方は断られて読み直す。依存と取り消しもこのファイルに持てる。
クラウドの中継はブランチの削除とブランチ以外の push を断るが、この形はどちらも使わない。

1 件ごとの貸し出しには期限と回数の番号が付く。止まっていた VM があとで目を覚まして届けても、番号が古いので断られる。

**クラウドの合格は信用しない。** 届いた commit は `wb import` で受け、手元の検証役、検査、取り込みの列を最初から通す。

**Codex は検証役に合う。** `verifier: codex` で、実装は Claude、検証は Codex になる。クラウドではセッションごとに
Codex へのログインが要るので、ログイン済みの手元で、取り込みの前の検証を任せるのがよい。

## 7. 使い方

```
rig-wb autopilot init --check "python3 -m pytest -q" --push origin   # .rig/autopilot.json を書く
rig-wb autopilot grant --branch main --scope all --days 14           # 人が許可する。無ければ何も入らない
rig-wb queue add "検索の N+1 を直す"
rig-wb autopilot run            # なくなるまで。--watch なら待ち続ける
rig-wb wb decision list         # 人への質問
rig-wb autopilot stop "理由"    # 止める。resume で再開
rig-wb autopilot resume --keep  # 途中で切れた取り込みを、ブランチはそのままで閉じる
rig-wb autopilot revert 3       # 3 番を打ち消し、止める。その打ち消しのほかは送らない

rig-wb autopilot queue add "..." --depends-on 1    # 共有のキュー
rig-wb autopilot work --worker cloud-1             # クラウド側: 1 件取って走らせ、届ける
rig-wb autopilot collect                           # 手元: 届いたものを取り込む
```

autopilot には専用の clone を渡す。誰かが作業中の checkout では始めない。

## 8. 分かっている限界

- 本物のモデルで走らせたのは、小さな練習用のリポジトリでの 1 回だけである（2027-01-01）。4 件のうち、依存のある 1 件を含む
  3 件が検査を通って `main` に入り、わざとテストに落ちる 1 件は入らなかった。その回は `claude` の CLI にログインできない環境
  だったので、CLI の代わりに Claude のサブエージェントが、rig の作った依頼文をそのまま受け取って答えた。`claude -p` と
  `codex exec` を自分で起動する経路と、クラウドの分担は、まだ試していない。
- `wb gate` の項目は、実装した側が自分で答える。recipe のレビューを飛ばしても門は `passed` になる。取り込みを支えているのは、
  別プロセスの検証役と、検査コマンドである。
- 同じ機械の上では、人かエージェントかを確かめられない。許可と回答のコマンドは、autopilot が起動したプロセスからは断るが、
  名乗りを隠すプロセスは防げない。守りたいときは GitHub のブランチ保護を併せて使う。直接の push を断る保護があると、autopilot は止まる。
  PR を作ってからマージする形は、まだ持っていない。
- 門（`wb gate`）が測るのは、実装に使った worktree である。git に入らないファイルを除いて測るのは、検査コマンドだけである。
- 検査コマンドが弱ければ、弱いまま速く回る。`auto` は検査コマンドが無いと始まらないが、その質までは見ない。
- `supply: candidates` は、TODO などの証拠から仕事を足す。方向を決める仕事ではないので、既定は切ってある。
- 共有のキューは、公開リポジトリでは誰でも読める。

## 9. 使い始めるのに要る設定

**手元だけで回すとき**: 専用の clone、検査コマンド、既定のブランチへの許可（`grant`）。
**クラウドも使うとき**: 対象リポジトリに push できるクラウドの環境、その環境で rig を入れる手順、起動の仕方
（手で始めるか、予約した実行か）。トークンの発行とポートの公開は要らない。
**Codex を検証役にするとき**: 取り込みをする機械での Codex へのログイン。
