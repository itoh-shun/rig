# instruction: issue-supply

`issue-supply` recipe の 3 つの step（collect・draft・verify）の手順。下書きの形は
`output-contracts/issue-draft` が持つので、ここには再掲しない。

**スコープ**: 既にある証拠から Issue の下書きを作る。新しい問題を探しに行かない。起票しない。

## collect

1. `rig-wb wb issue-candidates --json` を回す。CLI が無ければ `python3 scripts/workbench.py issue-candidates --json` を使う。
   GitHub のリポジトリが分かるときは `--repo <owner/name>` を付ける。付けないと重複を確かめられず、
   すべての候補が `unchecked` になる。そのときは報告にそう書く。
2. `wb tune --json` の出力があれば `--tune <file>` で渡す。無ければ、必要に応じて
   `rig-wb wb tune --repo <owner/name> --json` を先に回す。
3. 出力の JSON は `candidates.json` として run のディレクトリへ残す。候補を足したり、言い換えたりしない。

## draft

1. `duplicate` の候補は飛ばす。`new`・`related`・`unchecked` の候補ごとに下書きを 1 つ書く。
2. 下書きは run の `issues/<連番>-<key を英数字にしたもの>.md` に置く。
3. 書く言語は、対象リポジトリの Issue の慣習に合わせる（既存の Issue を数件読んで決める）。
4. 根拠の欄には、候補の `evidence` をそのまま引く。原因や影響の見立ては「推測」の欄に分ける。
5. 受け入れ基準は、コマンド・テスト・観察のどれかで確かめられる行にする。
   `suggested_fixes` があれば、直す場所の候補（test・steering・gate）として書き添える。
6. `related` の候補は、重複の確認の欄に同じ場所の Issue を名指す。重複と決めつけず、既に覆われているかは人に委ねる。
7. 本文の最後の行に、候補の `key_line`（`rig-issue-candidate: <key>`）を HTML コメントで置く。
   次の collect で、採用された Issue を重複として見分けるためである。

## verify

生成した担い手とは別の担い手が、`candidates.json` と下書きを突き合わせる（`policies/independent-verification`）。

- 下書きの事実の欄に、`evidence` に無い記述があれば落とす。
- `duplicate` の候補から下書きが作られていたら落とす。
- 受け入れ基準が確かめられない形なら、確かめられる形に直すよう差し戻す。

## 終わり方

下書きの一覧（タイトル・種類・重複の状態・ファイル）を示して終える。起票は人が行う。
